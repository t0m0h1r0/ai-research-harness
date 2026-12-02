"""tools/m3/fetch_paste.txt（#107 の準備 2 の、道具の取得と rc_setup.sh の本文）を、貼る形（bash -euo pipefail の
標準の入力）のまま偽の環境で流す試験（C の 0.8 の重要 1：rc_setup.sh が止まった後の再実行が tool-exists で止まった）。

本文の 3 行（道具の場所 T・固定の版 S・取得元 U）だけを、一時の場所・一時のローカルのリポジトリ・その版に置き換える。
取得元は一時のローカルのリポジトリ（網に出ない）。rc_setup.sh はそのリポジトリの中の偽物（引数と M3_ の変数を出すだけ）。
"""
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASTE = os.path.join(ROOT, "tools", "m3", "fetch_paste.txt")
REAL = ["bash", "git", "mv", "env"]
FAKE_SETUP = '#!/bin/bash\necho "fake-rc_setup $1 M3_WORK=${M3_WORK:-unset}"\n'


def git(*a, cwd=None):
    env = {"PATH": os.environ["PATH"], "HOME": cwd or "/nonexistent", "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t" + "@" + "example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t" + "@" + "example.invalid"}
    return subprocess.run(["git", *a], cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout.strip()


class FetchPasteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)
        for t in REAL:
            os.symlink(shutil.which(t), os.path.join(self.bin, t))
        # 取得元：版 1（固定の版）と版 2（既定の枝の先）
        self.src = os.path.join(self.tmp, "src")
        os.makedirs(os.path.join(self.src, "tools", "m3"))
        git("init", "-q", "-b", "main", cwd=self.src)
        p = os.path.join(self.src, "tools", "m3", "rc_setup.sh")
        with open(p, "w") as f:
            f.write(FAKE_SETUP)
        git("add", "-A", cwd=self.src)
        git("commit", "-q", "-m", "v1", cwd=self.src)
        self.sha = git("rev-parse", "HEAD", cwd=self.src)
        with open(os.path.join(self.src, "later.txt"), "w") as f:
            f.write("later\n")
        git("add", "-A", cwd=self.src)
        git("commit", "-q", "-m", "v2", cwd=self.src)
        self.other = git("rev-parse", "HEAD", cwd=self.src)
        os.makedirs(os.path.join(self.tmp, "opt"))
        self.T = os.path.join(self.tmp, "opt", "arh-m3-tool-r3")

    def text(self, url=None, sha=None):
        with open(PASTE) as f:
            lines = [l for l in f.read().splitlines() if l and not l.startswith("#")]
        subs = {"T=/opt/arh-m3-tool-r3": f"T={self.T}",
                "S=c36b1c76901e759cbbbfc52e9e84efe131fc9669": f"S={sha or self.sha}",
                "U=https://github.com/t0m0h1r0/ai-research-harness.git": f"U={url or self.src}"}
        for k in subs:
            self.assertEqual(lines.count(k), 1, k)                     # 置き換えるのは、この 3 行だけ
        return "\n".join(subs.get(l, l) for l in lines) + "\n"

    def run_paste(self, **kw):
        env = {"PATH": self.bin, "HOME": self.tmp, "GIT_CONFIG_NOSYSTEM": "1", "LANG": "C.UTF-8",
               "M3_WORK": "/should/be/removed"}
        return subprocess.run([os.path.join(self.bin, "bash"), "-euo", "pipefail"], input=self.text(**kw), env=env,
                              capture_output=True, text=True, timeout=120)

    def assertSetupRan(self, p):
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("fake-rc_setup r3 M3_WORK=unset", p.stdout)        # 試験の差し替えの変数は外して流す
        self.assertEqual(git("-C", self.T, "rev-parse", "HEAD"), self.sha)

    def assertStops(self, p, step):
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn(f"=== M3 ABORT step={step} ===", p.stdout)
        self.assertNotIn("fake-rc_setup", p.stdout)

    def test_fresh_fetch_then_setup(self):
        p = self.run_paste()
        self.assertSetupRan(p)
        self.assertNotIn("取得済み", p.stdout)
        self.assertEqual(os.listdir(os.path.dirname(self.T)), ["arh-m3-tool-r3"])   # 一時の名は道具の場所に移った

    def test_rerun_after_setup_stopped_skips_fetch(self):
        # rc_setup.sh がどこかの検査で止まった後に、同じ文をもう一度流す形（C の重要 1）
        self.assertSetupRan(self.run_paste())
        p = self.run_paste()
        self.assertSetupRan(p)
        self.assertIn("道具は取得済み", p.stdout)

    def test_existing_tool_at_other_version_stops(self):
        self.assertSetupRan(self.run_paste())
        git("-C", self.T, "checkout", "-q", self.other)
        self.assertStops(self.run_paste(), "tool-differs")

    def test_existing_tool_modified_or_with_extra_files_stops(self):
        self.assertSetupRan(self.run_paste())
        with open(os.path.join(self.T, "tools", "m3", "rc_setup.sh"), "a") as f:
            f.write("echo changed\n")
        self.assertStops(self.run_paste(), "tool-differs")
        git("-C", self.T, "checkout", "-q", "--", ".")
        with open(os.path.join(self.T, "extra.txt"), "w") as f:
            f.write("x\n")
        self.assertStops(self.run_paste(), "tool-differs")

    def test_existing_non_repository_stops(self):
        os.makedirs(self.T)
        self.assertStops(self.run_paste(), "tool-differs")

    def test_failed_clone_leaves_no_tool_and_rerun_works(self):
        p = self.run_paste(url=os.path.join(self.tmp, "no-such-repo"))
        self.assertStops(p, "clone")
        self.assertFalse(os.path.exists(self.T))
        self.assertSetupRan(self.run_paste())

    def test_failed_checkout_leaves_no_tool_and_rerun_works(self):
        p = self.run_paste(sha="0" * 40)
        self.assertStops(p, "checkout")
        self.assertFalse(os.path.exists(self.T))                        # 取得の途中の物は道具の場所に無い
        self.assertSetupRan(self.run_paste())


if __name__ == "__main__":
    unittest.main()
