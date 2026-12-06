"""tools/ops/preserve.py（v0.1 の保全）の試験。gh は偽、置き先の遠くは手元の bare のリポジトリ（本物の git）。"""
import datetime as dt
import importlib.util
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("preserve", os.path.join(HERE, "..", "tools", "ops", "preserve.py"))
PV = importlib.util.module_from_spec(spec)
spec.loader.exec_module(PV)
NOW = dt.datetime(2026, 12, 6, 9, 0, 0, tzinfo=dt.timezone.utc)
GIT_ENV = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


class Box:
    """偽の家（作業の場所・記憶・設定）と、置き先の遠く（bare）。gh は偽、git は本物（URL を bare に差し替える）。"""

    def __init__(self):
        self.root = tempfile.mkdtemp(prefix="arh-pv-test-")
        self.home = os.path.join(self.root, "home")
        self.work = os.path.join(self.home, "work")
        self.mem = os.path.join(self.home, ".claude", "projects", PV.slug(self.work), "memory")
        os.makedirs(self.mem)
        self.w(os.path.join(self.work, "CLAUDE.md"), "# 共通の決まり\n")
        self.w(os.path.join(self.home, ".claude", "settings.json"), '{"permissions": {"allow": []}}\n')
        self.w(os.path.join(self.mem, "MEMORY.md"), "- [a](a.md) — x\n")
        self.w(os.path.join(self.mem, "a.md"), "---\nname: a\n---\n本文\n")
        self.bare = os.path.join(self.root, "dest.git")
        seed = os.path.join(self.root, "seed")
        for c in (["git", "init", "-q", "--bare", "-b", "main", self.bare], ["git", "init", "-q", "-b", "main", seed]):
            subprocess.run(c, check=True, env=GIT_ENV)
        self.w(os.path.join(seed, "README.md"), "seed\n")
        g = ["git", "-C", seed, "-c", "user.name=t", "-c", "user.email=t-at-example", "-c", "commit.gpgsign=false"]
        subprocess.run(g + ["add", "-A"], check=True, env=GIT_ENV)
        subprocess.run(g + ["commit", "-qm", "seed"], check=True, env=GIT_ENV)
        subprocess.run(["git", "-C", seed, "push", "-q", self.bare, "main"], check=True, env=GIT_ENV)
        self.vis = [{"private": True, "visibility": "private"}]
        self.calls = []
        self.gh_fail = False

    @staticmethod
    def w(p, text):
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)

    def run(self, argv, **kw):
        self.calls.append(list(argv))
        if argv[0] == "gh":
            assert argv[1] == "api" and "-X" not in argv                 # 読み取りだけ
            if "commits/main" in argv[2]:
                return subprocess.CompletedProcess(argv, 0, "a" * 40 + "\n", "")
            if self.gh_fail:
                return subprocess.CompletedProcess(argv, 1, "", "Not Found")
            v = self.vis.pop(0) if len(self.vis) > 1 else self.vis[0]
            return subprocess.CompletedProcess(argv, 0, json.dumps(v), "")
        assert argv[0] == "git" and "--force" not in argv and "-f" not in argv
        assert argv[1:5] == PV.GIT_AUTH and kw.get("env", {}).get("GIT_TERMINAL_PROMPT") == "0"   # C の軽微 2
        argv = [self.bare if a == f"https://github.com/{PV.DEST}.git" else a for a in argv]
        argv = [a for i, a in enumerate(argv) if not (1 <= i <= 4)]                           # 手元の bare には認証が要らない
        kw.pop("env", None)
        return subprocess.run(argv, env=GIT_ENV, **kw)

    def main(self, *args):
        out = io.StringIO()
        code = PV.main(["--work", self.work, *args], run=self.run, now=lambda: NOW, home=self.home,
                       tmp_parent=self.root, out=out)
        return code, out.getvalue()

    def remote_files(self):
        p = subprocess.run(["git", "--git-dir", self.bare, "ls-tree", "-r", "--name-only", "main"],
                           capture_output=True, text=True, env=GIT_ENV, check=True)
        return sorted(p.stdout.split())

    def close(self):
        shutil.rmtree(self.root, ignore_errors=True)


