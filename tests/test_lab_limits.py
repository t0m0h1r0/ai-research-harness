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

    def test_invalid_profile(self):
        import tempfile
        raw=(limits.PROFILE/"project.toml").read_text()
        with tempfile.TemporaryDirectory() as d:
            for old,new in ([("heavy_runs = 3","heavy_runs = "+x)
                             for x in ("100","-5",'"bad"',"3.0")]+[
                    ('"通し", "最終"','"通し"'),("opus = 4","opus = -1"),
                    ("opus = 4","opus = 2"),("stop = 99","stop = 99.0"),
                    ("fable = 1","fable = true"),("fable = 1","unknown = 1"),
                    ("fable = 1","extra = 2\nfable = 1"),("stop = 99","stop =")]):
                with self.subTest(new=new), self.assertRaises(ValueError):
                    (Path(d)/"project.toml").write_text(raw.replace(old,new,1))
                    limits.audit(limits.UNTIL,Path(d))
