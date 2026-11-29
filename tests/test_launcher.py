"""bin/arh（-I で起動できる入口）の試験。"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LAUNCHER = os.path.join(ROOT, "bin", "arh")
PROFILE = os.path.join(ROOT, "profiles", "basilisk-cupy", "project.toml")


class LauncherTests(unittest.TestCase):
    def test_runs_with_isolated_mode_from_elsewhere(self):
        with tempfile.TemporaryDirectory() as d:
            p = subprocess.run([sys.executable, "-I", LAUNCHER, "config-check", PROFILE],
                               cwd=d, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("正しい", p.stdout)

    def test_fake_package_in_cwd_or_pythonpath_is_not_used(self):
        with tempfile.TemporaryDirectory() as d:
            fake = os.path.join(d, "arh")
            os.makedirs(fake)
            for name in ("__init__.py", "__main__.py"):
                with open(os.path.join(fake, name), "w") as f:
                    f.write("import sys\nprint('fake')\nsys.exit(0)\n" if name == "__main__.py" else "")
            with open(os.path.join(d, "json.py"), "w") as f:   # 偽の標準ライブラリ
                f.write("import sys\nprint('fake')\nsys.exit(0)\n")
            env = dict(os.environ, PYTHONPATH=d)
            p = subprocess.run([sys.executable, "-I", LAUNCHER, "config-check", PROFILE],
                               cwd=d, capture_output=True, text=True, env=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertNotIn("fake", p.stdout)
        self.assertIn("正しい", p.stdout)


if __name__ == "__main__":
    unittest.main()
