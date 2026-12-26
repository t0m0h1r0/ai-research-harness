"""push の前の門（arh/hooks/pre-push）を、本物の git の push の道で確かめる（#1 B 7523989988 の「漏えいの検査の門」）。

門の本体を直に流して通る事だけでなく、実際の `git push` で次を見る：
  - 禁止の値を含む commit は拒まれ、置き先に届かない。ふつうの commit は通る。
  - 門が無い・版が合わない（pin ≠ 写しの版）・写しに変更が在る事を見つける（push が止まる／--check-gates が 1）。
  - 新しいクローン（init.templateDir）・復元（restore.py の門の置き方）・版上げ（写しと pin を替える）の後も、門が働く。
偽の置き場・偽の禁止の値・手元の bare だけを使う。本物の /opt・利用者の git の設定は読まない。
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import old_team  # noqa: E402,F401  前の役の文字の試験
import importlib.util
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
spec = importlib.util.spec_from_file_location("restore_gp", os.path.join(ROOT, "tools", "ops", "restore.py"))
RS = importlib.util.module_from_spec(spec)
import sys  # noqa: E402
sys.path.insert(0, os.path.join(ROOT, "tools", "ops"))
spec.loader.exec_module(RS)
SECRET = "-".join(["FAKE", "GATE", "VALUE", "FOR", "PUSH", "TESTS"])          # 偽の禁止の値（実行時に組み立てる）


class GatePushTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="arh-gate-push-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "ARH_"))}
        who = "gate-test" + "@" + "users.noreply.github.com"                    # 門が通す名乗りの形（実行時に組み立てる）
        self.env.update(HOME=self.tmp, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.path.join(self.tmp, ".gitconfig"),
                        GIT_AUTHOR_NAME="gate-test", GIT_AUTHOR_EMAIL=who, GIT_COMMITTER_NAME="gate-test",
                        GIT_COMMITTER_EMAIL=who)
        self.opt = os.path.join(self.tmp, "opt")
        self.tool = os.path.join(self.opt, "arh-tool")
        self.local = os.path.join(self.opt, "arh-tool-local")
        os.makedirs(self.local)
        head = self.git("-C", ROOT, "rev-parse", "HEAD").strip()
        self.git("clone", "-q", "--no-checkout", ROOT, self.tool)
        self.git("-C", self.tool, "checkout", "-q", "--detach", head)
        for rel in ("arh/hooks/pre-push", "arh/leakcheck.py"):                 # 試す版（作業の木）の門と検査を写しに
            shutil.copy2(os.path.join(ROOT, rel), os.path.join(self.tool, rel))
        if self.git("-C", self.tool, "status", "--porcelain").strip():
            self.git("-C", self.tool, "commit", "-q", "-am", "試す版の門と検査")
        with open(os.path.join(self.local, "leak-local.toml"), "w") as f:
            f.write(f'forbidden = ["{SECRET}"]\n')
        self.set_pin(self.git("-C", self.tool, "rev-parse", "HEAD").strip())
        self.remote = os.path.join(self.tmp, "remote.git")
        self.git("init", "-q", "--bare", self.remote)
        self.work = os.path.join(self.tmp, "work")
        self.repo = os.path.join(self.work, "session-g", "repo")
        self.git("clone", "-q", self.remote, self.repo)
        self.gate = RS.gate_text(os.path.join(self.tool, "arh", "hooks", "pre-push"), self.opt)

    def git(self, *args, cwd=None, check=True):
        p = subprocess.run(["git", *args], cwd=cwd, env=self.env, capture_output=True, text=True, timeout=120)
        if check and p.returncode != 0:
            raise AssertionError(f"git {args[:3]} 失敗：{p.stderr}")
        return p.stdout

    def set_pin(self, sha):
        with open(os.path.join(self.local, "pin"), "w") as f:
            f.write(sha + "\n")

    def put_gate(self, repo):
        """復元の門の置き方そのもの（restore.py の gates）で置く。"""
        def run(argv, **kw):
            return subprocess.run(argv, env=self.env, **kw)
        RS.gates(run, self.opt, [repo])

    def commit(self, repo, name, text):
        with open(os.path.join(repo, name), "w") as f:
            f.write(text)
        self.git("-C", repo, "add", name)
        self.git("-C", repo, "commit", "-q", "-m", "c " + name)
        return self.git("-C", repo, "rev-parse", "HEAD").strip()

    def push(self, repo):
        return subprocess.run(["git", "-C", repo, "push", "-q", "origin", "HEAD:refs/heads/main"], env=self.env,
                              capture_output=True, text=True, timeout=300)

    def on_remote(self, sha):
        return subprocess.run(["git", "--git-dir", self.remote, "cat-file", "-e", sha + "^{commit}"], env=self.env,
                              capture_output=True).returncode == 0

    def test_forbidden_commit_is_refused_and_a_plain_one_passes(self):
        self.put_gate(self.repo)
        ok = self.commit(self.repo, "a.txt", "ふつうの文\n")
        p = self.push(self.repo)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(self.on_remote(ok))
        bad = self.commit(self.repo, "b.txt", "値：" + SECRET + "\n")
        p = self.push(self.repo)
        self.assertNotEqual(p.returncode, 0)
        self.assertFalse(self.on_remote(bad))                                  # 置き先に届かない
        self.assertNotIn(SECRET, p.stderr + p.stdout)                           # 検査は値を出さない

    def test_without_a_gate_the_push_passes_and_check_gates_finds_it(self):
        bad = self.commit(self.repo, "b.txt", "値：" + SECRET + "\n")
        self.assertEqual(self.push(self.repo).returncode, 0)                   # 門が無いと通ってしまう（危うさの対照）
        self.assertTrue(self.on_remote(bad))

        def run(argv, **kw):
            return subprocess.run(argv, env=self.env, **kw)
        import io
        out = io.StringIO()
        self.assertEqual(RS.check_gates(run, self.work, self.opt, out), 1)
        self.assertIn("| G | session-g/repo | 無い |", out.getvalue())

    def test_pin_mismatch_or_a_changed_copy_stops_every_push(self):
        self.put_gate(self.repo)
        self.set_pin("0" * 40)
        self.commit(self.repo, "a.txt", "ふつうの文\n")
        p = self.push(self.repo)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("道具の版が固定のコミットと違う", p.stderr)
        self.set_pin(self.git("-C", self.tool, "rev-parse", "HEAD").strip())
        with open(os.path.join(self.tool, "stray.txt"), "w") as f:
            f.write("手の変更\n")
        p = self.push(self.repo)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("道具に変更がある", p.stderr)

    def test_a_new_clone_gets_the_gate_through_init_template_dir(self):
        """新しいクローン：restore.py が置く git のひな形の場所（init.templateDir）で、後から作るクローンにも門が入る。"""
        tdir = os.path.join(self.local, "git-template")
        os.makedirs(os.path.join(tdir, "hooks"))
        with open(os.path.join(tdir, "hooks", "pre-push"), "w", encoding="utf-8") as f:
            f.write(self.gate)
        os.chmod(os.path.join(tdir, "hooks", "pre-push"), 0o755)
        self.git("config", "--file", self.env["GIT_CONFIG_GLOBAL"], "init.templateDir", tdir)
        c2 = os.path.join(self.work, "session-c", "repo")
        self.git("clone", "-q", self.remote, c2)
        with open(os.path.join(c2, ".git", "hooks", "pre-push"), encoding="utf-8") as f:
            self.assertEqual(f.read(), self.gate)
        bad = self.commit(c2, "b.txt", "値：" + SECRET + "\n")
        self.assertNotEqual(self.push(c2).returncode, 0)
        self.assertFalse(self.on_remote(bad))

    def test_after_a_version_up_the_gate_follows_the_pin(self):
        """版上げ：写しだけを替えると全ての push が止まる（#223 の形）。写しと pin を一緒に替えると、門は新しい版で働く。"""
        self.put_gate(self.repo)
        self.commit(self.tool, "new-version.txt", "次の版\n")                   # 写しの新しい版（偽）
        self.commit(self.repo, "a.txt", "ふつうの文\n")
        p = self.push(self.repo)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("道具の版が固定のコミットと違う", p.stderr)
        self.set_pin(self.git("-C", self.tool, "rev-parse", "HEAD").strip())
        p = self.push(self.repo)
        self.assertEqual(p.returncode, 0, p.stderr)
        bad = self.commit(self.repo, "b.txt", "値：" + SECRET + "\n")
        self.assertNotEqual(self.push(self.repo).returncode, 0)
        self.assertFalse(self.on_remote(bad))


if __name__ == "__main__":
    unittest.main()
