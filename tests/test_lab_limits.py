import datetime as dt
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools/ops'))
import limit_audit as limits


class Limits(unittest.TestCase):
    def setUp(self):
        from unittest.mock import patch
        import roles
        current=Path(__file__).resolve().parents[1]/"profiles/basilisk-cupy/project.toml"
        profile=patch.object(roles,"PROFILE",str(current))
        profile.start()
        self.addCleanup(profile.stop)
    def test_decision_boundary(self):
        before=limits.audit(limits.UNTIL-dt.timedelta(seconds=1))
        self.assertEqual(before["temporary"]["heavy"],15)
        self.assertEqual(before["configured_heavy"],3)
        self.assertEqual(before["codex"]["V"],["gpt-6.2-sol","high"])
        self.assertIsNone(limits.audit(limits.UNTIL.astimezone(dt.timezone.utc))["temporary"])
        with self.assertRaises(ValueError):
            limits.audit(dt.datetime(2027,1,1))
