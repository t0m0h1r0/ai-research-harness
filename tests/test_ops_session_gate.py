"""tools/ops/session_gate.py の門は、配置を読むだけで、作り直さない（#394 段 2）。偽の一時の場所と偽の Writer だけを使う。"""
import os
import shutil
import sys
import tempfile
import types
import unittest
import unittest.mock
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "ops"))
import session_gate as gate  # noqa: E402


class DeploymentTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "deploy"
        gate.profile.build(self.root)
        team = gate.profile.compile_team()
        row = team["roles"]["K"]
        model, effort = row["codex"]
        self.session = gate.Session("K", "codex", "t1", "e1", 1, gate.revision(team))
        self.seen = dict(thread="t1", role="K", engine="codex", model=model, effort=effort)
        self.writer = types.SimpleNamespace(engine="codex", env="e1", generation=1, check=lambda: 1)

    def test_deployment_removed_during_check_stops(self):
        self.assertTrue(self.session.check(self.root, self.seen, self.writer))
        real = gate.profile.build

        def gone(*args, **kw):
            shutil.rmtree(self.root)
            return real(*args, **kw)

        with unittest.mock.patch.object(gate.profile, "build", gone):
            with self.assertRaises(gate.Refused):
                self.session.check(self.root, self.seen, self.writer)
        self.assertFalse(self.root.exists())


if __name__ == "__main__":
    unittest.main()
