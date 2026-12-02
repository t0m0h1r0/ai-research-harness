"""#128 の試験用のリポジトリの中身（tools/ac09/sandbox）と試験用のプロファイル（profiles/resume-test）の照合。
(f) の固定の sha256 が計算の出力と一致し、(e) の試験が通り、計算を変えれば (e)(f) とも落ちることを確かめる（自明な PASS でない）。"""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SANDBOX = os.path.join(ROOT, "tools", "ac09", "sandbox")
PROFILE = os.path.join(ROOT, "profiles", "resume-test", "project.toml")


def run_calc(d: str) -> str:
    out = os.path.join(d, "out")
    subprocess.run([sys.executable, "-I", "calc.py", out], cwd=d, check=True, timeout=60)
    with open(out, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def run_tests(d: str) -> int:
    return subprocess.run([sys.executable, "-I", "-m", "unittest", "discover", "-s", "tests"], cwd=d,
                          capture_output=True, timeout=120).returncode


class SandboxTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.d = os.path.join(self.tmp, "sb")
        shutil.copytree(SANDBOX, self.d)
        with open(PROFILE, "rb") as f:
            self.cfg = tomllib.load(f)

    def test_expected_sha_and_tests_pass(self):
        self.assertEqual(run_calc(self.d), self.cfg["verification"]["reproduction"]["expect_sha256"])
        self.assertEqual(run_tests(self.d), 0)

    def test_changed_calculation_fails_both(self):
        p = os.path.join(self.d, "calc.py")
        with open(p) as f:
            s = f.read()
        with open(p, "w") as f:
            f.write(s.replace("total += p", "total += p + 1"))
        self.assertNotEqual(run_calc(self.d), self.cfg["verification"]["reproduction"]["expect_sha256"])
        self.assertNotEqual(run_tests(self.d), 0)

    def test_profile_points_only_to_sandbox(self):
        repos = self.cfg["repositories"]
        self.assertEqual(repos["research"]["url"], "https://github.com/t0m0h1r0/ai-research-harness-sandbox.git")
        self.assertFalse(repos["harness"]["clone"])
        self.assertEqual(sorted(self.cfg["roles"]), ["a", "f"])
        for r in self.cfg["roles"].values():
            self.assertTrue(all(q["repo"] == "research" for q in r["queue"]))


if __name__ == "__main__":
    unittest.main()
