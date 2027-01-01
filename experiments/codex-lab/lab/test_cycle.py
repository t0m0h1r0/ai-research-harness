import json
from pathlib import Path
import tempfile
import unittest
from cycle import Cycle, permitted


class TestCycle(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"job"
        self.sent=[]
        self.c=self.load()

    def load(self):
        return Cycle(self.path,"sample",lambda p,d:p.write_text(json.dumps(d)),None)

    def send(self,r,q):
        self.sent.append((r,q))
        return self.c.tasks[len(self.sent)-1][2]

    def test_handoff(self):
        for i in range(5):
            self.c.step(i,"claude",self.send)
        self.c.change(1)
        self.load().change(1)
        with self.assertRaises(RuntimeError):
            self.load().step(5,"claude",self.send)
        self.load().execute(self.send,lambda run:run(self.send))
        before=self.path.read_bytes()
        self.load().execute(self.send,lambda run:self.fail())
        self.assertEqual(self.sent[:5],self.sent[5:10])
        self.assertEqual(len(self.sent),11)
        self.assertEqual(self.path.read_bytes(),before)

    def test_pending(self):
        with self.assertRaises(RuntimeError):
            self.c.step(0,"claude",lambda *_:"wrong")
        with self.assertRaises(RuntimeError):
            self.load()

    def test_drift(self):
        self.c.step(0,"claude",self.send)
        for k in ("profile","key","done"):
            self.path.write_text(json.dumps(dict(self.c.state,**{k:"drift"})))
            with self.assertRaises(RuntimeError):
                self.load()

    def test_scope(self):
        self.assertTrue(permitted("N","compute"))
        self.assertFalse(permitted("T","compute"))
        self.assertTrue(permitted("P","write",path="docs/now.md"))
        self.assertFalse(permitted("K","write",path="docs/now.md"))
        self.assertFalse(permitted("K","write",path="tools/ops/../../other"))
        self.assertFalse(permitted("V","write",path="docs/checks/file"))
        self.assertFalse(permitted("P","delegate",category="standard",usage=(0,0)))
        self.assertTrue(permitted("T","delegate",category="advanced",usage=(3,5)))
        self.assertFalse(permitted("T","delegate",category="advanced",usage=(4,5)))
        self.assertFalse(permitted("V","delegate",category="advanced",usage=(1,8)))
        self.assertFalse(permitted("V","delegate",category="final",usage=(0,0)))
        self.assertTrue(permitted("V","delegate",category="final",usage=(0,0),approved=True))

    def test_transfer_during_send(self):
        from unittest.mock import Mock
        for start,engine in ((0,"claude"),(5,"codex")):
            self.path=self.path.with_name(engine)
            self.sent=[]
            self.c=self.load()
            for i in range(start):
                self.c.step(i,"claude",self.send)
            if start:
                self.c.change(1)
            self.c.gate=Mock()
            self.c.gate.allowed.side_effect=[True,False]
            with self.assertRaises(RuntimeError):
                self.c.step(start,engine,self.send)
            state=json.loads(self.path.read_text())
            self.assertEqual(len(state["done"]),start)
            self.assertTrue(state["pending"])
