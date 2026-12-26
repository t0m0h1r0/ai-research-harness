"""tools/ops/preserve.py（v0.1 の保全）の試験。gh は偽、置き先の遠くは手元の bare のリポジトリ（本物の git）。"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import old_team  # noqa: E402,F401  前の役の文字の試験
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
            if any(os.sep + "snapshots" + os.sep in src for src, _ in files):          # 置き先に書いた木の読み直し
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

    # ---- 版 2（その 68）：各役割の残す物・出所・定期の起動・書庫のファイル ----
    def _extra_world(self):
        from unittest import mock
        w = self.b.work
        Box.w(os.path.join(w, "sa", "keep", "a.py"), "print(1)\n")
        Box.w(os.path.join(w, "sa", "keep", "sub", "b.txt"), "b\n")
        with open(os.path.join(w, "sa", "keep", "bin.dat"), "wb") as f:
            f.write(b"\x00\xff\xfe")
        os.makedirs(os.path.join(w, "sa", "keep", ".git"))
        Box.w(os.path.join(w, "sa", "keep", ".git", "config"), "x\n")
        os.makedirs(os.path.join(w, "sa", "keep", "venv-x"))
        os.symlink(os.path.join(self.b.home, ".claude", "settings.json"), os.path.join(w, "sa", "keep", "ln.md"))
        os.symlink(os.path.join(self.b.home, ".claude", "settings.json"), os.path.join(w, "toplink.md"))
        Box.w(os.path.join(w, "sc", "t", "m.py"), "x = 1\n")
        Box.w(os.path.join(w, "sc", "t", "m.txt"), "not matched\n")
        Box.w(os.path.join(w, "top.md"), "始め\n")
        with open(os.path.join(w, "big.log"), "wb") as f:
            f.write(b"a" * (PV.MAX_FILE + 1))
        g = os.path.join(w, "ref", "R", ".git")
        Box.w(os.path.join(g, "config"), '[remote "origin"]\n\turl = https://github.com/x/R.git\n')
        Box.w(os.path.join(g, "HEAD"), "ref: refs/heads/main\n")
        Box.w(os.path.join(g, "refs", "heads", "main"), "c" * 40 + "\n")
        g2 = os.path.join(w, "ref", "S", ".git")
        Box.w(os.path.join(g2, "config"), '[remote "origin"]\n\turl = https://u:' + 'pw@' + '127.0.0.1/S.git\n')
        Box.w(os.path.join(g2, "HEAD"), "ref: refs/heads/dev\n")
        Box.w(os.path.join(g2, "packed-refs"), "# pack\n" + "d" * 40 + " refs/heads/dev\n")
        return [mock.patch.object(PV, "EXTRA", ("sa/keep", "sc/t/*.py", "top.md", "big.log", "gone", "toplink.md")),
                mock.patch.object(PV, "SOURCES_GIT", ("ref/R", "ref/S"))]

    def _with(self, patches, fn):
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        return fn()

    def test_extra_copies_text_and_lists_what_is_skipped(self):
        code, out = self._with(self._extra_world(), self.b.main)
        self.assertEqual(code, 0, out)
        base = "snapshots/20261206T090000Z/"
        got = self.b.remote_files()
        for x in ("extra/sa/keep/a.py", "extra/sa/keep/sub/b.txt", "extra/sc/t/m.py", "extra/top.md"):
            self.assertIn(base + x, got)
        for x in ("extra/sa/keep/bin.dat", "extra/sa/keep/ln.md", "extra/sc/t/m.txt", "extra/big.log",
                  "extra/sa/keep/.git/config"):
            self.assertNotIn(base + x, got)
        man = json.loads(subprocess.run(["git", "--git-dir", self.b.bare, "show", f"main:{base}MANIFEST.json"],
                                        capture_output=True, text=True, env=GIT_ENV, check=True).stdout)
        why = {s["name"]: s["reason"] for s in man["skipped"]}
        names = {f["name"] for f in man["files"]}
        self.assertFalse([n for n in names if "/.git/" in n or "/venv" in n or n.endswith("toplink.md")], names)
        self.assertIn("リンク", why["extra/toplink.md"])
        self.assertIn("文でない", why["extra/sa/keep/bin.dat"])
        self.assertIn("リンク", why["extra/sa/keep/ln.md"])
        self.assertIn("大きい", why["extra/big.log"])
        self.assertEqual(why["extra/gone"], "無い")
        self.assertIn("写さない場所", why["extra/sa/keep/.git"])
        self.assertIn("写さない場所", why["extra/sa/keep/venv-x"])
        src = {os.path.basename(s["path"]): s for s in man["sources"]}
        self.assertEqual((src["R"]["url"], src["R"]["head"]), ("https://github.com/x/R.git", "c" * 40))
        self.assertEqual((src["S"]["url"], src["S"]["head"]), ("https://<伏せた>@127.0.0.1/S.git", "d" * 40))
        self.assertNotIn("pw@", json.dumps(man))

    def test_extra_secret_stops_everything(self):
        patches = self._extra_world()
        Box.w(os.path.join(self.b.work, "sc", "t", "leak.py"), "TOKEN = '" + "gh" + "p_" + "Z" * 36 + "'\n")
        code, out = self._with(patches, self.b.main)
        self.assertEqual(code, 1)
        self.assertIn("extra/sc/t/leak.py：github-token", out)
        self.assertFalse(any(c[0] == "git" for c in self.b.calls))                     # 置き先の写しを取る前に止まる
        self.assertEqual(self.b.remote_files(), ["README.md"])

    def test_triggers_file_is_gated_and_copied(self):
        tf = os.path.join(self.b.root, "triggers.json")
        Box.w(tf, json.dumps([{"name": "F", "cron": "17 */2 * * *", "prompt": "確かめる"}], ensure_ascii=False))
        out = io.StringIO()
        code = PV.main(["--work", self.b.work, "--triggers", tf], run=self.b.run, now=lambda: NOW, home=self.b.home,
                       tmp_parent=self.b.root, out=out)
        self.assertEqual(code, 0, out.getvalue())
        self.assertIn("snapshots/20261206T090000Z/triggers.json", self.b.remote_files())
        Box.w(tf, json.dumps([{"prompt": "Bearer " + "Q" * 30}]))
        out = io.StringIO()
        code = PV.main(["--work", self.b.work, "--triggers", tf], run=self.b.run,
                       now=lambda: NOW + dt.timedelta(seconds=1), home=self.b.home, tmp_parent=self.b.root, out=out)
        self.assertEqual(code, 1)
        self.assertIn("triggers.json：bearer", out.getvalue())

    def _at(self, sec, *args):
        out = io.StringIO()
        code = PV.main(["--work", self.b.work, *args], run=self.b.run, now=lambda: NOW + dt.timedelta(seconds=sec),
                       home=self.b.home, tmp_parent=self.b.root, out=out)
        return code, out.getvalue()

    def _snaps(self):
        return sorted({f.split("/")[1] for f in self.b.remote_files() if f.startswith("snapshots/")})

    def test_same_content_is_not_copied_again(self):
        """v0.2.0-1（#1 F の順）：最新の写しと (名, SHA-256) が全て同じなら、写しも書庫のファイルも作らない。"""
        self.assertEqual(self._at(0)[0], 0)
        code, out = self._at(60)
        self.assertEqual(code, 0, out)
        self.assertIn("PRESERVE SAME：最新の写し snapshots/20261206T090000Z と同じ中身（4 ファイル。置き先の写しの実在と SHA-256 も確かめた）", out)
        self.assertEqual(self._snaps(), ["20261206T090000Z"])
        self.assertEqual(sorted(os.listdir(os.path.join(self.b.home, PV.ARCHIVE_DIR))), ["20261206T090000Z.tar.gz"])
        Box.w(os.path.join(self.b.mem, "a.md"), "---\nname: a\n---\n変えた\n")      # 中身が変われば写す
        code, out = self._at(120)
        self.assertEqual(code, 0, out)
        self.assertIn("PRESERVE DONE：snapshots/20261206T090200Z", out)
        self.assertEqual(self._snaps(), ["20261206T090000Z", "20261206T090200Z"])
        self.assertIn("最新の写し snapshots/20261206T090200Z と同じ中身", self._at(150)[1])   # 比べるのは最新の写し
        os.remove(os.path.join(self.b.mem, "a.md"))                                     # 無くなっただけ（部分集合）も違いと読む
        self.assertIn("PRESERVE DONE：snapshots/20261206T090300Z", self._at(180)[1])
        Box.w(os.path.join(self.b.mem, "b.md"), "新しい記憶\n")                          # E の重要 1：名が増えただけ（上位集合）
        self.assertIn("PRESERVE DONE：snapshots/20261206T090400Z", self._at(240)[1])
        os.rename(os.path.join(self.b.mem, "b.md"), os.path.join(self.b.mem, "c.md"))   # E の重要 2：同じ中身で名だけ変えた
        self.assertIn("PRESERVE DONE：snapshots/20261206T090500Z", self._at(300)[1])
        self.assertIn("snapshots/20261206T090500Z/memory/c.md", self.b.remote_files())
        self.assertIn("PRESERVE SAME：最新の写し snapshots/20261206T090500Z", self._at(360)[1])

    def test_triggers_are_carried_over_when_not_given(self):
        tf = os.path.join(self.b.root, "triggers.json")
        Box.w(tf, json.dumps([{"name": "F", "cron": "17 */2 * * *", "prompt": "確かめる"}], ensure_ascii=False))
        self.assertEqual(self._at(0, "--triggers", tf)[0], 0)
        code, out = self._at(60)                                                         # 渡さない：引き継いで同じ中身
        self.assertEqual(code, 0, out)
        self.assertIn("定期の起動 1（前の写し 20261206T090000Z から引き継いだ：", out)
        self.assertIn("引き継いだ：0 時間前の一覧。定期の起動を替えた後は --triggers で新しい一覧を渡す）", out)
        self.assertIn("PRESERVE SAME", out)
        code, out = self._at(5 * 3600)                                                   # 5 時間の後も同じ中身：古さの数が出る
        self.assertIn("引き継いだ：5 時間前の一覧。", out)                               # E 7528447165 の Minor 2
        Box.w(os.path.join(self.b.work, "CLAUDE.md"), "# 変えた\n")
        code, out = self._at(120)
        self.assertEqual(code, 0, out)
        base = "snapshots/20261206T090200Z/"
        self.assertIn(base + "triggers.json", self.b.remote_files())
        man = json.loads(subprocess.run(["git", "--git-dir", self.b.bare, "show", f"main:{base}MANIFEST.json"],
                                        capture_output=True, text=True, env=GIT_ENV, check=True).stdout)
        self.assertEqual(man["triggers_from"], "20261206T090000Z")
        self.assertIn("triggers.json", [m["name"] for m in man["files"]])
        self.assertIn("本番では前の写しから引き継ぐ", self._at(180, "--dry-run")[1])

    def _edit_remote(self, fn):
        """置き先の遠くを、人が直接いじった形にする（C の #171 の場面）。"""
        seed = os.path.join(self.b.root, "edit")
        shutil.rmtree(seed, ignore_errors=True)
        subprocess.run(["git", "clone", "-q", self.b.bare, seed], check=True, env=GIT_ENV)
        fn(seed)
        g = ["git", "-C", seed, "-c", "user.name=t", "-c", "user.email=t-at-example", "-c", "commit.gpgsign=false"]
        subprocess.run(g + ["add", "-A"], check=True, env=GIT_ENV)
        subprocess.run(g + ["commit", "-qm", "edit"], check=True, env=GIT_ENV)
        subprocess.run(["git", "-C", seed, "push", "-q", "origin", "main"], check=True, env=GIT_ENV)

    def test_broken_latest_snapshot_is_not_taken_as_same(self):
        """C の #171 の重要 1・軽微 2：最新の写しの置き先の側が欠けた・違う・MANIFEST が壊れた時は「同じ」と読まず新しく写す。"""
        base = os.path.join("snapshots", "20261206T090000Z")
        cases = [("欠けた", lambda d: os.remove(os.path.join(d, base, "memory", "a.md")), "無い"),
                 ("中身が違う", lambda d: Box.w(os.path.join(d, base, "memory", "a.md"), "違う\n"), "SHA-256 が合わない"),
                 ("MANIFEST が壊れた", lambda d: Box.w(os.path.join(d, base, "MANIFEST.json"), "{壊れ"), "MANIFEST を読めない")]
        for i, (name, fn, why) in enumerate(cases):
            with self.subTest(name):
                self.b = Box()
                self.addCleanup(self.b.close)                                          # 一時の場所を残さない
                self.assertEqual(self._at(0)[0], 0)
                self._edit_remote(fn)
                code, out = self._at(60)
                self.assertEqual(code, 0, out)
                self.assertIn("MANIFEST と合わない", out)
                self.assertIn(why, out)
                self.assertNotIn("PRESERVE SAME", out)
                self.assertIn("PRESERVE DONE：snapshots/20261206T090100Z（4 ファイル）", out)
                self.assertIn("snapshots/20261206T090100Z/memory/a.md", self.b.remote_files())

    def test_only_date_named_dirs_are_snapshots(self):
        """E の軽微 1：日時の形でない名の場所（後ろに並ぶ名）は、最新の写しと見ない。"""
        self.assertEqual(self._at(0)[0], 0)
        self._edit_remote(lambda d: Box.w(os.path.join(d, "snapshots", "zz-old", "MANIFEST.json"), '{"files": []}'))
        self.assertIn("PRESERVE SAME：最新の写し snapshots/20261206T090000Z", self._at(60)[1])

    def test_given_triggers_are_not_doubled_with_the_carried(self):
        """E の軽微 2：--triggers を渡した時は、前の一覧を足さない（渡した物だけ）。"""
        tf = os.path.join(self.b.root, "triggers.json")
        Box.w(tf, json.dumps([{"name": "F", "prompt": "古い"}], ensure_ascii=False))
        self.assertEqual(self._at(0, "--triggers", tf)[0], 0)
        Box.w(tf, json.dumps([{"name": "F", "prompt": "新しい"}], ensure_ascii=False))
        code, out = self._at(60, "--triggers", tf)
        self.assertEqual(code, 0, out)
        self.assertIn("写す物：5 ファイル", out)
        self.assertNotIn("引き継いだ", out)
        man = json.loads(subprocess.run(["git", "--git-dir", self.b.bare, "show",
                                         "main:snapshots/20261206T090100Z/MANIFEST.json"],
                                        capture_output=True, text=True, env=GIT_ENV, check=True).stdout)
        self.assertEqual([m["name"] for m in man["files"]].count("triggers.json"), 1)
        self.assertNotIn("triggers_from", man)
        got = subprocess.run(["git", "--git-dir", self.b.bare, "show", "main:snapshots/20261206T090100Z/triggers.json"],
                             capture_output=True, text=True, env=GIT_ENV, check=True).stdout
        self.assertIn("新しい", got)

    def _remote_text(self, path):
        return subprocess.run(["git", "--git-dir", self.b.bare, "show", f"main:{path}"],
                              capture_output=True, text=True, env=GIT_ENV, check=True).stdout

    def test_triggers_carried_from_the_newest_intact_snapshot(self):
        """C の #171・#172 の軽微：最新の写しが壊れていれば、無傷な一番新しい写しから一覧を引き継ぐ。"""
        tf = os.path.join(self.b.root, "triggers.json")
        Box.w(tf, json.dumps([{"name": "F", "prompt": "一の一覧"}], ensure_ascii=False))
        self.assertEqual(self._at(0, "--triggers", tf)[0], 0)                            # 090000Z：一
        Box.w(tf, json.dumps([{"name": "F", "prompt": "二の一覧"}], ensure_ascii=False))
        Box.w(os.path.join(self.b.work, "CLAUDE.md"), "# 二\n")
        self.assertEqual(self._at(60, "--triggers", tf)[0], 0)                           # 090100Z：二
        Box.w(os.path.join(self.b.work, "CLAUDE.md"), "# 三\n")
        self.assertEqual(self._at(120)[0], 0)                                             # 090200Z：二を引き継ぐ
        self._edit_remote(lambda d: os.remove(os.path.join(d, "snapshots", "20261206T090200Z", "CLAUDE.md")))
        code, out = self._at(180)                                                         # 最新が壊れた：二（一ではない）
        self.assertEqual(code, 0, out)
        self.assertIn("最新の写し snapshots/20261206T090200Z が MANIFEST と合わない", out)
        self.assertIn("前の写し 20261206T090100Z から引き継いだ：", out)
        self.assertIn("を渡す。最新の写しは壊れていたので、無傷な一番新しい写しから", out)
        man = json.loads(self._remote_text("snapshots/20261206T090300Z/MANIFEST.json"))
        self.assertEqual(man["triggers_from"], "20261206T090100Z")
        self.assertIn("二の一覧", self._remote_text("snapshots/20261206T090300Z/triggers.json"))
        for stamp in ("20261206T090300Z", "20261206T090100Z"):                            # 090300Z・090100Z も壊す：一
            self._edit_remote(lambda d, st=stamp: os.remove(os.path.join(d, "snapshots", st, "CLAUDE.md")))
        code, out = self._at(240)
        self.assertEqual(code, 0, out)
        self.assertIn("前の写し 20261206T090000Z から引き継いだ", out)
        self.assertIn("一の一覧", self._remote_text("snapshots/20261206T090400Z/triggers.json"))

    def test_no_intact_snapshot_no_carry(self):
        """無傷な写しが 1 つも無ければ、壊れた写しからは引き継がない（一覧なしで写す）。"""
        tf = os.path.join(self.b.root, "triggers.json")
        Box.w(tf, json.dumps([{"name": "F", "prompt": "壊れた写しの一覧"}], ensure_ascii=False))
        self.assertEqual(self._at(0, "--triggers", tf)[0], 0)
        self._edit_remote(lambda d: os.remove(os.path.join(d, "snapshots", "20261206T090000Z", "CLAUDE.md")))
        code, out = self._at(60)
        self.assertEqual(code, 0, out)
        self.assertIn("定期の起動 0", out)
        self.assertNotIn("snapshots/20261206T090100Z/triggers.json", self.b.remote_files())

    def test_carried_triggers_are_gated(self):
        seed = os.path.join(self.b.root, "plant")
        subprocess.run(["git", "clone", "-q", self.b.bare, seed], check=True, env=GIT_ENV)
        d = os.path.join(seed, "snapshots", "20261201T000000Z")
        tj = json.dumps([{"prompt": "Bearer " + "Q" * 30}])
        Box.w(os.path.join(d, "triggers.json"), tj)
        import hashlib
        Box.w(os.path.join(d, "MANIFEST.json"), json.dumps({"files": [{"name": "triggers.json",
                                                                       "sha256": hashlib.sha256(tj.encode()).hexdigest()}]}))
        g = ["git", "-C", seed, "-c", "user.name=t", "-c", "user.email=t-at-example", "-c", "commit.gpgsign=false"]
        subprocess.run(g + ["add", "-A"], check=True, env=GIT_ENV)
        subprocess.run(g + ["commit", "-qm", "plant"], check=True, env=GIT_ENV)
        subprocess.run(["git", "-C", seed, "push", "-q", "origin", "main"], check=True, env=GIT_ENV)
        code, out = self._at(0)
        self.assertEqual(code, 1, out)
        self.assertIn("前の写しの定期の起動の一覧が門に当たった", out)
        self.assertNotIn("Q" * 30, out)
        self.assertEqual(self._snaps(), ["20261201T000000Z"])

    def test_archive_file_outside_github(self):
        import tarfile
        code, out = self.b.main()
        self.assertEqual(code, 0, out)
        d = os.path.join(self.b.home, PV.ARCHIVE_DIR)
        p = os.path.join(d, "20261206T090000Z.tar.gz")
        self.assertEqual((os.stat(d).st_mode & 0o777, os.stat(p).st_mode & 0o777), (0o700, 0o600))
        with tarfile.open(p) as tar:
            names = sorted(m.name for m in tar.getmembers() if m.isfile())
        self.assertEqual(names, sorted("20261206T090000Z/" + x for x in (
            "CLAUDE.md", "claude/settings.json", "memory/MEMORY.md", "memory/a.md", "MANIFEST.json")))
        self.assertIn("書庫のファイル：~/arh-preserve-archive/20261206T090000Z.tar.gz", out)
        with self.assertRaises(PV.Stop):                                               # 上書きしない
            PV.archive(os.path.join(self.b.root), self.b.home, "20261206T090000Z")

    def test_token_only_url_is_masked_and_manifest_is_gated(self):
        """E 7455170485 の重要 1：利用者の情報がトークンだけの URL も伏せる。MANIFEST そのものも門を通す。"""
        g = os.path.join(self.b.work, "ref", "T", ".git")
        tok = "gh" + "p_" + "J" * 36
        Box.w(os.path.join(g, "config"), '[remote "origin"]\n\turl = https://' + tok + '@github.com/x/T.git\n')
        Box.w(os.path.join(g, "HEAD"), "e" * 40 + "\n")
        self.assertEqual(PV.source_of(os.path.join(self.b.work, "ref", "T"))["url"], "https://<伏せた>@github.com/x/T.git")
        from unittest import mock
        with mock.patch.object(PV, "SOURCES_GIT", ("ref/T",)):
            code, out = self.b.main()
        self.assertEqual(code, 0, out)
        man = subprocess.run(["git", "--git-dir", self.b.bare, "show", "main:snapshots/20261206T090000Z/MANIFEST.json"],
                             capture_output=True, text=True, env=GIT_ENV, check=True).stdout
        self.assertNotIn(tok, man)
        # 写さない物の名にトークンの形が入る（文でない物の名）：MANIFEST の門で止まり、写しを取らない
        with open(os.path.join(self.b.work, "bin-" + tok + ".dat"), "wb") as f:
            f.write(b"\xff\x00")
        self.b.calls = []
        with mock.patch.object(PV, "EXTRA", ("bin-" + tok + ".dat",)):
            code, out = self.b.main()
        self.assertEqual(code, 1)
        self.assertIn("MANIFEST.json：github-token", out)
        self.assertNotIn(tok, out)
        self.assertFalse(any(c[0] == "git" for c in self.b.calls))

    def test_url_with_a_secret_elsewhere_is_masked_whole(self):
        g = os.path.join(self.b.work, "ref", "U", ".git")
        Box.w(os.path.join(g, "config"), '[remote "origin"]\n\turl = https://github.com/x/U.git?t=' + "gh" + "p_" + "K" * 36 + "\n")
        Box.w(os.path.join(g, "HEAD"), "f" * 40 + "\n")
        self.assertEqual(PV.source_of(os.path.join(self.b.work, "ref", "U"))["url"], "伏せた（認証の形）")

    def test_written_manifest_is_checked_again(self):
        from unittest import mock
        real_load = PV.load

        def load(files):
            items, hits = real_load(files)
            if any(os.sep + "snapshots" + os.sep in src for src, _ in files):
                items = [(r, d + b" " if r == "MANIFEST.json" else d) for r, d in items]
            return items, hits
        with mock.patch.object(PV, "load", load):
            code, out = self.b.main()
        self.assertEqual(code, 1)
        self.assertIn("MANIFEST の SHA と合わない", out)
        self.assertEqual(self.b.remote_files(), ["README.md"])

    def test_archive_place_is_checked_before_clone(self):
        d = os.path.join(self.b.home, PV.ARCHIVE_DIR)
        os.makedirs(d)
        os.chmod(d, 0o755)
        for args in ((), ("--dry-run",)):
            self.b.calls = []
            code, out = self.b.main(*args)
            self.assertEqual(code, 1, args)
            self.assertIn("書庫の場所", out)
            self.assertFalse(any(c[0] == "git" for c in self.b.calls), args)
        self.assertEqual(self.b.remote_files(), ["README.md"])

    def test_archive_failure_after_push_is_reported_as_partial(self):
        from unittest import mock
        with mock.patch.object(PV, "archive", side_effect=OSError("disk full")):
            code, out = self.b.main()
        self.assertEqual(code, 1)
        self.assertIn("PRESERVE PARTIAL：置き先には写した（snapshots/20261206T090000Z", out)
        self.assertNotIn("何も写していない", out)
        self.assertIn("snapshots/20261206T090000Z/MANIFEST.json", self.b.remote_files())

    def test_extra_credential_name_stops(self):
        from unittest import mock
        Box.w(os.path.join(self.b.work, "sx", "app.env"), "MODE=dev\n")                # 中身は形に当たらない
        self.b.calls = []
        with mock.patch.object(PV, "EXTRA", ("sx",)):
            code, out = self.b.main()
        self.assertEqual(code, 1)
        self.assertIn("extra/sx/app.env：名が認証の置き場の形", out)
        self.assertFalse(any(c[0] == "git" for c in self.b.calls))

    def test_extra_list_is_pinned_to_the_declarations(self):
        """#1 の各役割の申告（A 7454847301・B 7454536104/7454844491・C 7454840250・E 7454840648）。変えるのは申告と確かめの後。"""
        self.assertEqual(PV.EXTRA, (
            "session-a/c195", "session-a/c3ref", "session-a/ref194", "session-a/scratch162", "session-a/scratch183",
            "session-a/jobs/cc2_job", "session-a/jobs/cc2_resume", "session-a/jobs/cc2_out.json",
            "session-b/blindtest2", "session-b/usage_scan.py", "session-b/CLAUDE.md.draft",
            "session-c/tmpd/*.py", "session-c/bin", "session-e/keep",
            "ref/bas-run", "ref/*.log", "next_session_prompt.md", "pr-step4c1-gpu.md",
            "session-*/handover/now.md"))                                       # v0.5 の作業の紙（F 7489029389）
        self.assertEqual(PV.SOURCES_GIT, ("ref/TwoPhaseFlow", "ref/basilisk-C"))

    def test_archive_dir_readable_by_others_stops(self):
        d = os.path.join(self.b.home, PV.ARCHIVE_DIR)
        os.makedirs(d, mode=0o755)
        os.chmod(d, 0o755)
        with self.assertRaises(PV.Stop):
            PV.archive(self.b.root, self.b.home, "x")

    def test_total_size_limit(self):
        from unittest import mock
        with mock.patch.object(PV, "MAX_TOTAL", 10):
            code, out = self.b.main()
        self.assertEqual(code, 1)
        self.assertIn("合計が", out)
        self.assertEqual(self.b.remote_files(), ["README.md"])

    def test_dest_is_not_a_public_repository(self):
        self.assertNotIn(PV.DEST, PV.PUBLIC)
        self.assertIn("t0m0h1r0/ccd-two-phase", PV.PUBLIC)                       # その 131 の段 0：新しい名も公開の側
        self.assertEqual(PV.DEST, "t0m0h1r0/ai-research-preserve")


