import unittest
from model_policy import PRIMARY,ASTRA,SOL,sync

class Mock:
    def __init__(self):
        self.ids={r:r for r in PRIMARY}
        self.t={r:dict(id=r,cwd='/roles/'+r,status=dict(type='idle'),model=ASTRA,reasoningEffort='low') for r in PRIMARY}
        self.levels=['medium','high','xhigh']
    def call(self,m,**params):
        if m=='model/list':return dict(data=[dict(model=m,supportedReasoningEfforts=[dict(reasoningEffort=x) for x in self.levels]) for m in (ASTRA,SOL)])
        t=self.t[params['threadId']]
        if m=='thread/read':return dict(thread=t.copy())
        if m!='thread/settings/update':raise ValueError
        t.update(model=params['model'],reasoningEffort=params['effort'])

class PolicyTest(unittest.TestCase):
    def test_repeat(self):
        api=Mock()
        self.assertEqual(sync(api),5)
        self.assertEqual(sync(api),0)
        self.assertEqual({r:(t['model'],t['reasoningEffort']) for r,t in api.t.items()},PRIMARY)
    def test_busy(self):
        api=Mock()
        api.t['K']['status']['type']='active'
        with self.assertRaises(RuntimeError):sync(api)
        self.assertTrue(all(t['reasoningEffort']=='low' for t in api.t.values()))
    def test_unavailable(self):
        api=Mock()
        api.levels=['low']
        with self.assertRaises(RuntimeError):sync(api)
