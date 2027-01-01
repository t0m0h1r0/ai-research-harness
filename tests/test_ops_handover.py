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
            cfg = dict(state=str(place/"state"),ledger_show=str(place/"ledger"),
                       repos={repo:repo for repo in h.role.REPOS})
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
        return {"ls-remote":"a refs/heads/main","for-each-ref":"a refs/heads/main\n"+self.extra,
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
            self.write(dst)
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
            (repo/"draft").touch()
            self.assertTrue(h.branches(repo,real)["dirty"])
