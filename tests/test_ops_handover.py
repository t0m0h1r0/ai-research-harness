import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import test_ops_envmark as fixture
import handover as h


class Handover(unittest.TestCase):
    def setUp(self):
        import datetime
        now = datetime.datetime.now(datetime.timezone.utc)-datetime.timedelta(seconds=5)
        clock = patch.object(fixture, "NOW", now)
        clock.start()
        self.addCleanup(clock.stop)
        self.f = f = fixture.EnvmarkTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.a = Path(f.work)
        self.b = self.a/"second"
        self.b.mkdir()
        self.state = dict(observed_at=time.time(),generation=1,ledger_id="shared",
                          running=[dict(id="42",reservation="slot",output_revision="rev1")],
                          approvals=["approve-1"],verdicts=["review-1"],posts=[])
        self.ledger = dict(observed_at=time.time(),ledger_id="shared",reserved={"slot":[3,1,2]})
        for place in (self.a,self.b):
            f.work = str(place)
            self.assertEqual(f.main("init")[0],0)
            roots = {repo:str(place/repo.split("/")[-1]) for repo in h.role.REPOS}
            for root in roots.values():
                Path(root).mkdir()
            cfg = dict(state=str(place/"state"),ledger_show=str(place/"ledger"),repos=roots)
            (place/h.CONFIG).write_text(json.dumps(cfg))
            self.write(place)
        f.work = str(self.a)
        self.assertEqual(f.main("claim","--from","none","--old-stopped")[0],0)
        self.extra = ""
        self.head = "head1"
        self.real=h.command
        p = patch.object(h,"command",self.fake)
        p.start()
        self.addCleanup(p.stop)

    def write(self,place):
        (place/"state").write_text(json.dumps(self.state))
        (place/"ledger").write_text(json.dumps(self.ledger))

    def fake(self,*argv):
        if argv[:2]==("gh","api"):
            return json.dumps([[dict(number=12,updated_at="now",labels=[],pull_request={})],[]])
        if argv[:3]==("gh","pr","view"):
            return json.dumps(dict(headRefOid=self.head,reviewDecision="",reviewRequests=[],isDraft=False))
        if argv[4]=="worktree":
            return "worktree "+argv[3]+"\0\0"
        if argv[4]=="remote":
            return "https://github.com/"+next(repo for repo in h.role.REPOS if repo.endswith("/"+Path(argv[3]).name))
        return {"merge-base":"different", "ls-remote":"a refs/heads/main","for-each-ref":"a refs/heads/main\n"+self.extra,
                "status":"","branch":"main"}[argv[4]]

    def release(self):
        return self.f.main("release","--snapshot","20261207T120000Z")[0]

    def test_round_trip(self):
        for gen,src,dst in [(1,self.a,self.b),(2,self.b,self.a)]:
            self.state["generation"]=gen
            for place in (src,dst):
                self.write(place)
            self.f.work=str(src)
            old=self.f.name()
            for _ in range(2):
                self.assertEqual(self.release(),0)
            self.f.work=str(dst)
            claim=lambda:self.f.main("claim","--from",old,"--old-stopped")[0]
            self.head="head2"
            self.assertEqual(claim(),1)
            self.head="head1"
            self.state["running"][0]["output_revision"]="rev2"
            self.write(dst)
            self.assertEqual(claim(),1)
            self.assertEqual(self.f.mark["env"],old)
            self.state["running"][0]["output_revision"]="rev1"
            for idx in (0,2):
                self.ledger["reserved"]["slot"][idx]+=1
                self.write(dst)
                self.assertEqual(claim(),1)
                self.ledger["reserved"]["slot"][idx]-=1
            self.ledger["reserved"]["slot"][1]+=0.05
            self.write(dst)
            self.assertEqual(h.inventory(dst,gen)["running"]["42"]["used"],self.ledger["reserved"]["slot"][1])
            for _ in range(2):
                self.assertEqual(claim(),0)
            self.assertEqual(self.f.mark["gen"],gen+1)

    def test_holds(self):
        self.extra="b refs/heads/unpublished"
        self.assertEqual(self.release(),1)
        self.extra=""
        for obj,key,value in ((self.state,"posts",["unsure"]),(self.ledger,"reserved",{}),
                              (self.state,"observed_at",0),(self.ledger,"ledger_id","different")):
            old=obj[key]
            obj[key]=value
            self.write(self.a)
            self.assertEqual(self.release(),1)
            obj[key]=old
        self.assertNotIn("released",self.f.mark)

    def test_local_branches(self):
        import os
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,dict(
                GIT_CONFIG_GLOBAL=os.devnull,GIT_CONFIG_NOSYSTEM="1",GIT_ALLOW_PROTOCOL="file")):
            repo=Path(d)/"work"
            remote=Path(d)/"remote.git"
            def git(*a):
                return real("git","-c","user.name=Lab","-c","user.email=lab-backup@localhost",*a)
            real=self.real
            git("init","--bare",remote)
            git("init","-b","main",repo)
            git("-C",repo,"remote","add","origin",remote)
            git("-C",repo,"commit","--allow-empty","-m","fixture")
            self.assertTrue(h.branches(repo,real)["unmatched"])
            git("-C",repo,"push","origin","main")
            self.assertFalse(h.branches(repo,real)["unmatched"])
            git("-C",repo,"branch","already-merged")
            git("-C",repo,"commit","--allow-empty","-m","next")
            git("-C",repo,"push","origin","main")
            self.assertFalse(h.branches(repo,real)["unmatched"])
            (repo/"draft").touch()
            self.assertTrue(h.branches(repo,real)["dirty"])

    def test_loss_requires_enabled_mark_and_reason(self):
        f=self.f
        old=f.name()
        f.work=str(self.b)
        saved=dict(f.mark)
        before=len(f.puts())
        with patch.object(fixture.EM,"lost_confirmation",return_value=True):
            for flag,note in ((False,"lost"),(True,"  ")):
                f.mark=dict(saved,reconcile=flag)
                code,msg=f.main("claim","--from",old,"--old-stopped","--lost-host","--note",note)
                self.assertEqual(code,1)
                self.assertIn("明示確認",msg)
        self.assertEqual(len(f.puts()),before)

    def test_lost_host(self):
        import writer_guard as guard
        from unittest.mock import Mock

        f=self.f
        old=f.name()
        f.work=str(self.b)
        command=("claim","--from",old,"--old-stopped")
        self.assertEqual(f.main(*command)[0],1)
        with patch.object(fixture.EM.sys.stdin,"isatty",return_value=False):
            self.assertEqual(f.main(*command,"--lost-host","--note","lost")[0],1)
        with patch.object(fixture.EM.sys.stdin,"isatty",return_value=True):
            with patch("builtins.input",return_value=old+"/2"):
                self.assertEqual(f.main(*command,"--lost-host","--note","lost")[0],1)
            with patch("builtins.input",return_value=old+"/1"):
                self.assertEqual(f.main(*command,"--lost-host","--note","lost")[0],0)
        self.assertEqual(f.mark["lost_host"],dict(env=old,generation=1,inventory_skipped=True))
        self.assertIn("compute_hold",f.mark)
        before=len(f.puts())
        self.state["generation"]=2
        self.write(self.b)
        code,msg=f.main("release","--snapshot","20261207T120000Z")
        self.assertEqual(code,1)
        self.assertIn("照合が済むまで手放せない",msg)
        current=f.name()
        f.work=str(self.a)
        code,msg=f.main("claim","--from",current,"--old-stopped")
        self.assertEqual(code,1)
        self.assertIn("計算台帳の照合が済んでいない",msg)
        self.assertEqual(len(f.puts()),before)
        f.work=str(self.b)
        (self.b/".arh-engine").write_text(json.dumps(dict(env=f.name(),engine="codex",generation=2)))
        ledger=Mock()
        writer=guard.Writer(self.b,"codex",f.run_)
        n=guard.Operations(writer,"N",ledger)
        with self.assertRaises(guard.Denied):
            n.reserve("other")
        ledger.reserve.assert_not_called()
        self.state["generation"]=2
        self.write(self.b)
        digest=h.reconcile(self.b,2)
        confirm=("confirm-compute","--generation","2","--inventory")
        self.assertEqual(f.main(*confirm,"0"*64)[0],1)
        stamp=self.ledger["observed_at"]
        self.ledger["observed_at"]=f.mark["compute_hold"]-2
        self.write(self.b)
        self.assertEqual(f.main(*confirm,digest)[0],1)
        self.ledger["observed_at"]=stamp
        self.write(self.b)
        before=len(f.puts())
        for _ in range(2):
            self.assertEqual(f.main(*confirm,digest)[0],0)
        self.assertEqual(len(f.puts()),before+1)
        self.assertNotIn("compute_hold",f.mark)
        self.assertTrue(f.mark["lost_host"]["inventory_skipped"])
        ledger.reserve.assert_not_called()
        with self.assertRaises(guard.Denied):
            guard.Operations(writer,"P",ledger).reserve("other")
        n.reserve("other")
        ledger.reserve.assert_called_once_with("other")

    def test_all_clones_and_linked_worktrees(self):
        import os
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ,dict(
                GIT_CONFIG_GLOBAL=os.devnull,GIT_CONFIG_NOSYSTEM="1",GIT_ALLOW_PROTOCOL="file")):
            base=Path(d).resolve()
            work=base/"team"
            work.mkdir()
            real=self.real
            def git(*args):
                return real("git","-c","user.name=Lab","-c","user.email=lab-backup@localhost",*args)
            remote=base/"origin.git"
            repo=work/"session-n"
            git("init","--bare",remote)
            git("init","-b","main",repo)
            git("-C",repo,"remote","add","origin",remote)
            git("-C",repo,"commit","--allow-empty","-m","fixture")
            git("-C",repo,"push","origin","main")
            clone=work/"helpers"/"sub"
            clone.parent.mkdir()
            git("clone","-b","main",remote,clone)
            other=base/"other"
            git("clone","-b","main",remote,other)
            linked=base/"outside"
            git("-C",clone,"worktree","add","-b","secondary",linked)
            a,b=h.role.REPOS
            def call(*args):
                if args[4]=="remote":
                    return "https://github.com/"+(b if args[3]==str(other) else a)+".git"
                return real(*args)
            def report():
                return h.workspaces(work,{a:str(repo),b:[str(other)]},call)
            initial=report()
            self.assertEqual(set(initial),set(map(str,[repo,clone,other,linked])))
            self.assertFalse(any(row["dirty"] or row["unmatched"] for row in initial.values()))
            (linked/"pending").touch()
            self.assertTrue(report()[str(linked)]["dirty"])
            git("-C",clone,"commit","--allow-empty","-m","unpushed")
            self.assertIn("refs/heads/main",report()[str(clone)]["unmatched"])

    def test_usage_during_collection(self):
        before=h.inventory(self.a,1)
        def advance(*args):
            self.ledger["reserved"]["slot"][1]=1.05
            self.write(self.a)
            return self.fake(*args)
        after=h.inventory(self.a,1,advance)
        self.assertEqual(after["running"]["42"]["used"],1.05)
        self.assertEqual(h.fingerprint(before),h.fingerprint(after))

    def test_ticket_change_requires_fresh_release(self):
        old=self.f.name()
        self.assertEqual(self.release(),0)
        self.f.work=str(self.b)
        original=self.fake
        def commented(*args):
            return original(*args).replace('"now"','"updated"')
        with patch.object(h,"command",commented):
            claim=("claim","--from",old,"--old-stopped")
            self.assertEqual(self.f.main(*claim)[0],1)
            self.f.work=str(self.a)
            self.assertEqual(self.f.main("release","--cancel")[0],0)
            self.assertEqual(self.release(),0)
            self.f.work=str(self.b)
            self.assertEqual(self.f.main(*claim)[0],0)
