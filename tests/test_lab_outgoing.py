import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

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
                ops.push(repo,branch)
                tip=git("rev-parse","HEAD",cwd=repo)
                ops.post("fixture/project",1,"ok")
                with self.assertRaises(Denied):
                    ops.post("fixture/project",1,"fixture-hold")
                git("commit","-qm","fixture-hold","--allow-empty",cwd=repo)
                with self.assertRaises(Denied):
                    ops.push(repo,branch)
                self.assertEqual(git("rev-parse","refs/heads/"+branch,cwd=remote),tip)
                git("switch","-q","-c","next"+str(i),tip,cwd=repo)
                self.assertEqual(f.main("release","--snapshot","20261207T120000Z")[0],0)
                with self.assertRaises(Denied):
                    ops.post("fixture/project",1,"ok")
            self.assertEqual(posted,["ok"]*3)
