import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import test_ops_envmark as fixtures
from writer_guard import Writer, Operations, Denied


class Outgoing(unittest.TestCase):
    def test_transfer(self):
        f=fixtures.EnvmarkTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        root=Path(f.work)
        policy=root/"local.toml"
        policy.write_text('forbidden=["fixture-hold"]')
        remote=root/"remote.git"
        repo=root/"repo"
        posted=[]
        def git(*args,cwd=root):
            return subprocess.check_output(["git","-c","user.name=Lab","-c","user.email=codex@users.noreply.github.com",
                                            "-c","core.hooksPath=/dev/null",*args],cwd=cwd,text=True).strip()
        def run(cmd,**kw):
            if cmd[0]=="gh":
                posted.append(kw["input"])
                return
            if cmd[1]=="push":
                self.assertEqual(cmd[-1],tip+":refs/heads/"+branch)
                self.assertEqual(kw["env"]["GIT_NO_REPLACE_OBJECTS"],"1")
            return subprocess.run(cmd,**kw)
        with patch.dict(os.environ,dict(GIT_CONFIG_NOSYSTEM="1",GIT_CONFIG_GLOBAL=os.devnull,
                                        GIT_ALLOW_PROTOCOL="file")):
            git("init","--bare","-q",remote)
            git("init","-q","-b","main",repo)
            git("remote","add","origin",remote,cwd=repo)
            git("commit","-qm","fixture","--allow-empty",cwd=repo)
            base=git("rev-parse","HEAD",cwd=repo)
            git("push","-q","origin","main",cwd=repo)
            old="none"
            for i,engine in enumerate(("claude","codex","claude"),1):
                place=root/str(i)
                place.mkdir()
                f.work=str(place)
                f.main("init")
                self.assertEqual(f.main("claim","--from",old,"--old-stopped")[0],0)
                old=f.name()
                (place/".arh-engine").write_text(json.dumps(dict(engine=engine,env=old,generation=i)))
                ops=Operations(Writer(place,engine,f.run_),"K",None,run,local=policy,base=base)
                branch="fixture/"+str(i)
                git("commit","-qm","ok","--allow-empty",cwd=repo)
                tip=git("rev-parse","HEAD",cwd=repo)
                git("config","push.followTags","true",cwd=repo)
                git("tag","-a","tag"+str(i),"-m","fixture-hold",cwd=repo)
                with self.assertRaises(Denied):
                    ops.push(repo,"fixture-hold")
                ops.base=git("commit-tree","HEAD^{tree}","-m","other",cwd=repo)
                with self.assertRaises(subprocess.CalledProcessError):
                    ops.push(repo,branch)
                ops.base=base
                original_scan=ops.scan
                def revoke_after_scan(mode,*args):
                    original_scan(mode,*args)
                    if mode=="push":
                        ops.writer.check=Mock(side_effect=Denied("revoked after scan"))
                with patch.object(ops,"scan",side_effect=revoke_after_scan), patch.object(
                        ops.writer,"check",wraps=ops.writer.check):
                    with self.assertRaisesRegex(Denied,"revoked after scan"):
                        ops.push(repo,branch)
                self.assertFalse(git("branch","--list",branch,cwd=remote))
                ops.push(repo,branch)
                self.assertFalse(git("tag",cwd=remote))
                ops.post("fixture/project",1,"ok")
                with self.assertRaises(Denied):
                    ops.post("fixture/project",1,"fixture-hold")
                git("commit","-qm","fixture-hold","--allow-empty",cwd=repo)
                with self.assertRaises(Denied):
                    ops.push(repo,branch)
                git("replace","HEAD",tip,cwd=repo)
                with self.assertRaises(Denied):
                    ops.push(repo,branch)
                git("replace","-d","HEAD",cwd=repo)
                self.assertEqual(git("rev-parse","refs/heads/"+branch,cwd=remote),tip)
                git("switch","-q","-c","next"+str(i),tip,cwd=repo)
                self.assertEqual(f.main("release","--snapshot","20261207T120000Z")[0],0)
                with self.assertRaises(Denied):
                    ops.post("fixture/project",1,"ok")
            self.assertEqual(posted,["ok"]*3)
