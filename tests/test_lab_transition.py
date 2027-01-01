from dataclasses import replace
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools/ops"))
from approved_transition import Journal, Ticket, Hold, hashlib


class Simulation:
    host="isolated"
    author="K"
    executor="N"
    commit="a"*40
    current=("claude",1)
    def __init__(self):
        self.tickets={}
        self.events=[]
    def owner(self):
        return self.current
    def ready(self,t):
        return True
    def decision(self,n):
        return self.tickets.get(n)
    def reviews(self,t):
        return frozenset(("P","V"))
    def transfer(self,t):
        self.current=(t.target,t.generation+1)
        self.events.append(t)
    def start_one(self,t):
        self.events.append(t)


class Observer:
    host="isolated"
    verifier="V"
    commit=Simulation.commit
    def __init__(self,sim):
        self.sim=sim
    def evidence(self,t):
        if self.sim.events.count(t)==1 and self.sim.current==(t.target,t.generation+(t.verb!="start")):
            return Journal.freeze(t)


class Approvals(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"ops.db"
        self.sim=Simulation()
        self.doc=b"isolated plan"
        self.journal=Journal.create(self.path)
        self.ticket=Ticket("1",self.sim.commit,hashlib.sha256(self.doc).hexdigest(),
                           "isolated","switch",1,"claude","codex",self.journal.identity)
        self.sim.tickets["1"]=self.ticket

    def test_one_shot(self):
        inverse=replace(self.ticket,number="2",generation=2,source="codex",target="claude",
                        verb="return",prior="1")
        self.sim.tickets["2"]=inverse
        for t in (self.ticket,inverse):
            self.assertEqual(Journal(self.path).execute(t,self.doc,self.sim),"pending")
            with self.assertRaises(Hold):
                Journal(self.path).execute(t,self.doc,self.sim)
            obs=Observer(self.sim)
            obs.verifier="N"
            with self.assertRaises(Hold):
                Journal(self.path).confirm(t,obs)
            Journal(self.path).confirm(t,Observer(self.sim))
            self.assertEqual(Journal(self.path).execute(t,self.doc,self.sim),"unchanged")
        self.assertEqual(self.sim.current,("claude",3))
        self.sim.current=("codex",2)
        self.sim.tickets["3"]=replace(inverse,number="3")
        with self.assertRaises(Hold):
            self.journal.execute(self.sim.tickets["3"],self.doc,self.sim)
        self.assertEqual(len(self.sim.events),2)

    def test_refuse(self):
        for change in (dict(host="other"),dict(commit="a"*39),dict(number="2"),
                       dict(digest="a"*64),dict(generation=3),dict(verb="arbitrary")):
            with self.assertRaises(Hold):
                Journal(self.path).execute(replace(self.ticket,**change),self.doc,self.sim)
        self.sim.executor="K"
        with self.assertRaises(Hold):
            Journal(self.path).execute(self.ticket,self.doc,self.sim)
        self.assertFalse(self.sim.events)

    def test_unknown(self):
        def lost(t):
            raise TimeoutError
        self.sim.transfer=lost
        with self.assertRaises(TimeoutError):
            Journal(self.path).execute(self.ticket,self.doc,self.sim)
        with self.assertRaises(Hold):
            Journal(self.path).execute(self.ticket,self.doc,self.sim)
        self.assertEqual(Journal(self.path).state("1"),"pending")

    def test_loss(self):
        import sqlite3
        self.journal.execute(self.ticket,self.doc,self.sim)
        data=self.path.read_bytes()
        self.sim.current=("claude",1)
        other=self.path.with_suffix(".other")
        Journal.create(other)
        with self.assertRaises(Hold):
            Journal(other).execute(self.ticket,self.doc,self.sim)
        for op in ("unlink","truncate","row","table","link","new"):
            self.path.unlink(missing_ok=True)
            self.path.write_bytes(data)
            if op in ("row","table"):
                with sqlite3.connect(self.path) as db:
                    db.execute("DELETE FROM operations" if op=="row" else "DROP TABLE operations")
            elif op=="truncate":
                self.path.write_bytes(b"")
            else:
                self.path.unlink()
                if op=="link":
                    self.path.symlink_to(other)
                if op=="new":
                    Journal.create(self.path)
            with self.subTest(op=op),self.assertRaises(Hold):
                Journal(self.path).execute(self.ticket,self.doc,self.sim)
        self.assertEqual(len(self.sim.events),1)

    def test_ready_and_double_start(self):
        self.sim.ready=lambda t:1
        with self.assertRaises(Hold):
            self.journal.execute(self.ticket,self.doc,self.sim)
        self.sim.ready=lambda t:True
        t=replace(self.ticket,verb="start",target="claude",role="V")
        self.sim.tickets["1"]=t
        self.journal.execute(t,self.doc,self.sim)
        self.journal.confirm(t,Observer(self.sim))
        self.sim.tickets["2"]=replace(t,number="2")
        with self.assertRaises(Hold):
            self.journal.execute(self.sim.tickets["2"],self.doc,self.sim)
