"""arh pr-test（K4-1：PR の試験を役割のトークンを外して流す。harness #20）の試験。本物の git で、手元の偽の元の
リポジトリ（refs/pull/7/head を持つ）を使う。GitHub には届かない。"""

from __future__ import annotations

import io
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from arh import dispatch as dp, prtest  # noqa: E402

GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t" + chr(64) + "example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t" + chr(64) + "example.invalid"}


def git(*args, cwd=None):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, env={**os.environ, **GIT_ENV})


class PrTestTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.root = os.path.join(t.name, "srv")
        origin = os.path.join(t.name, "origin.git")
        work = os.path.join(t.name, "work")
        git("init", "-q", "--bare", origin)
        git("init", "-q", "-b", "main", work)
        with open(os.path.join(work, "README.md"), "w") as f:
            f.write("main\n")
        git("add", "README.md", cwd=work); git("commit", "-q", "-m", "m", cwd=work)
        git("remote", "add", "origin", origin, cwd=work); git("push", "-q", "origin", "main", cwd=work)
        with open(os.path.join(work, "pr.txt"), "w") as f:
            f.write("pr\n")
        git("add", "pr.txt", cwd=work); git("commit", "-q", "-m", "pr", cwd=work)
        git("push", "-q", "origin", "HEAD:refs/pull/7/head", cwd=work)
        self.clone = os.path.join(self.root, "c", "harness")
        git("clone", "-q", origin, self.clone)
        self.cfg = {"roles": {"c": {"workdir": "c"}}, "deploy": {"root": self.root},
                    "repositories": {"harness": {"clone": True, "test_timeout": "30s",
                                                 "url": "https://github.com/t0m0h1r0/ai-research-harness.git", "test_argv": [
                        sys.executable, "-c",
                        "import os,sys; print('TOKEN', os.environ.get('GH_TOKEN')); print('PR', os.path.exists('pr.txt'));"
                        "open('made-by-test','w').close(); print('TMP', os.environ['TMPDIR'].endswith('/tmp')); sys.exit(3)"]}}}

    PR_OK = "t0m0h1r0/ai-research-harness t0m0h1r0/ai-research-harness t0m0h1r0"

    def run_pt(self, number="7", role="c", pr=None, gh_rc=0):
        out = io.StringIO()
        seen = []
        gh = lambda args: (seen.append(args), subprocess.CompletedProcess(args, gh_rc, (pr or self.PR_OK) + "\n", ""))[1]
        with mock.patch.dict(os.environ, {"GH_TOKEN": "secret-not-a-token"}):
            rc = prtest.pr_test(self.cfg, "harness", number, role=role, out=out, gh=gh)
        self.gh_calls = seen
        return rc, out.getvalue()

    def assert_clean(self):
        st = subprocess.run(["git", "-C", self.clone, "status", "--porcelain", "--untracked-files=all"],
                            capture_output=True, text=True).stdout
        self.assertEqual(st, "")                                              # 自分のクローンの作業の木は変えない
        wt = subprocess.run(["git", "-C", self.clone, "worktree", "list"], capture_output=True, text=True).stdout
        self.assertEqual(len(wt.strip().splitlines()), 1)                     # 一時の作業の木は消えた
        refs = subprocess.run(["git", "-C", self.clone, "for-each-ref", "refs/arh-pr-test"],
                              capture_output=True, text=True).stdout
        self.assertEqual(refs, "")
        base = os.path.join(self.root, "c", "pr-test")
        self.assertEqual(os.listdir(base) if os.path.isdir(base) else [], [])   # 流す前に止まれば、作りもしない

    def test_runs_pr_head_without_token_and_cleans_up(self):
        rc, out = self.run_pt()
        self.assertEqual(rc, 1)                                               # 試験が 3 で終わった
        self.assertIn("終了 3", out)
        self.assertIn("TOKEN None", out)                                      # トークンを渡さない
        self.assertNotIn("secret-not-a-token", out)
        self.assertIn("PR True", out)                                         # PR の頭の木で流した
        self.assertIn("TMP True", out)
        self.assert_clean()

    def test_pass_returns_zero(self):
        self.cfg["repositories"]["harness"]["test_argv"] = [sys.executable, "-c", "print('ok')"]
        rc, out = self.run_pt()
        self.assertEqual((rc, "終了 0" in out), (0, True))
        self.assert_clean()

    def test_timeout_kills_the_group_and_cleans_up(self):
        self.cfg["repositories"]["harness"].update(test_timeout="1s", test_argv=["sh", "-c", "sleep 30 & sleep 30"])
        rc, out = self.run_pt()
        self.assertEqual(rc, 1)
        self.assertIn("時間切れ", out)
        self.assert_clean()

    def test_fork_other_author_or_unreadable_pr_runs_nothing(self):
        # C の #155 の重要 2：フォークの PR・持ち主でない作者・読めない PR は、何も流さずに 2
        for kw, frag in ((dict(pr="someone/ai-research-harness t0m0h1r0/ai-research-harness someone"), "フォーク"),
                         (dict(pr="t0m0h1r0/ai-research-harness t0m0h1r0/ai-research-harness someone"), "持ち主でない"),
                         (dict(gh_rc=1), "PR を読めない"), (dict(pr="x"), "形が想定と違う")):
            rc, out = self.run_pt(**kw)
            self.assertEqual(rc, 2, kw); self.assertIn(frag, out); self.assertNotIn("、出力", out)   # 試験を流していない
            self.assertIn("repos/t0m0h1r0/ai-research-harness/pulls/7", self.gh_calls[0][0])
        self.assert_clean()

    def test_refusals_change_nothing(self):
        for kw, frag in ((dict(number="0"), "番号の形"), (dict(number="7; rm -rf x"), "番号の形"),
                         (dict(number="99"), "頭を取れない")):
            rc, out = self.run_pt(**kw)
            self.assertEqual(rc, 2, kw); self.assertIn(frag, out)
        rc, out = self.run_pt(role=None)                                      # 役割の利用者でない（root など）
        self.assertEqual(rc, 2); self.assertIn("役割の利用者", out)
        del self.cfg["repositories"]["harness"]["test_argv"]
        rc, out = self.run_pt()
        self.assertEqual(rc, 2); self.assertIn("test_argv が無い", out)
        self.assert_clean()


class RoleBodyEnvTests(unittest.TestCase):
    def test_extra_env_reaches_claude_and_is_absent_by_default(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        paths = dp.Paths(t.name)
        os.makedirs(os.path.dirname(paths.lock("role-c"))); open(paths.lock("role-c"), "w").close()
        cfg = {"roles": {"c": {"model": "m", "effort": "low", "title": "C"}}, "project": {"rules_path": "x"},
               "dispatch": {}}
        seen = []
        run = lambda argv, **k: (seen.append(k), subprocess.CompletedProcess(argv, 0))[1]
        dp.role_body(cfg, "c", paths, "/cfg", run=run)
        dp.role_body(cfg, "c", paths, "/cfg", run=run, extra_env={"PATH": "/tool/bin:/usr/bin", "ARH_PROFILE": "/p"})
        self.assertIsNone(seen[0].get("env"))
        self.assertEqual((seen[1]["env"]["PATH"], seen[1]["env"]["ARH_PROFILE"]), ("/tool/bin:/usr/bin", "/p"))


if __name__ == "__main__":
    unittest.main()