if __name__ == "__main__":
    unittest.main()


class PreserveGapsTests(unittest.TestCase):
    """#1 B 7527953548 の R4：(b) list_triggers の結果をそのまま渡せる（識別を捨てる）・(c) push していない変更を知らせる。"""
    def setUp(self):
        self.b = Box()
        self.addCleanup(self.b.close)

    def test_list_triggers_output_is_trimmed_to_names_times_and_prompts(self):
        raw = {"triggers": [{"id": "trig_" + "x" * 10, "name": "F の巡回", "cron_expression": "17 */2 * * *",
                             "enabled": True, "persistent_session_id": "s" * 12, "prompt": "キューを読む",
                             "last_run": {"status": "SUCCEEDED", "session_id": "s" * 12}, "next_run_at": "2026-12-09T00:17:00Z"}],
               "next_cursor": None}
        got = json.loads(PV.normalize_triggers(json.dumps(raw).encode()))
        self.assertEqual(got["triggers"], [{"name": "F の巡回", "cron_expression": "17 */2 * * *", "enabled": True,
                                            "prompt": "キューを読む"}])
        self.assertNotIn("trig_", json.dumps(got))
        self.assertNotIn("s" * 12, json.dumps(got))
        old = json.dumps({"note": "前からの形", "triggers": [{"name": "F", "cron_utc": "17 */2 * * *"}]}).encode()
        self.assertEqual(PV.normalize_triggers(old), old)                     # 前からの形はそのまま
        self.assertEqual(PV.normalize_triggers(b"{broken"), b"{broken")       # 読めない物は、そのまま門へ
        tf = os.path.join(self.b.root, "triggers.json")
        Box.w(tf, json.dumps(raw))
        code, out = self.b.main("--triggers", tf)
        self.assertEqual(code, 0, out)
        p = subprocess.run(["git", "--git-dir", self.b.bare, "show", "main:snapshots/20261206T090000Z/triggers.json"],
                           capture_output=True, text=True, env=GIT_ENV, check=True)
        self.assertNotIn("trig_", p.stdout)                                    # 置き先にも識別は入らない

    def test_unpushed_changes_are_reported_not_copied(self):
        repo = os.path.join(self.b.work, "session-c", "basilisk-cupy")
        origin = os.path.join(self.b.root, "origin.git")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", origin], check=True, env=GIT_ENV)
        subprocess.run(["git", "clone", "-q", origin, repo], check=True, env=GIT_ENV, capture_output=True)
        g = ["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t-at-example", "-c", "commit.gpgsign=false"]
        Box.w(os.path.join(repo, "a.txt"), "a\n")
        subprocess.run(g + ["add", "-A"], check=True, env=GIT_ENV)
        subprocess.run(g + ["commit", "-qm", "a"], check=True, env=GIT_ENV)
        subprocess.run(["git", "-C", repo, "push", "-q", "origin", "main"], check=True, env=GIT_ENV)
        for n in ("b", "c"):                                                    # push していないコミット 2 つ
            Box.w(os.path.join(repo, n + ".txt"), n + "\n")
            subprocess.run(g + ["add", "-A"], check=True, env=GIT_ENV)
            subprocess.run(g + ["commit", "-qm", n], check=True, env=GIT_ENV)
        Box.w(os.path.join(repo, "d.txt"), "作業の木の変更\n")
        clean = os.path.join(self.b.work, "session-g", "ai-research-harness")
        subprocess.run(["git", "clone", "-q", origin, clean], check=True, env=GIT_ENV, capture_output=True)
        dirty = os.path.join(self.b.work, "session-e", "basilisk-cupy")              # 作業の木の変更だけ（コミットは push 済み）
        subprocess.run(["git", "clone", "-q", origin, dirty], check=True, env=GIT_ENV, capture_output=True)
        Box.w(os.path.join(dirty, "e.txt"), "e\n")
        code, out = self.b.main()
        self.assertEqual(code, 0, out)
        self.assertIn("== push していない変更（写さない。この環境を失うと失う分）：クローン 3 のうち 2", out)
        self.assertIn("session-e/basilisk-cupy：コミット 0・作業の木の変更 1", out)
        self.assertIn("session-c/basilisk-cupy：コミット 2・作業の木の変更 1", out)
        self.assertNotIn("session-g/ai-research-harness：", out)
        self.assertNotIn(self.b.work, out.split("== push していない変更")[1].split("\n== ")[0])   # 絶対パスを出さない

    def test_reading_clones_never_writes_their_index(self):
        """#240 E 7528447165 の Major：ほかの役割のクローンの .git/index を書き換えない（--no-optional-locks）。"""
        repo = os.path.join(self.b.work, "session-c", "basilisk-cupy")
        origin = os.path.join(self.b.root, "origin.git")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", origin], check=True, env=GIT_ENV)
        subprocess.run(["git", "clone", "-q", origin, repo], check=True, env=GIT_ENV, capture_output=True)
        g = ["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t-at-example", "-c", "commit.gpgsign=false"]
        Box.w(os.path.join(repo, "a.txt"), "a\n")
        subprocess.run(g + ["add", "-A"], check=True, env=GIT_ENV)
        subprocess.run(g + ["commit", "-qm", "a"], check=True, env=GIT_ENV)
        f = os.path.join(repo, "a.txt")
        os.utime(f, (os.stat(f).st_atime, os.stat(f).st_mtime + 100))          # 中身は同じで時刻だけ替える：index の更新が要る形
        idx = os.path.join(repo, ".git", "index")
        before = (os.stat(idx).st_mtime_ns, open(idx, "rb").read())
        code, out = self.b.main()
        self.assertEqual(code, 0, out)
        self.assertEqual((os.stat(idx).st_mtime_ns, open(idx, "rb").read()), before)
        self.assertFalse(os.path.exists(idx + ".lock"))
        calls = [c for c in self.b.calls if repo in c]
        self.assertTrue(calls and all("--no-optional-locks" in c for c in calls), calls)

    def test_detached_head_commits_and_unreadable_clones(self):
        repo = os.path.join(self.b.work, "session-d", "basilisk-cupy")
        origin = os.path.join(self.b.root, "origin.git")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", origin], check=True, env=GIT_ENV)
        subprocess.run(["git", "clone", "-q", origin, repo], check=True, env=GIT_ENV, capture_output=True)
        g = ["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t-at-example", "-c", "commit.gpgsign=false"]
        Box.w(os.path.join(repo, "a.txt"), "a\n")
        subprocess.run(g + ["add", "-A"], check=True, env=GIT_ENV)
        subprocess.run(g + ["commit", "-qm", "a"], check=True, env=GIT_ENV)
        subprocess.run(["git", "-C", repo, "push", "-q", "origin", "main"], check=True, env=GIT_ENV)
        subprocess.run(["git", "-C", repo, "checkout", "-q", "--detach"], check=True, env=GIT_ENV)
        subprocess.run(g + ["commit", "-q", "--allow-empty", "-m", "切り離した HEAD の上"], check=True, env=GIT_ENV)
        broken = os.path.join(self.b.work, "session-f", "repo")                  # .git は在るが git が読めない
        os.makedirs(os.path.join(broken, ".git"))
        code, out = self.b.main()
        self.assertEqual(code, 0, out)
        self.assertIn("session-d/basilisk-cupy：コミット 1・作業の木の変更 0", out)   # #240 C 7528443029 の 1
        self.assertIn("session-f/repo：コミット 読めない・作業の木の変更 読めない", out)  # 0 で埋めない（E の Minor 1）
