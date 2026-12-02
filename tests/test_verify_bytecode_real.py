"""(e)(f) の命令に付ける PYTHONDONTWRITEBYTECODE=1 が、実物の python・git で作業の木を汚さないことの確かめ（#128 の S2d）。
test_verify.py は本物の命令を止める守りを持つので、実物を使うこの試験は別のファイルに置く（書くのは一時の場所だけ）。"""
import os
import subprocess
import sys
import unittest


class NoBytecodeRealTests(unittest.TestCase):
    def test_no_bytecode_keeps_a_clone_clean_for_real(self):
        # 実物の python と git：PYTHONDONTWRITEBYTECODE=1 なら、試験の後も作業の木が清潔（無ければ __pycache__ が出る）
        import shutil
        import tempfile
        if not shutil.which("git"):
            self.skipTest("git が無い")
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "tests"))
            with open(os.path.join(d, "calc.py"), "w") as f:
                f.write("def add(a, b):\n    return a + b\n")
            with open(os.path.join(d, "tests", "test_calc.py"), "w") as f:
                f.write("import unittest\nimport calc\n\nclass T(unittest.TestCase):\n"
                        "    def test_add(self):\n        self.assertEqual(calc.add(1, 2), 3)\n")
            git = ["git", "-C", d, "-c", "user.email=t" + chr(64) + "example.invalid", "-c", "user.name=t"]
            subprocess.run(git + ["init", "-q"], check=True)
            subprocess.run(git + ["add", "-A"], check=True)
            subprocess.run(git + ["commit", "-qm", "x"], check=True)
            base = {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "LANG": "C.UTF-8"}
            argv = ["env", "PYTHONDONTWRITEBYTECODE=1", sys.executable, "-m", "unittest", "discover", "-s", "tests"]
            self.assertEqual(subprocess.run(argv, cwd=d, env=base, capture_output=True).returncode, 0)
            st = subprocess.run(["git", "-C", d, "status", "--porcelain", "--untracked-files=all"],
                                capture_output=True, text=True).stdout
            self.assertEqual(st, "")
            subprocess.run(argv[2:], cwd=d, env=base, capture_output=True)          # 対照：書かせない印が無いと汚れる
            st = subprocess.run(["git", "-C", d, "status", "--porcelain", "--untracked-files=all"],
                                capture_output=True, text=True).stdout
            self.assertIn("__pycache__", st)



if __name__ == "__main__":
    unittest.main()
