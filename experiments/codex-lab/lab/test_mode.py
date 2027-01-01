import runpy,sys,subprocess,tempfile,unittest,os
from pathlib import Path
from unittest.mock import patch
cmd=Path(__file__).resolve().with_name('crest-mode')
m=runpy.run_path(str(cmd))
Lab=m['Lab']
class TestMode(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.l=Lab(tmp.name)
        self.l.init(False)
    def test_repeat(self):
        for target,gen in [('codex',1),('claude',2)]:
            self.l.switch(target,gen)
            before=self.l.path.read_bytes()
            Lab(self.l.root).switch(target,gen)
            self.assertEqual(self.l.path.read_bytes(),before)
    def test_stale_after_reverse(self):
        self.l.switch('codex',1)
        self.l.switch('claude',2)
        for token in [('codex',2),('claude',1)]:
            self.assertRaises(RuntimeError,self.l.step,*token)
        self.assertRaises(RuntimeError,self.l.switch,'codex',1)
    def test_inflight(self):
        with self.l.lock():
            for action in [('step','claude'),('switch','codex')]:
                p=subprocess.run([sys.executable,cmd,*action,'--lab',self.l.root,'--generation','1'],capture_output=True)
                self.assertIn(b'BlockingIOError',p.stderr)
        self.assertEqual(self.l.read()['generation'],1)
    def test_rollback(self):
        before=self.l.read()
        self.assertRaises(RuntimeError,self.l.switch,'codex',1,True)
        self.assertEqual(self.l.read(),before)
    def test_missing_role(self):
        (self.l.root/'T'/'AGENTS.md').unlink()
        self.assertRaises(OSError,self.l.switch,'codex',1)
        self.assertEqual(self.l.read()['provider'],'claude')
    def test_interrupt_resume(self):
        self.l.step('claude',1)
        self.l.switch('codex',1)
        self.l.step('codex',2)
        self.l.switch('claude',2)
        Lab(self.l.root).run()
        self.assertEqual([x['generation'] for x in self.l.read()['steps']],[1,2,3,3,3,3])
    def test_corruption(self):
        self.l.step('claude',1)
        d=self.l.read();d['steps'][0]['result']['audit']='N'
        m['put'](self.l.path,d)
        self.assertRaises(RuntimeError,self.l.switch,'codex',1)
    def test_model_failure(self):
        self.l.switch('codex',1)
        d=self.l.read();d['codex']='cli';m['put'](self.l.path,d)
        with patch.object(Lab,'ask',return_value={'invalid':True}):
            self.assertRaises(RuntimeError,self.l.run)
        self.assertEqual(self.l.read(),d)
    def test_no_double_init(self):
        self.assertRaises(RuntimeError,self.l.init,False)
    def test_job_uninterrupted(self):
        with subprocess.Popen([sys.executable,'-c','import sys;print("ok",flush=True);input();print(29)'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as p:
            self.assertEqual(p.stdout.readline().strip(),'ok')
            self.l.switch('codex',1);self.l.switch('claude',2)
            self.assertIsNone(p.poll())
            self.assertEqual(p.communicate('continue\n',timeout=5)[0].strip(),'29')
if __name__=='__main__':unittest.main(verbosity=2)
