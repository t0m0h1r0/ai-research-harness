"""Run the supervisor against temporary process and inventory fixtures only."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import sqlite3
from unittest.mock import Mock
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools/ops"))
from approved_transition import Journal, Ticket, Hold
from role_watch import Watch


class Witness:
    host="isolated"
    verifier="V"
    def __init__(self,lab):
        self.lab=lab
        self.commit=lab.commit
        self.decision=lab.decision
    def evidence(self,t):
        items=self.lab.list_role(t.role)
        if (len(items)==1 and items[0]["token"]==t.number and
                self.lab.owner()==(t.target,t.generation)):
            return Journal.freeze(t)


class Lab:
    host="isolated"
    author="K"
    executor="N"
    commit="1"*40
    boot_id="boot1"
    engine="claude"
    env="fixture"
    generation=1
    def __init__(self):
        self.running={}
        self.tickets={}
        self.history=[]
    def independent(self):
        return Witness(self)
    def writer(self):
        return self
    def owner(self):
        return self.engine,self.generation
    def check(self):
        if not self.engine:
            raise Hold("released")
        return self.generation
    def apply(self,a,fn):
        self.check()
        return fn()
    def handoff(self,r):
        return "checkpoint-"+r
    def list_role(self,r):
        return self.running.get(r,[])
    def authorized(self,r,msg):
        n=str(len(self.tickets)+1)
        t=Ticket(n,self.commit,hashlib.sha256(msg).hexdigest(),self.host,"start",
                 self.generation,self.engine,self.engine,self.ids[r],r,json.loads(msg)['previous'] or '')
        self.tickets[n]=t
        return t
    def decision(self,n):
        return self.tickets[n]
    def reviews(self,t):
        return frozenset(("V","P"))
    def start_one(self,t,message):
        # A fresh Python process reads exactly the frozen synthetic envelope.
        program="""import sys,json
data=json.load(sys.stdin)
assert data['prompt'].strip() and data['resume'].strip()
assert data['handoff']=='checkpoint-'+data['role']
print(json.dumps(data))
"""
        received=json.loads(subprocess.check_output([sys.executable,"-IB","-c",program],
                                                    input=message,timeout=5))
        self.history.append(received)
        self.running[t.role]=[dict(token=t.number,role=t.role,engine=t.target,
            model=received["model"],epoch=t.generation,env=self.env,ready=True)]


class Supervision(unittest.TestCase):
    def setUp(self):
        from unittest.mock import patch
        import roles
        current=Path(__file__).resolve().parents[1]/"profiles/basilisk-cupy/project.toml"
        profile=patch.object(roles,"PROFILE",str(current))
        profile.start()
        self.addCleanup(profile.stop)
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.lab=Lab()
        self.watch=Watch.create(self.root)
        self.lab.ids={r:self.watch.journal(r).identity for r in "PTNVK"}

    def launch(self,r):
        self.assertEqual(self.watch.tick(r,self.lab),"started")
        self.assertEqual(Watch(self.root).tick(r,self.lab),"verify")
        self.watch.reconcile(r,self.lab.independent())
        self.assertEqual(Watch(self.root).tick(r,self.lab),"running")

    def test_boot_return_and_one_failure(self):
        for epoch,engine in enumerate(("claude","codex","claude"),1):
            self.lab.engine=engine
            self.lab.generation=epoch
            for r in "PTNVK":
                self.launch(r)
            del self.lab.running["N"]
            self.launch("N")
            for r in "PTVK":
                self.assertEqual(self.watch.tick(r,self.lab),"running")
            self.lab.running.clear()
            self.lab.boot_id+="x"
            self.watch=Watch(self.root)
            for r in "PTNVK":
                self.launch(r)
            self.lab.engine=None
            with self.assertRaises(Hold):
                self.watch.tick("N",self.lab)
            self.lab.running.clear()
        self.assertEqual(len(self.lab.history),33)

    def test_halt_and_uncertainty(self):
        self.watch.halt("P",True,self.lab.ids["P"])
        self.assertEqual(Watch(self.root).tick("P",self.lab),"halted")
        self.watch.halt("P",False,self.lab.ids["P"])
        with patch.object(self.lab,"list_role",return_value=None), self.assertRaises(Hold):
            self.watch.tick("P",self.lab)
        with patch.object(self.lab,"start_one",side_effect=TimeoutError),self.assertRaises(TimeoutError):
            self.watch.tick("P",self.lab)
        with self.assertRaises(Hold):
            Watch(self.root).tick("P",self.lab)
        self.launch("K")
        self.assertEqual(len(self.lab.history),1)

    def test_mismatch(self):
        self.launch("T")
        self.lab.running["T"][0]["model"]=["wrong","high"]
        with self.assertRaises(Hold):
            self.watch.tick("T",self.lab)
        self.assertEqual(len(self.lab.history),1)

    def test_monitor_survives(self):
        from unittest.mock import Mock
        event=Mock()
        event.is_set.side_effect=[False]*8+[True]
        with patch.object(self.lab,"writer",side_effect=[TimeoutError]*5+[self.lab]*3),patch("sys.stderr") as err:
            self.watch.run("V",self.lab,event)
            self.assertTrue(err.write.called)
        self.assertEqual(len(self.lab.history),1)
        self.assertEqual(self.watch.status()["V"]["state"],"running")

    def test_parallel_halt_and_loss(self):
        with self.watch.lock("P"):
            self.launch("K")
            self.watch.halt("P",True,self.lab.ids["P"])
        with self.assertRaises(Hold):
            Watch(self.root/"missing").halt("P",True,self.lab.ids["P"])
        with self.assertRaises(Hold):
            self.watch.halt("P",True,self.lab.ids["N"])
        (self.root/"K.sqlite").unlink()
        with self.assertRaises(Hold):
            self.watch.tick("K",self.lab)

    def test_crash_before_dispatch(self):
        with patch.object(Journal,"execute",autospec=True,side_effect=self.crash), self.assertRaises(TimeoutError):
            self.watch.tick("P",self.lab)
        self.assertEqual(self.watch.status()["P"]["pending"],"1")
        self.watch.halt("P",True,self.lab.ids["P"])
        self.watch.close_unstarted("P","1","operator confirmed absence")
        self.assertEqual(self.watch.journal("P").state("1"),"cancelled")
        self.watch.halt("P",False,self.lab.ids["P"])
        self.launch("P")

    execute_original=staticmethod(Journal.execute)

    def crash(self,j,t,m,a):
        a.start_one=Mock(side_effect=TimeoutError)
        return self.execute_original(j,t,m,a)

    def test_corrupt_alert(self):
        self.watch.path.write_bytes(b"invalid")
        with patch("sys.stderr") as err, self.assertRaises(sqlite3.Error):
            self.watch.run("P",self.lab,Mock(is_set=lambda:False))
        self.assertIn("ALERT",str(err.write.call_args_list))
