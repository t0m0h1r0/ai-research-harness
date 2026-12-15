"""#266：G の研究のクローンの push の前のフックを版の管理に入れた物（tools/ops/research_hooks/g_pre_push.sh）と、
arh_env.py status --role g の確かめ（フックが版と同じか）の試験。

本物の git と一時の bare のリポジトリだけを使う（GitHub・本物の作業の場所・本物の漏えいの検査は使わない：漏えいの検査は、
入力を読んで 0 で終わる偽に替える）。既知の答えの行：許す場所は通り、`design/`・main・削除・巻き戻し・枝の場所の外は止まる。
"""
import io
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tools", "ops"))
import arh_env as AE  # noqa: E402

HOOK = os.path.join(ROOT, "tools", "ops", "research_hooks", "g_pre_push.sh")
GENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
GENV.update({"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t-test", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t-test",
             "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"})


def git(*a, cwd, check=True):
    p = subprocess.run(["git", *a], cwd=cwd, env=GENV, capture_output=True, text=True)
    if check and p.returncode != 0:
        raise AssertionError("git %s: %s" % (" ".join(a), p.stderr))
    return p


class HookTests(unittest.TestCase):
    """版のフックを本物の git の push で流す（先は一時の bare のリポジトリ）。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="arh-ghook-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.bare = os.path.join(self.tmp, "origin.git")
        git("init", "-q", "--bare", "-b", "main", self.bare, cwd=self.tmp)
        seed = os.path.join(self.tmp, "seed")
        git("clone", "-q", self.bare, seed, cwd=self.tmp)
        os.makedirs(os.path.join(seed, "docs", "notes"))
        with open(os.path.join(seed, "docs", "notes", "README.md"), "w") as f:
            f.write("x\n")
        git("add", "-A", cwd=seed)
        git("commit", "-q", "-m", "seed", cwd=seed)
        git("push", "-q", "origin", "main", cwd=seed)
        self.c = os.path.join(self.tmp, "clone")
        git("clone", "-q", self.bare, self.c, cwd=self.tmp)
        hp = os.path.join(self.c, ".git", "hooks", "pre-push")
        shutil.copyfile(HOOK, hp)
        os.chmod(hp, 0o755)
        self.leak = os.path.join(self.tmp, "leak-fake")
        with open(self.leak, "w") as f:
            f.write("#!/bin/sh\ncat >/dev/null\nexit 0\n")
        os.chmod(self.leak, 0o755)

    def push(self, *refspec):
        env = dict(GENV, ARH_LEAK_HOOK=self.leak)
        return subprocess.run(["git", "push", "-q", "origin", *refspec], cwd=self.c, env=env, capture_output=True, text=True)

    def branch_with(self, name, path, base="origin/main"):
        git("switch", "-q", "-C", name, base, cwd=self.c)
        full = os.path.join(self.c, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "a") as f:
            f.write("y\n")
        git("add", "-A", cwd=self.c)
        git("commit", "-q", "-m", path, cwd=self.c)

    def test_survey_doc_passes(self):
        self.branch_with("g/s", "docs/notes/172_external_survey_part4.md")
        p = self.push("refs/heads/g/s:refs/heads/g/s")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(git("ls-remote", "--heads", self.bare, "g/s", cwd=self.tmp).stdout.count("g/s"), 1)

    def test_design_file_is_refused(self):
        self.branch_with("g/d", "design/640_g1_internal_index.md")
        p = self.push("refs/heads/g/d:refs/heads/g/d")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("承認された場所の外", p.stderr)
        self.assertEqual(git("ls-remote", "--heads", self.bare, "g/d", cwd=self.tmp).stdout, "")

    def test_main_is_refused(self):
        self.branch_with("g/m", "docs/notes/172_external_survey_part4.md")
        p = self.push("refs/heads/g/m:refs/heads/main")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("g/ 以外の枝", p.stderr)

    def test_delete_and_force_are_refused(self):
        self.branch_with("g/f", "docs/notes/172_external_survey_part4.md")
        self.assertEqual(self.push("refs/heads/g/f:refs/heads/g/f").returncode, 0)
        p = self.push(":refs/heads/g/f")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("枝を消さない", p.stderr)
        self.branch_with("g/f", "docs/notes/172_external_survey_part5.md")      # origin/main から作り直す＝巻き戻し
        p = self.push("+refs/heads/g/f:refs/heads/g/f")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("巻き戻し", p.stderr)

    def test_ops_branch_has_its_own_places(self):
        self.branch_with("g/ops/work", "tools/ops/x.py")
        self.assertEqual(self.push("refs/heads/g/ops/work:refs/heads/g/ops/work").returncode, 0)
        self.branch_with("g/ops/work", "docs/notes/172_external_survey_part4.md", base="g/ops/work")
        p = self.push("refs/heads/g/ops/work:refs/heads/g/ops/work")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("承認された場所の外", p.stderr)

    def test_missing_leak_hook_stops(self):
        self.branch_with("g/l", "docs/notes/172_external_survey_part4.md")
        env = dict(GENV, ARH_LEAK_HOOK=os.path.join(self.tmp, "nowhere"))
        p = subprocess.run(["git", "push", "-q", "origin", "refs/heads/g/l:refs/heads/g/l"], cwd=self.c, env=env,
                           capture_output=True, text=True)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("漏えいの検査のフックが無い", p.stderr)


class StatusTests(unittest.TestCase):
    """arh_env.py status --role g の「G のフック」の行（本物の git。GitHub には触れない）。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="arh-ghook-status-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.work = os.path.join(self.tmp, "work")
        self.clone = os.path.join(self.work, "session-g", "research")
        os.makedirs(self.clone)
        git("init", "-q", cwd=self.clone)
        git("remote", "add", "origin", "https://github.com/t0m0h1r0/ccd-two-phase.git", cwd=self.clone)
        other = os.path.join(self.work, "session-g", "harness")
        os.makedirs(other)
        git("init", "-q", cwd=other)
        git("remote", "add", "origin", "https://github.com/t0m0h1r0/ai-research-harness.git", cwd=other)
        self.hp = os.path.join(self.clone, ".git", "hooks", "pre-push")

    def rows(self):
        out = io.StringIO()

        def run(argv, **kw):
            if argv[:1] == ["git"]:
                return subprocess.run(argv, env=GENV, **{k: v for k, v in kw.items() if k != "env"})
            return subprocess.CompletedProcess(argv, 0, "", "")
        AE.main(["--work", self.work, "status", "--role", "g"], run=run, out=out, home=self.tmp)
        t = out.getvalue()
        return t[t.index("== G の研究のクローン"):]

    def install(self, text=None, mode=0o755):
        os.makedirs(os.path.dirname(self.hp), exist_ok=True)
        if text is None:
            shutil.copyfile(HOOK, self.hp)
        else:
            with open(self.hp, "w") as f:
                f.write(text)
        os.chmod(self.hp, mode)

    def test_same_as_versioned(self):
        self.install()
        t = self.rows()
        self.assertIn("research：版と同じ", t)
        self.assertIn("外れ 0", t)
        self.assertNotIn("harness：", t)                  # 基盤のクローンは見ない

    def test_missing_hook(self):
        if os.path.exists(self.hp):
            os.remove(self.hp)
        t = self.rows()
        self.assertIn("止まる：フックが無い", t)
        self.assertIn("外れ 1", t)

    def test_changed_hook(self):
        with open(HOOK) as f:
            src = f.read()
        self.install(src.replace("design", "desigN") + "\n# x\n")
        t = self.rows()
        self.assertIn("止まる：フックが版の物と違う", t)

    def test_not_executable(self):
        self.install(mode=0o644)
        self.assertIn("止まる：フックに実行の権限が無い", self.rows())

    def test_symlink_counts_as_missing(self):
        os.makedirs(os.path.dirname(self.hp), exist_ok=True)
        os.symlink(HOOK, self.hp)
        self.assertIn("止まる：フックが無い", self.rows())

    def test_no_research_clone(self):
        shutil.rmtree(self.clone)
        t = self.rows()
        self.assertIn("止まる：G の研究のリポジトリのクローンが見つからない", t)
        self.assertIn("外れ 1", t)

    def test_old_name_is_also_found(self):
        git("remote", "set-url", "origin", "https://github.com/t0m0h1r0/basilisk-cupy.git", cwd=self.clone)
        self.install()
        self.assertIn("research：版と同じ", self.rows())

    def test_versioned_hook_is_executable_in_repo(self):
        self.assertTrue(os.stat(HOOK).st_mode & stat.S_IXUSR)


if __name__ == "__main__":
    unittest.main()
