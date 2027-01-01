from dispatch import Job,recipe
import unittest,tempfile,fcntl

class FixtureWriter:
    identity=['fixture',1]
    def resume(self,identity):
        if identity!=self.identity:raise RuntimeError('unknown fixture')
    def apply(self,action,callback):
        return callback()

class Fake:
    writer=FixtureWriter()
    def __init__(self,n=12):
        self.ids=dict(zip('PTNVK','PTNVK'))
        self.h={r:[dict(id='first',status='completed')] for r in self.ids}
        self.sent=0
        self.steps=recipe(n)
        self.fail=False
    def read(self,r): return self.h[r]
    def send(self,r,msg):
        role,q,answer=self.steps[self.sent]
        if role!=r or q not in msg: raise ValueError
        self.sent+=1
        self.h[r].append(dict(id=str(self.sent),status='completed',items=[
            dict(type='userMessage',content=[dict(text=msg)]),dict(type='agentMessage',text=answer)]))
        if self.fail: raise ConnectionError

class Tests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.j=Job(t.name,12)
        self.a=Fake()
    def test_restart(self):
        self.a.fail=True
        with self.assertRaises(ConnectionError): self.j.run(self.a)
        with self.assertRaises(RuntimeError): self.j.run(None,switch=('claude-mock',1))
        self.a.fail=False
        result=Job(self.j.root,12).run(self.a)
        self.assertEqual(result,self.j.run(None))
        self.assertEqual(self.a.sent,6)
        self.assertEqual(result,Job(self.j.root/'fresh',12).run(Fake()))
        print('fingerprint',result)
    def test_switch(self):
        self.j.run(self.a,3)
        for _ in range(2): self.j.run(None,switch=('claude-mock',1))
        with self.assertRaises(RuntimeError): self.j.run(self.a)
        self.j.run(None,switch=('codex',2))
        with self.assertRaises(RuntimeError): self.j.run(None,switch=('claude-mock',1))
        self.j.run(self.a)
        self.assertEqual(self.a.sent,6)
    def test_overlap(self):
        with (self.j.root/'lock').open('a') as f:
            fcntl.flock(f,fcntl.LOCK_EX)
            with self.assertRaises(BlockingIOError): self.j.run(self.a)
    def test_corrupt(self):
        self.j.run(self.a,1)
        self.j.file.write_text(self.j.file.read_text().replace('TNVK','NVKT'))
        with self.assertRaises(RuntimeError): self.j.run(self.a)
    def test_wrong(self):
        self.a.steps[3]=('V',self.a.steps[3][1],'651')
        for _ in range(2):
            with self.assertRaises(RuntimeError): self.j.run(self.a)
        self.assertEqual(self.a.sent,4)
    def test_distinct(self):
        self.assertNotEqual(self.j.run(self.a),Job(self.j.root,13).run(Fake(13)))
    def test_unknown_delivery(self):
        from unittest.mock import patch
        with patch.object(self.a,'send',side_effect=ConnectionError):
            with self.assertRaises(ConnectionError): self.j.run(self.a)
        with patch('dispatch.time.sleep'):
            with self.assertRaises(TimeoutError): self.j.run(self.a)
        self.assertEqual(self.a.sent,0)
