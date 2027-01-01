"""Only isolated fixtures. Exercise actual persistence and RPC boundaries."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

import control
import exercise
import dispatch
import rpc
import bridge
import fence
import writer_guard as guard
from test_dispatch import Fake


class Gates(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.mark=dict(env="env-00000000",gen=1)
        self.patch(guard.role,'read_mark',side_effect=lambda run:(self.mark,None))
        self.patch(control,'D',self.root)
        self.patch(control.time,'sleep')
        self.patch(control,'log')
        self.patch(fence,'ROOT',self.root)
        (self.root/'.arh-env').write_text(self.mark['env'])
        self.api=Fake()
        self.bind(1)
        self.api._call=Mock(return_value={'turn':{'id':'turn'}})
        self.info={'P':dict(id='P',word='test')}
        self.job=dispatch.Job(self.root/'queue',12)
        self.turn=Mock(return_value={'turns':[dict(id='turn',status='completed',
                       items=[dict(type='agentMessage',text='test')])]})
        self.patch(control,'thread',self.turn)

    def patch(self,*args,**kw):
        p=patch.object(*args,**kw)
        self.addCleanup(p.stop)
        return p.start()

    def bind(self,gen):
        self.mark['gen']=gen
        (self.root/'.arh-engine').write_text(json.dumps(dict(engine='codex',generation=gen,env=self.mark['env'])))
        self.api.writer=fence.current()

    def run_control(self):
        control.run(self.api,self.info,'P',False)

    def run_exercise(self):
        exercise.advance(self.api,self.info,control.get,control.put,self.turn,lambda t:'TNVK',control.log)

    def run_dispatch(self):
        self.job.run(self.api,1)

    def test_denied_before_send(self):
        self.mark['gen']=2
        for call in (self.run_control,self.run_exercise,self.run_dispatch):
            with self.assertRaises(guard.Denied):
                call()
        self.assertNotIn('start',self.info['P'])
        self.assertFalse(any(p.exists() for p in (self.root/'threads',self.root/'exercise',self.job.file)))
        self.api._call.assert_not_called()
        self.assertEqual(self.api.sent,0)

    def test_control_answer(self):
        def move(*a):
            self.mark['gen']=2
            return self.turn.return_value
        self.turn.side_effect=move
        with self.assertRaises(guard.Denied):
            self.run_control()
        self.info=control.get('threads',{})
        self.assertEqual(self.info['P']['start'],'turn')
        self.bind(2)
        with self.assertRaises(guard.Denied):
            self.run_control()
        self.api._call.assert_called_once()

    def test_exercise_answer(self):
        self.run_exercise()
        self.turn.side_effect=lambda *a:(self.mark.update(gen=2) or self.turn.return_value)
        with self.assertRaises(guard.Denied):
            self.run_exercise()
        self.assertFalse(control.get('exercise',[])[0]['ok'])
        self.bind(2)
        with self.assertRaises(guard.Denied):
            self.run_exercise()
        self.api._call.assert_called_once()

    def test_dispatch_answer(self):
        send=self.api.send
        self.api.send=lambda *a:(send(*a),self.mark.update(gen=2))
        with self.assertRaises(guard.Denied):
            self.run_dispatch()
        self.assertEqual(json.loads(self.job.file.read_bytes())['data']['results'],[])
        self.bind(2)
        with self.assertRaises(guard.Denied):
            self.run_dispatch()
        self.assertEqual(self.api.sent,1)

    def test_current(self):
        self.run_control()
        self.run_exercise()
        self.run_exercise()
        self.run_dispatch()
        self.assertEqual(control.get('threads',{})['P']['start'],'ok')
        self.assertTrue(control.get('exercise',[])[0]['ok'])
        self.assertEqual(self.api.sent,1)

    def test_transports(self):
        self.mark['gen']=2
        for cls in (rpc.Server,dispatch.Remote):
            api=cls.__new__(cls)
            api.writer=self.api.writer
            api._call=Mock()
            with self.assertRaises(guard.Denied):
                api.call('turn/start')
            api._call.assert_not_called()
        with patch.object(control,'Server',side_effect=AssertionError),self.assertRaises(guard.Denied):
            control.worker()
        with patch.object(bridge,'connect',side_effect=AssertionError):
            for call in (bridge.relay,dispatch.Remote):
                with self.assertRaises(guard.Denied):
                    call()

    def test_lock_before_worker_start(self):
        with guard.exclusive(self.root),patch.object(control,'Server',side_effect=AssertionError):
            with self.assertRaises(guard.Denied):
                control.worker()

    def test_bridge_send(self):
        import io
        stream=Mock()
        stream.__enter__=Mock(return_value=stream)
        stream.__exit__=Mock(return_value=False)
        with patch.object(bridge,'connect',return_value=stream),patch.object(bridge.threading,'Thread'), \
             patch.object(bridge.sys,'stdin',io.StringIO('{"id":1}\n')),guard.exclusive(self.root):
            with self.assertRaises(guard.Denied):
                bridge.relay()
        stream.send.assert_not_called()

    def test_wrong_engine(self):
        (self.root/'.arh-engine').write_text(json.dumps(dict(engine='claude',generation=1,env=self.mark['env'])))
        for call in (control.worker,bridge.relay,dispatch.Remote,self.run_control,self.run_exercise,self.run_dispatch):
            with self.assertRaises(guard.Denied):
                call()

    def test_resume_missing_identity(self):
        self.info['P']['start']='sending'
        with self.assertRaises(guard.Denied):
            self.run_control()
        control.put('exercise',[dict(role='P',turn='turn',ok=False)])
        with self.assertRaises(guard.Denied):
            self.run_exercise()
        self.api._call.assert_not_called()

    def test_rejected_then_retry(self):
        with guard.exclusive(self.root):
            self.locked_submissions()
        self.test_current()

    def locked_submissions(self):
        for call in (self.run_control,self.run_exercise,self.run_dispatch):
            with self.assertRaises(guard.Denied):
                call()
        self.assertFalse(self.job.file.exists())
