"""v0.7.3（#1 F 7681519380）：arh_env.py の作業の木の読むだけの一覧（status --role）と、守りつきの消し（worktree-rm）の試験。

本物の git で偽の作業の場所を作り、5 つの判定ごとに木を 1 つずつ置く（既知の答えの行）。gh（PR の状態）と /proc（中の処理・
ジョブの処理）だけを偽にする。本物の GitHub・本物の処理の表は読まない。
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import old_team  # noqa: E402,F401  前の役の文字の試験
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tools", "ops"))
import arh_env as AE  # noqa: E402

GENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
GENV.update({"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t-test", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t-test"})


def git(*a, cwd):
    return subprocess.run(["git", *a], cwd=cwd, env=GENV, check=True, capture_output=True, text=True).stdout.strip()


class WorktreeTests(unittest.TestCase):
    PRS = {"w-merged": [{"number": 11, "state": "closed", "merged_at": "2026-12-13T00:00:00Z"}],
           "w-closed": [{"number": 12, "state": "closed", "merged_at": None}],
           "w-open": [{"number": 13, "state": "open", "merged_at": None}],
           "w-nopr": []}

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="arh-wt-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.work = os.path.join(self.tmp, "work")
        self.proc = os.path.join(self.tmp, "proc")
        os.makedirs(self.proc)
        self.clone = os.path.join(self.work, "session-g", "repo")
        os.makedirs(self.clone)
        git("init", "-q", "-b", "main", cwd=self.clone)
        git("commit", "-q", "--allow-empty", "-m", "base", cwd=self.clone)
        git("remote", "add", "origin", "https://github.com/o/r.git", cwd=self.clone)
        git("update-ref", "refs/remotes/origin/main", "HEAD", cwd=self.clone)
        self.trees = {}
        for name in ("w-merged", "w-closed", "w-open", "w-nopr", "w-dirty", "w-unpushed", "w-proc", "w-job"):
            p = os.path.join(self.work, "session-g", "trees", name)
            git("worktree", "add", "-q", "-b", name, p, "main", cwd=self.clone)
            git("update-ref", f"refs/remotes/origin/{name}", "HEAD", cwd=p)          # push 済みの形
            self.trees[name] = p
        for name in ("w-dirty", "w-unpushed", "w-proc", "w-job"):
            self.PRS = dict(self.PRS, **{name: [{"number": 20, "state": "closed", "merged_at": "2026-12-13T00:00:00Z"}]})
        with open(os.path.join(self.trees["w-dirty"], "x.txt"), "w") as f:
            f.write("手の変更\n")
        git("commit", "-q", "--allow-empty", "-m", "local only", cwd=self.trees["w-unpushed"])
        for name in ("w-ignored", "w-pycache"):                                      # #263 C：.gitignore された物
            p = os.path.join(self.work, "session-g", "trees", name)
            git("worktree", "add", "-q", "-b", name, p, "main", cwd=self.clone)
            git("update-ref", f"refs/remotes/origin/{name}", "HEAD", cwd=p)
            self.trees[name] = p
            self.PRS = dict(self.PRS, **{name: [{"number": 21, "state": "closed", "merged_at": "2026-12-13T00:00:00Z"}]})
        with open(os.path.join(self.clone, ".git", "info", "exclude"), "a") as f:    # 無視の決めは、全ての木に共通の場所
            f.write("*.npz\nout/\n__pycache__/\n*.pyc\n.pytest_cache/\n")
        os.makedirs(os.path.join(self.trees["w-ignored"], "out"))
        with open(os.path.join(self.trees["w-ignored"], "out", "r.npz"), "w") as f:
            f.write("結果\n")
        os.makedirs(os.path.join(self.trees["w-pycache"], ".pytest_cache"))
        with open(os.path.join(self.trees["w-pycache"], ".pytest_cache", "README.md"), "w") as f:   # 空の場所は git に出ない
            f.write("x")
        os.makedirs(os.path.join(self.trees["w-pycache"], "__pycache__"))
        with open(os.path.join(self.trees["w-pycache"], "__pycache__", "m.cpython-313.pyc"), "w") as f:
            f.write("x")
        p = os.path.join(self.work, "session-g", "trees", "w-detached")
        git("worktree", "add", "-q", "--detach", p, "main", cwd=self.clone)
        self.trees["w-detached"] = p
        p = os.path.join(self.work, "session-g", "trees", "w-detached-off")          # 切り離した head・main に無い commit
        git("worktree", "add", "-q", "--detach", p, "main", cwd=self.clone)
        git("commit", "-q", "--allow-empty", "-m", "off main", cwd=p)
        git("update-ref", "refs/remotes/origin/keep-off", "HEAD", cwd=p)             # push 済み（未 push の判定とは分ける）
        self.trees["w-detached-off"] = p
        os.makedirs(os.path.join(self.proc, "4242"))                                 # 中に作業の場所を持つ処理
        os.symlink(self.trees["w-proc"], os.path.join(self.proc, "4242", "cwd"))
        jd = os.path.join(self.work, "session-g", "jobs", "j1")                     # 流れているジョブ（exit の印が無い・処理が生きている）
        os.makedirs(jd)
        with open(os.path.join(jd, "job.json"), "w") as f:
            json.dump({"cwd": self.trees["w-job"], "pid": 5151}, f)
        os.makedirs(os.path.join(self.proc, "5151"))
        self.gh_calls = []

    def run_(self, argv, **kw):
        if argv[0] == "gh":
            self.gh_calls.append(argv)
            branch = argv[-1].split("head=o:")[1].split("&")[0]
            return subprocess.CompletedProcess(argv, 0, json.dumps(self.PRS.get(branch, [])), "")
        kw.pop("env", None)
        return subprocess.run(argv, env=GENV, **kw)

    def rows(self, role="g"):
        out = io.StringIO()
        a = AE.argparse.Namespace(work=self.work, role=role)
        AE.tree_rows(a, self.run_, out, proc=self.proc)
        return out.getvalue()

    def rm(self, path, role="g"):
        out = io.StringIO()
        a = AE.argparse.Namespace(work=self.work, role=role, path=path)
        return AE.worktree_rm(a, self.run_, out, "", proc=self.proc), out.getvalue()

    def kind(self, text, name):
        line = next(l for l in text.splitlines() if l.strip().startswith("- [") and self.trees[name] in l)
        return "候補" if "[消してよい候補]" in line else "残す"

    def test_known_answer_rows(self):
        t = self.rows()
        want = {"w-merged": "候補", "w-closed": "候補", "w-detached": "候補", "w-open": "残す", "w-nopr": "残す",
                "w-dirty": "残す", "w-unpushed": "残す", "w-proc": "残す", "w-job": "残す", "w-detached-off": "残す", "w-ignored": "残す", "w-pycache": "候補"}
        self.assertEqual({n: self.kind(t, n) for n in want}, want, t)
        self.assertIn("commit していない変更 1", t)
        self.assertIn("push していない commit 1", t)
        self.assertIn("中に作業の場所を持つ処理 1", t)
        self.assertIn("流れているジョブ 1", t)
        self.assertIn("#13 開いている", t)
        self.assertIn("PR 無し", t)
        self.assertIn("切り離した head・main に在る", t)
        self.assertIn("消してよい候補 4・残す 8", t)
        self.assertIn("無視された物（.gitignore。出力など）1", t)
        line = next(l for l in t.splitlines() if self.trees["w-ignored"] + "（" in l)
        self.assertNotIn("commit していない変更", line)                                  # 無視された物の判定で残す（別の理由でない）
        self.assertIn("切り離した head・main に無い", t)
        self.assertNotIn(self.clone + "（", t)                                            # 主の木は並べない

    def test_finished_job_does_not_block(self):
        with open(os.path.join(self.work, "session-g", "jobs", "j1", "exit"), "w") as f:
            f.write("0\n")
        self.assertEqual(self.kind(self.rows(), "w-job"), "候補")

    def test_unreadable_github_keeps(self):
        self.run_ = lambda argv, **kw: (subprocess.CompletedProcess(argv, 1, "", "HTTP 502") if argv[0] == "gh"
                                        else subprocess.run(argv, env=GENV, **{k: v for k, v in kw.items() if k != "env"}))
        t = self.rows()
        self.assertEqual(self.kind(t, "w-merged"), "残す")
        self.assertIn("読めない（GitHub）", t)

    def test_unreadable_ignored_files_keep(self):
        real = self.run_
        self.run_ = lambda argv, **kw: (subprocess.CompletedProcess(argv, 128, "", "error") if "--ignored" in argv
                                        else real(argv, **kw))
        t = self.rows()
        self.assertEqual(self.kind(t, "w-merged"), "残す")
        self.assertIn("無視された物を読めない", t)

    def test_process_and_job_below_the_tree_and_unreadable_proc(self):
        """#263 E の Minor：処理・ジョブの作業の場所が木の下の場所でも残す。/proc が読めなければ残す。"""
        sub = os.path.join(self.trees["w-merged"], "a", "b")
        os.makedirs(sub)
        os.makedirs(os.path.join(self.proc, "7777"))
        os.symlink(sub, os.path.join(self.proc, "7777", "cwd"))
        self.assertIn("中に作業の場所を持つ処理 1", next(l for l in self.rows().splitlines() if self.trees["w-merged"] + "（" in l))
        os.remove(os.path.join(self.proc, "7777", "cwd"))
        jd = os.path.join(self.work, "session-g", "jobs", "j2")
        os.makedirs(jd)
        with open(os.path.join(jd, "job.json"), "w") as f:
            json.dump({"cwd": os.path.join(self.trees["w-closed"], "x"), "pid": 7777}, f)
        self.assertIn("流れているジョブ 1", next(l for l in self.rows().splitlines() if self.trees["w-closed"] + "（" in l))
        self.proc = os.path.join(self.tmp, "no-proc")
        self.assertIn("中の処理を読めない", next(l for l in self.rows().splitlines() if self.trees["w-detached"] + "（" in l))

    def test_latest_pr_decides_and_paths_are_compared_by_realpath(self):
        self.PRS = dict(self.PRS, **{"w-merged": [{"number": 30, "state": "closed", "merged_at": "2026-12-13T00:00:00Z"},
                                                  {"number": 31, "state": "open", "merged_at": None}]})
        self.assertEqual(self.kind(self.rows(), "w-merged"), "残す")                        # 最新の PR（#31）が開いている
        self.PRS = dict(self.PRS, **{"w-merged": [{"number": 30, "state": "closed", "merged_at": "2026-12-13T00:00:00Z"}]})
        link = os.path.join(self.tmp, "link-to-trees")
        os.symlink(os.path.join(self.work, "session-g", "trees"), link)
        code, out = self.rm(os.path.join(link, "w-merged"))                                # リンクを通した道でも同じ木
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.exists(self.trees["w-merged"]))

    def test_rm_refuses_each_kept_tree_and_removes_a_candidate(self):
        for name in ("w-open", "w-nopr", "w-dirty", "w-unpushed", "w-proc", "w-job", "w-ignored"):
            with self.subTest(name=name):
                code, out = self.rm(self.trees[name])
                self.assertEqual(code, 1, out)
                self.assertIn("=== 断った", out)
                self.assertTrue(os.path.isdir(self.trees[name]))
        self.assertTrue(os.path.exists(os.path.join(self.trees["w-ignored"], "out", "r.npz")))   # 無視された結果が残る
        code, out = self.rm(self.trees["w-merged"])
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.exists(self.trees["w-merged"]))
        self.assertNotIn(self.trees["w-merged"], git("worktree", "list", cwd=self.clone))

    def test_rm_refuses_other_roles_and_the_main_tree(self):
        code, out = self.rm(self.trees["w-merged"], role="a")
        self.assertEqual(code, 1)
        self.assertIn("役割 a のクローンの作業の木でない", out)
        self.assertTrue(os.path.isdir(self.trees["w-merged"]))
        code, out = self.rm(self.clone)
        self.assertEqual(code, 1)
        self.assertTrue(os.path.isdir(self.clone))

    def test_rm_has_no_force(self):
        with open(os.path.join(os.path.dirname(HERE), "tools", "ops", "arh_env.py"), encoding="utf-8") as f:
            src = f.read()
        body = src[src.index("def worktree_rm("):src.index("def main(")]
        self.assertNotIn("--force", body)
        self.assertNotIn('"-f"', body)

    def test_status_role_option_prints_the_rows(self):
        a = AE.main(["--work", self.work, "status", "--role", "g"], run=lambda argv, **kw: subprocess.CompletedProcess(argv, 0, "", ""),
                    out=io.StringIO(), home=self.tmp)
        self.assertIn(a, (0, 1))


if __name__ == "__main__":
    unittest.main()