class PreserveTests(unittest.TestCase):
    def setUp(self):
        self.b = Box()
        self.addCleanup(self.b.close)

    def test_copies_only_the_allow_list_with_manifest(self):
        self.b.w(os.path.join(self.b.home, ".claude", ".credentials.json"), "{}")   # 一覧の外：写さない
        self.b.w(os.path.join(self.b.home, ".claude", "history.jsonl"), "{}\n")
        code, out = self.b.main()
        self.assertEqual(code, 0, out)
        self.assertIn("PRESERVE DONE：snapshots/20261206T090000Z（4 ファイル）", out)
        base = "snapshots/20261206T090000Z/"
        self.assertEqual(self.b.remote_files(), sorted(["README.md"] + [base + x for x in (
            "CLAUDE.md", "claude/settings.json", "memory/MEMORY.md", "memory/a.md", "MANIFEST.json")]))
        man = json.loads(subprocess.run(["git", "--git-dir", self.b.bare, "show", f"main:{base}MANIFEST.json"],
                                        capture_output=True, text=True, env=GIT_ENV, check=True).stdout)
        self.assertEqual(man["visibility"], {"private": True, "visibility": "private"})
        self.assertEqual(len(man["files"]), 4)
        self.assertEqual(man["harness_main"], "a" * 40)
        self.assertEqual(os.listdir(self.b.root).count("dest"), 0)                   # 一時の場所は消える
        self.assertFalse([n for n in os.listdir(self.b.root) if n.startswith("arh-preserve-")])

    def test_dry_run_clones_and_writes_nothing(self):
        code, out = self.b.main("--dry-run")
        self.assertEqual(code, 0, out)
        self.assertIn("DRY-RUN", out)
        self.assertFalse(any(c[0] == "git" for c in self.b.calls))
        self.assertEqual(self.b.remote_files(), ["README.md"])

    def test_not_private_or_unreadable_dest_stops_before_anything(self):
        for vis in ({"private": False, "visibility": "public"}, {"private": True, "visibility": "internal"},
                    {"private": "true", "visibility": "private"}):
            self.b.vis, self.b.calls = [vis], []
            code, out = self.b.main()
            self.assertEqual(code, 1, vis)
            self.assertIn("非公開でない", out)
            self.assertFalse(any(c[0] == "git" for c in self.b.calls), vis)
        self.b.gh_fail, self.b.calls = True, []
        code, out = self.b.main()
        self.assertEqual(code, 1)
        self.assertIn("置き先を読めない（無いか、権限が無い）", out)
        self.assertEqual(self.b.remote_files(), ["README.md"])

    def test_visibility_is_read_again_just_before_push(self):
        self.b.vis = [{"private": True, "visibility": "private"}, {"private": False, "visibility": "public"}]
        code, out = self.b.main()
        self.assertEqual(code, 1)
        self.assertIn("非公開でない", out)
        self.assertFalse(any(c[0] == "git" and "push" in c for c in self.b.calls))
        self.assertEqual(self.b.remote_files(), ["README.md"])

    def test_secret_shapes_stop_without_writing_and_without_echoing_the_value(self):
        shapes = {"github-token": "gh" + "p_" + "A" * 36, "anthropic-key": "sk-" + "ant-" + "B" * 30,
                  "private-key": "-----BEGIN OPENSSH " + "PRIVATE KEY-----", "bearer": "Bearer " + "C" * 30,
                  "aws-key": "AKIA" + "D" * 16, "slack-token": "xox" + "b-" + "1" * 20,
                  "password-assign": "pass" + "word = hunter2hunter2",
                  "token-assign": "API_" + "KEY=" + "F" * 24, "jwt": "eyJ" + "a" * 12 + ".eyJ" + "b" * 12 + ".sig",
                  "authorization-header": "Authorization: " + "token " + "G" * 20,
                  "url-credentials": "https://" + "user:" + "pw123@" + "example.invalid/x"}
        for name, value in shapes.items():
            self.b.w(os.path.join(self.b.mem, "leak.md"), f"本文 {value} おわり\n")
            self.b.calls = []
            code, out = self.b.main()
            self.assertEqual(code, 1, name)
            self.assertIn(f"memory/leak.md：{name}", out)
            self.assertNotIn(value, out)
            self.assertFalse(any(c[0] == "git" for c in self.b.calls), name)
        os.unlink(os.path.join(self.b.mem, "leak.md"))
        self.b.w(os.path.join(self.b.work, "CLAUDE.md"), "github" + "_pat_" + "E" * 30 + "\n")
        code, out = self.b.main()
        self.assertEqual(code, 1)
        self.assertIn("CLAUDE.md：github-token", out)
        self.assertEqual(self.b.remote_files(), ["README.md"])

    def test_memory_dir_shapes_stop(self):
        self.b.w(os.path.join(self.b.mem, "x.txt"), "x")                             # .md でない
        code, out = self.b.main()
        self.assertEqual((code, "に .md でない物がある" in out), (1, True))
        os.unlink(os.path.join(self.b.mem, "x.txt"))
        os.symlink(os.path.join(self.b.home, ".claude", "settings.json"), os.path.join(self.b.mem, "link.md"))
        code, out = self.b.main()
        self.assertEqual((code, "memory/link.md：リンクか通常のファイルでない" in out), (1, True))
        os.unlink(os.path.join(self.b.mem, "link.md"))
        self.b.w(os.path.join(self.b.mem, "bin.md"), "")
        with open(os.path.join(self.b.mem, "bin.md"), "wb") as f:
            f.write(b"\xff\xfe\x00")
        code, out = self.b.main()
        self.assertEqual((code, "UTF-8" in out), (1, True))
        os.unlink(os.path.join(self.b.mem, "bin.md"))
        os.mkdir(os.path.join(self.b.mem, "dir.md"))                               # 通常のファイルでない
        code, out = self.b.main()
        self.assertEqual((code, "memory/dir.md：リンクか通常のファイルでない" in out), (1, True))
        os.rmdir(os.path.join(self.b.mem, "dir.md"))
        shutil.rmtree(self.b.mem)
        code, out = self.b.main()
        self.assertEqual((code, "記憶の場所が無い" in out), (1, True))

    def test_credential_like_names_are_refused(self):
        for n in (".credentials.json", "hosts.yml", "tok.env", "k.pem", "a.key", "id_rsa", "id_ed25519.pub", ".netrc"):
            self.assertTrue(PV.DENY_NAMES.search("x/" + n), n)
        self.assertIsNone(PV.DENY_NAMES.search("memory/envelope.md"))
        self.assertIsNone(PV.DENY_NAMES.search("claude/settings.json"))

    def test_append_only_same_stamp_stops_and_old_snapshots_stay(self):
        self.assertEqual(self.b.main()[0], 0)
        before = self.b.remote_files()
        self.b.w(os.path.join(self.b.mem, "b.md"), "新しい\n")
        code, out = self.b.main()                                                     # 同じ日時
        self.assertEqual(code, 1)
        self.assertIn("既に在る", out)
        self.assertEqual(self.b.remote_files(), before)

    def test_push_rejected_when_remote_moved_stops(self):
        real = self.b.run

        def run(argv, **kw):
            if argv[0] == "git" and "push" in argv:                                   # 押す前に遠くが進んだ
                other = os.path.join(self.b.root, "other")
                subprocess.run(["git", "clone", "-q", self.b.bare, other], check=True, env=GIT_ENV)
                Box.w(os.path.join(other, "z.md"), "z\n")
                g = ["git", "-C", other, "-c", "user.name=t", "-c", "user.email=t-at-example", "-c", "commit.gpgsign=false"]
                subprocess.run(g + ["add", "-A"], check=True, env=GIT_ENV)
                subprocess.run(g + ["commit", "-qm", "z"], check=True, env=GIT_ENV)
                subprocess.run(["git", "-C", other, "push", "-q", "origin", "main"], check=True, env=GIT_ENV)
            return real(argv, **kw)
        self.b.run = run
        code, out = self.b.main()
        self.assertEqual(code, 1)
        self.assertIn("git push に失敗", out)
        self.assertEqual(self.b.remote_files(), ["README.md", "z.md"])                # 遠くの物は消えていない

    def test_gate_refuses_credential_like_names(self):
        p = os.path.join(self.b.mem, "a.md")                                          # 中身は通る物
        for rel in ("memory/tok.env", "claude/.credentials.json", "x/id_rsa"):
            self.assertEqual(PV.gate([(p, rel)]), [f"{rel}：名が認証の置き場の形"], rel)
        self.assertEqual(PV.gate([(p, "memory/a.md")]), [])

    def test_non_add_change_in_dest_stops_before_commit(self):
        real = self.b.run

        def run(argv, **kw):
            if argv[0] == "git" and "status" in argv:
                return subprocess.CompletedProcess(argv, 0, "A  snapshots/x\n M README.md\n", "")
            return real(argv, **kw)
        self.b.run = run
        code, out = self.b.main()
        self.assertEqual(code, 1)
        self.assertIn("足す以外の変更", out)
        self.assertFalse(any(c[0] == "git" and ("commit" in c or "push" in c) for c in self.b.calls))
        self.assertEqual(self.b.remote_files(), ["README.md"])

    def test_content_changed_after_reading_is_not_copied(self):
        """E 7454690983 の重要 1 の再現：git clone の瞬間に記憶の 1 ファイルをトークンの形に替えても、写るのは門を通った中身。"""
        real = self.b.run
        tok = "gh" + "p_" + "H" * 36
        a = os.path.join(self.b.mem, "a.md")
        with open(a, "rb") as f:
            orig = f.read()

        def run(argv, **kw):
            if argv[0] == "git" and "clone" in argv:
                Box.w(a, f"差し替え {tok}\n")
            return real(argv, **kw)
        self.b.run = run
        code, out = self.b.main()
        self.assertEqual(code, 0, out)
        got = subprocess.run(["git", "--git-dir", self.b.bare, "show", "main:snapshots/20261206T090000Z/memory/a.md"],
                             capture_output=True, env=GIT_ENV, check=True).stdout
        self.assertEqual(got, orig)
        self.assertNotIn(tok.encode(), got)

    def test_written_tree_is_checked_again_before_commit(self):
        from unittest import mock
        real_load = PV.load
        n = {"c": 0}

        def load(files):
            n["c"] += 1
            items, hits = real_load(files)
            if n["c"] == 2:                                                           # 置き先に書いた木の読み直し
                items = [(r, d + b" x") if r == "memory/a.md" else (r, d) for r, d in items]
            return items, hits
        with mock.patch.object(PV, "load", load):
            code, out = self.b.main()
        self.assertEqual(code, 1)
        self.assertIn("MANIFEST の SHA と合わない", out)
        self.assertFalse(any(c[0] == "git" and ("commit" in c or "push" in c) for c in self.b.calls))
        self.assertEqual(self.b.remote_files(), ["README.md"])

    def test_memory_dir_symlink_stops(self):
        real = self.b.mem + "-real"
        os.rename(self.b.mem, real)
        os.symlink(real, self.b.mem)
        code, out = self.b.main()
        self.assertEqual((code, "記憶の場所が無いか、リンク" in out), (1, True))

    def test_dest_is_not_a_public_repository(self):
        self.assertNotIn(PV.DEST, PV.PUBLIC)
        self.assertEqual(PV.DEST, "t0m0h1r0/ai-research-preserve")


if __name__ == "__main__":
    unittest.main()
