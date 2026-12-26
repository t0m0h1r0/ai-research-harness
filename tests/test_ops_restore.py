"""tools/ops/restore.py（v0.1 の復元）の試験。git・gh は偽（本物の GitHub に触れない）。書庫のファイルは試験の中で作る。"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import old_team  # noqa: E402,F401  前の役の文字の試験
import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools", "ops"))
spec = importlib.util.spec_from_file_location("restore", os.path.join(HERE, "..", "tools", "ops", "restore.py"))
RS = importlib.util.module_from_spec(spec)
spec.loader.exec_module(RS)
STAMP = "20261206T090000Z"
GATE = os.path.join(HERE, "..", "arh", "hooks", "pre-push")         # push の前の門のひな形（本物）


class World:
    def __init__(self):
        self.root = tempfile.mkdtemp(prefix="arh-rs-test-")
        self.work, self.home, self.opt = (os.path.join(self.root, x) for x in ("work", "home", "opt"))
        self.snap = os.path.join(self.root, "src", STAMP)
        self.files = {"CLAUDE.md": b"# common\n", "claude/settings.json": b"{}\n", "memory/MEMORY.md": b"- x\n",
                      "memory/a.md": b"a\n", "extra/session-e/keep/r.py": b"print(1)\n", "triggers.json": b"[]\n"}
        self.calls = []
        self.tool_head = "ab" * 20
        self.tool_rev = "ab" * 20                                          # 承認済みの版（--tool-rev）
        self.checkout_lands = None                                         # checkout の後の HEAD（None なら渡した版）
        self.hooks_path = {}
        self.template = {}
        self.write_snap()

    def write_snap(self, man_override=None):
        shutil.rmtree(self.snap, ignore_errors=True)
        for n, b in self.files.items():
            p = os.path.join(self.snap, n)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.write(b)
        man = {"files": [{"name": n, "sha256": hashlib.sha256(b).hexdigest(), "bytes": len(b)} for n, b in self.files.items()]}
        if man_override:
            man_override(man)
        with open(os.path.join(self.snap, "MANIFEST.json"), "w", encoding="utf-8") as f:
            json.dump(man, f)

    def archive(self, extra_member=None):
        p = os.path.join(self.root, "a.tar.gz")
        if os.path.exists(p):
            os.unlink(p)
        with tarfile.open(p, "w:gz") as tar:
            tar.add(self.snap, arcname=STAMP)
            if extra_member:
                extra_member(tar)
        return p

    def run(self, argv, **kw):
        self.calls.append(list(argv))
        if argv[0] == "gh":
            return subprocess.CompletedProcess(argv, 0, json.dumps({"private": True, "visibility": "private"}), "")
        if argv[:3] == ["git", "config", "--file"]:                                # init.templateDir（認証なし）
            if argv[4] == "--get":
                v = self.template.get(argv[3], "")
                return subprocess.CompletedProcess(argv, 0 if v else 1, v + ("\n" if v else ""), "")
            self.template[argv[3]] = argv[5]
            return subprocess.CompletedProcess(argv, 0, "", "")
        if argv[0] == "git" and argv[1] == "-C" and argv[3:5] == ["config", "--get"]:   # 門の確かめ（認証なし）
            hp = self.hooks_path.get(argv[2], "")
            return subprocess.CompletedProcess(argv, 0 if hp else 1, hp + ("\n" if hp else ""), "")
        if argv[0] == "git":
            assert argv[1:5] == RS._pv.GIT_AUTH and kw.get("env", {}).get("GIT_TERMINAL_PROMPT") == "0"
            args = argv[5:]
            if args[0] == "-C" and args[2:] == ["rev-parse", "HEAD"]:
                return subprocess.CompletedProcess(argv, 0, self.tool_head + "\n", "")
            if args[0] == "-C" and args[2:5] == ["checkout", "-q", "--detach"]:      # 道具を承認の版に
                self.tool_head = self.checkout_lands or args[5]
                return subprocess.CompletedProcess(argv, 0, "", "")
            if args[0] == "clone":
                dst = args[-1]
                os.makedirs(dst)
                if args[-2].endswith(RS._pv.DEST + ".git"):                      # 置き先：写しを 2 つ（後の写しが在れば足す）
                    for n in os.listdir(os.path.dirname(self.snap)):
                        shutil.copytree(os.path.join(os.path.dirname(self.snap), n), os.path.join(dst, "snapshots", n),
                                        symlinks=True)                         # git はリンクをリンクのまま
                    os.makedirs(os.path.join(dst, "snapshots", "20261205T000000Z"))
                if args[-2] in (RS.HARNESS, RS.RESEARCH):
                    os.makedirs(os.path.join(dst, ".git", "hooks"))
                if args[-2] == RS.HARNESS and "arh-tool" in dst:              # 道具の写し：門のひな形は本物を写す
                    g = os.path.join(dst, "arh", "hooks", "pre-push")
                    os.makedirs(os.path.dirname(g))
                    shutil.copyfile(GATE, g)
                if args[-2] == RS.HARNESS:
                    for h in RS.HOOKS:
                        p = os.path.join(dst, "tools", "ops", "hooks", h)
                        os.makedirs(os.path.dirname(p), exist_ok=True)
                        with open(p, "w") as f:
                            f.write(f"# {h}\n")
                return subprocess.CompletedProcess(argv, 0, "", "")
        return subprocess.CompletedProcess(argv, 0, "", "")                    # venv・pip

    def main(self, *args, rev=True):
        out = io.StringIO()
        extra = ["--tool-rev", self.tool_rev] if rev and "--check-gates" not in args and "--update" not in args else []
        code = RS.main(["--work", self.work, "--home", self.home, "--opt", self.opt, *extra, *args], run=self.run, out=out)
        return code, out.getvalue()

    def close(self):
        shutil.rmtree(self.root, ignore_errors=True)


class RestoreTests(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.addCleanup(self.w.close)

    def mem(self, n):
        return os.path.join(self.w.home, ".claude", "projects", RS._pv.slug(self.w.work), "memory", n)

    def test_restore_from_archive_places_everything(self):
        code, out = self.w.main("--from-archive", self.w.archive(), "--roles", "eg", "--no-venv")
        self.assertEqual(code, 0, out)
        with open(os.path.join(self.w.work, "CLAUDE.md"), "rb") as f:
            self.assertEqual(f.read(), b"# common\n")
        self.assertTrue(os.path.isfile(os.path.join(self.w.home, ".claude", "settings.json")))
        self.assertTrue(os.path.isfile(self.mem("a.md")))
        self.assertTrue(os.path.isfile(os.path.join(self.w.work, "session-e", "keep", "r.py")))
        self.assertTrue(os.path.isfile(os.path.join(self.w.work, "restore", "triggers.json")))
        import tomllib
        with open(os.path.join(self.w.opt, "arh-tool-local", "leak-local.toml"), "rb") as f:
            vals = tomllib.load(f)["forbidden"]                                       # C 7456314884 の重要 1：空にしない
        self.assertEqual(vals, [os.path.abspath(self.w.work), os.path.join(os.path.abspath(self.w.opt), "arh-tool"),
                                os.path.join(os.path.abspath(self.w.home), ".claude")])
        for h in RS.HOOKS:
            self.assertTrue(os.path.isfile(os.path.join(self.w.opt, "arh-hooks", h)))
        clones = [c[-1] for c in self.w.calls if c[0] == "git" and "clone" in c]
        self.assertEqual(sorted(os.path.relpath(c, self.w.root) for c in clones), sorted([
            "opt/arh-tool", "work/basilisk-cupy", "work/session-e/basilisk-cupy", "work/session-e/ai-research-harness",
            "work/session-g/basilisk-cupy", "work/session-g/ai-research-harness"]))
        self.assertFalse(any(c[0] == "gh" for c in self.w.calls))                  # 書庫からは置き先を読まない
        self.assertFalse([n for n in os.listdir(tempfile.gettempdir()) if n.startswith("arh-restore-") and
                          os.path.getmtime(os.path.join(tempfile.gettempdir(), n)) > os.path.getmtime(self.w.root)])

    def test_pin_and_gates_are_placed(self):
        """#1 G 7523594078：pin（置いた道具の版）と、全てのクローンの push の前の門を置く。"""
        code, out = self.w.main("--from-archive", self.w.archive(), "--roles", "eg", "--no-venv")
        self.assertEqual(code, 0, out)
        pin = os.path.join(self.w.opt, "arh-tool-local", "pin")
        with open(pin) as f:
            self.assertEqual(f.read(), self.w.tool_head + "\n")
        self.assertEqual(os.stat(pin).st_mode & 0o777, 0o644)
        with open(GATE, encoding="utf-8") as f:
            tmpl = f.read()
        want = tmpl.replace("/opt/arh-tool}", os.path.abspath(self.w.opt) + "/arh-tool}").replace(
            "/opt/arh-tool-local}", os.path.abspath(self.w.opt) + "/arh-tool-local}")
        clones = ["work/basilisk-cupy", "work/session-e/basilisk-cupy", "work/session-e/ai-research-harness",
                  "work/session-g/basilisk-cupy", "work/session-g/ai-research-harness"]
        for c in clones:
            h = os.path.join(self.w.root, c, ".git", "hooks", "pre-push")
            with open(h, encoding="utf-8") as f:
                self.assertEqual(f.read(), want, c)
            self.assertEqual(os.stat(h).st_mode & 0o777, 0o755)
        self.assertIn(f"pin（{self.w.tool_head[:7]}）", out)
        self.assertIn('ARH_TOOL="${ARH_TOOL:-' + os.path.abspath(self.w.opt) + '/arh-tool}"', want)   # 偽の置き場を指す
        self.assertNotIn('ARH_TOOL="${ARH_TOOL:-/opt/arh-tool}"', want)

    def test_gate_text_is_the_template_itself_under_opt(self):
        """--opt が /opt の時は、門はひな形とバイトで同じ（研究のホストの各クローンの門と同じ中身）。"""
        with open(GATE, encoding="utf-8") as f:
            self.assertEqual(RS.gate_text(GATE, "/opt"), f.read())
        bad = os.path.join(self.w.root, "bad-template")
        with open(bad, "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        with self.assertRaises(RS.Stop):
            RS.gate_text(bad, self.w.opt)

    def test_hooks_path_or_existing_gate_stops(self):
        self.w.hooks_path[os.path.join(self.w.work, "session-g", "basilisk-cupy")] = "/elsewhere"
        code, out = self.w.main("--from-archive", self.w.archive(), "--roles", "g", "--no-venv")
        self.assertEqual(code, 1)
        self.assertIn("core.hooksPath が設定されている", out)
        w2 = World()
        self.addCleanup(w2.close)
        real = w2.run

        def run(argv, **kw):
            p = real(argv, **kw)
            if argv[0] == "git" and "clone" in argv and argv[-1].endswith(os.path.join("session-g", "basilisk-cupy")):
                with open(os.path.join(argv[-1], ".git", "hooks", "pre-push"), "w") as f:
                    f.write("# 前から在る門\n")
            return p
        w2.run = run
        code, out = w2.main("--from-archive", w2.archive(), "--roles", "g", "--no-venv")
        self.assertEqual(code, 1)
        self.assertIn("門が既に在る", out)
        with open(os.path.join(w2.work, "session-g", "basilisk-cupy", ".git", "hooks", "pre-push")) as f:
            self.assertEqual(f.read(), "# 前から在る門\n")                       # 上書きしない

    def test_unreadable_tool_head_writes_no_pin(self):
        self.w.checkout_lands = "not-a-sha"
        code, out = self.w.main("--from-archive", self.w.archive(), "--roles", "g", "--no-venv")
        self.assertEqual(code, 1)
        self.assertIn("置いた道具の版が、承認の版 abababa でない", out)
        self.assertFalse(os.path.exists(os.path.join(self.w.opt, "arh-tool-local", "pin")))
        self.assertFalse(os.path.exists(os.path.join(self.w.opt, "arh-hooks")))      # hook も置かない

    # #1 B 7527953548 の R0 (a)：共有の道具を承認済みの版に固定する
    def test_tool_is_pinned_to_the_approved_rev(self):
        self.w.tool_rev = "cd" * 20
        code, out = self.w.main("--from-archive", self.w.archive(), "--roles", "g", "--no-venv")
        self.assertEqual(code, 0, out)
        tool = os.path.join(self.w.opt, "arh-tool")
        self.assertIn(["git", *RS._pv.GIT_AUTH, "-C", tool, "checkout", "-q", "--detach", "cd" * 20], self.w.calls)
        with open(os.path.join(self.w.opt, "arh-tool-local", "pin")) as f:
            self.assertEqual(f.read(), "cd" * 20 + "\n")
        self.assertIn("pin（cdcdcdc）", out)

    def test_without_an_approved_rev_nothing_is_placed(self):
        for args in ((), ("--dry-run",)):
            for bad in (None, "main", "ab" * 19, "AB" * 20):
                with self.subTest(args=args, bad=bad):
                    w = World()
                    self.addCleanup(w.close)
                    extra = () if bad is None else ("--tool-rev", bad)
                    code, out = w.main("--from-archive", w.archive(), "--roles", "g", "--no-venv", *extra, *args, rev=False)
                    self.assertEqual(code, 1, out)
                    self.assertIn("共有の道具の版（--tool-rev：承認済みのリリースの 40 桁）が要る", out)
                    self.assertFalse(os.path.exists(w.opt) and os.listdir(w.opt))
                    self.assertFalse([c for c in w.calls if "clone" in c and RS.HARNESS in c])

    def test_hooks_that_differ_from_the_tool_stop(self):
        real = shutil.copyfile

        def bad_copy(a, b, *k, **kw):
            real(a, b, *k, **kw)
            if b.endswith("no_wait.py"):
                with open(b, "a") as f:
                    f.write("# 違う版\n")
        RS.shutil.copyfile = bad_copy
        self.addCleanup(setattr, RS.shutil, "copyfile", real)
        code, out = self.w.main("--from-archive", self.w.archive(), "--roles", "g", "--no-venv")
        self.assertEqual(code, 1)
        self.assertIn("1 つの版 abababa でそろわない", out)

    def test_bootstrap_passes_its_rev_to_restore(self):
        with open(os.path.join(HERE, "..", "tools", "ops", "bootstrap.sh"), encoding="utf-8") as f:
            boot = f.read()
        calls = [l for l in boot.splitlines() if "restore.py" in l and not l.lstrip().startswith("#")]
        self.assertEqual(len(calls), 2)
        for l in calls:
            self.assertIn('--tool-rev "$REV"', l)

    def test_dry_run_lists_pin_and_gates(self):
        code, out = self.w.main("--from-archive", self.w.archive(), "--roles", "g", "--no-venv", "--dry-run")
        self.assertEqual(code, 0, out)
        self.assertIn("arh-tool-local/pin", out)
        self.assertIn("門を置く：3 のクローン", out)
        self.assertFalse(os.path.exists(os.path.join(self.w.opt, "arh-tool-local", "pin")))

    def test_check_gates_lists_clones_by_owner_and_writes_nothing(self):
        """#1 B 7523610885 の (a)：読むだけで、門の無い・使われないクローンを持ち主ごとに出す。"""
        w = self.w
        tool = os.path.join(w.opt, "arh-tool")
        os.makedirs(os.path.join(tool, "arh", "hooks"))
        shutil.copyfile(GATE, os.path.join(tool, "arh", "hooks", "pre-push"))
        os.makedirs(os.path.join(w.opt, "arh-tool-local"))
        with open(os.path.join(w.opt, "arh-tool-local", "pin"), "w") as f:
            f.write(w.tool_head + "\n")
        gate = RS.gate_text(GATE, w.opt)
        layout = {"basilisk-cupy": "same", "session-a/basilisk-cupy": "same", "session-b/ai-research-harness": "none",
                  "session-c/basilisk-cupy": "other", "session-g/basilisk-cupy": "hooks-path"}
        for rel, kind in layout.items():
            hd = os.path.join(w.work, rel, ".git", "hooks")
            os.makedirs(hd)
            if kind in ("same", "hooks-path"):
                with open(os.path.join(hd, "pre-push"), "w") as f:
                    f.write(gate)
            if kind == "other":
                with open(os.path.join(hd, "pre-push"), "w") as f:
                    f.write("#!/bin/sh\n# 役割の門\n")
            if kind == "hooks-path":
                w.hooks_path[os.path.join(w.work, rel)] = "/elsewhere"
        os.makedirs(os.path.join(w.work, "session-a", "notes"))                   # git でない場所は数えない
        before = {p: os.stat(os.path.join(dp, p)).st_mtime for dp, _, fs in os.walk(w.root) for p in fs}

        def run(argv, **kw):
            if argv[:2] == ["git", "-C"] and argv[3:] == ["rev-parse", "HEAD"]:
                return subprocess.CompletedProcess(argv, 0, w.tool_head + "\n", "")
            return w.run(argv, **kw)
        out = io.StringIO()
        code = RS.main(["--work", w.work, "--opt", w.opt, "--check-gates"], run=run, out=out)
        o = out.getvalue()
        self.assertEqual(code, 1, o)
        self.assertIn("| 共通 | basilisk-cupy | ひな形と同じ |", o)
        self.assertIn("| A | session-a/basilisk-cupy | ひな形と同じ |", o)
        self.assertIn("| B | session-b/ai-research-harness | 無い |", o)
        self.assertIn("| C | session-c/basilisk-cupy | 中身が違う（読む人が確かめる） |", o)
        self.assertIn("| G | session-g/basilisk-cupy | core.hooksPath で使われない |", o)
        self.assertNotIn("notes", o)
        self.assertIn("== pin と道具の版：一致", o)
        self.assertIn("== 門の無い・使われないクローン：2", o)
        after = {p: os.stat(os.path.join(dp, p)).st_mtime for dp, _, fs in os.walk(w.root) for p in fs}
        self.assertEqual(before, after)                                           # 何も書かない
        w.tool_head = "cd" * 20                                                   # pin と版が違えば 1
        out = io.StringIO()
        self.assertEqual(RS.main(["--work", w.work, "--opt", w.opt, "--check-gates"], run=run, out=out), 1)
        self.assertIn("一致しない・読めない", out.getvalue())

    def test_check_gates_pin_mismatch_alone_is_reported(self):
        """門が全てそろっていても、pin と道具の版が違えば 1（v9 の変異の穴）。そろえば 0。"""
        w = self.w
        tool = os.path.join(w.opt, "arh-tool")
        os.makedirs(os.path.join(tool, "arh", "hooks"))
        shutil.copyfile(GATE, os.path.join(tool, "arh", "hooks", "pre-push"))
        os.makedirs(os.path.join(w.opt, "arh-tool-local"))
        with open(os.path.join(w.opt, "arh-tool-local", "pin"), "w") as f:
            f.write(w.tool_head + "\n")
        hd = os.path.join(w.work, "session-g", "basilisk-cupy", ".git", "hooks")
        os.makedirs(hd)
        with open(os.path.join(hd, "pre-push"), "w") as f:
            f.write(RS.gate_text(GATE, w.opt))
        head = {"v": w.tool_head}

        def run(argv, **kw):
            if argv[:2] == ["git", "-C"] and argv[3:] == ["rev-parse", "HEAD"]:
                return subprocess.CompletedProcess(argv, 0, head["v"] + "\n", "")
            return w.run(argv, **kw)
        out = io.StringIO()
        self.assertEqual(RS.main(["--work", w.work, "--opt", w.opt, "--check-gates"], run=run, out=out), 0, out.getvalue())
        head["v"] = "cd" * 20
        out = io.StringIO()
        self.assertEqual(RS.main(["--work", w.work, "--opt", w.opt, "--check-gates"], run=run, out=out), 1)
        self.assertIn("一致しない・読めない", out.getvalue())

    def test_existing_pin_alone_stops(self):
        """pin だけが既に在っても、上書きせずに止まる（v10 の変異の穴）。"""
        os.makedirs(os.path.join(self.w.opt, "arh-tool-local"))
        with open(os.path.join(self.w.opt, "arh-tool-local", "pin"), "w") as f:
            f.write("前から在る\n")
        code, out = self.w.main("--from-archive", self.w.archive(), "--roles", "g", "--no-venv")
        self.assertEqual(code, 1)
        self.assertIn("道具の置き場が既に在る", out)
        with open(os.path.join(self.w.opt, "arh-tool-local", "pin")) as f:
            self.assertEqual(f.read(), "前から在る\n")

    def test_template_dir_puts_the_gate_into_later_clones(self):
        """#1 B 7523989988：後から作るクローンにも門が入るように、git のひな形の場所と init.templateDir を置く。"""
        code, out = self.w.main("--from-archive", self.w.archive(), "--roles", "g", "--no-venv")
        self.assertEqual(code, 0, out)
        tdir = os.path.join(self.w.opt, "arh-tool-local", "git-template")
        self.assertEqual(self.w.template, {os.path.join(self.w.home, ".gitconfig"): tdir})
        g = os.path.join(tdir, "hooks", "pre-push")
        with open(g, encoding="utf-8") as f:
            self.assertEqual(f.read(), RS.gate_text(GATE, self.w.opt))
        self.assertEqual(os.stat(g).st_mode & 0o777, 0o755)

    def test_existing_template_dir_stops(self):
        self.w.template[os.path.join(self.w.home, ".gitconfig")] = "/elsewhere"
        code, out = self.w.main("--from-archive", self.w.archive(), "--roles", "g", "--no-venv")
        self.assertEqual(code, 1)
        self.assertIn("init.templateDir が既に在る", out)
        self.assertEqual(self.w.template, {os.path.join(self.w.home, ".gitconfig"): "/elsewhere"})
        w2 = World()                                                              # dry-run だけ（道具の置き場がまだ無い所で）
        self.addCleanup(w2.close)
        w2.template[os.path.join(w2.home, ".gitconfig")] = "/elsewhere"
        code, out = w2.main("--from-archive", w2.archive(), "--roles", "g", "--no-venv", "--dry-run")
        self.assertEqual(code, 1)
        self.assertIn("init.templateDir が既に在る", out)                          # E 7524241143 の Minor：止まる段を見る
        self.assertFalse(os.path.exists(os.path.join(w2.opt, "arh-tool")))

    def test_an_existing_template_place_stops_before_anything(self):
        """ひな形の場所が既に在れば、道具を取る前に Stop で止まる（E 7524241143 の Minor：FileExistsError でなく）。"""
        tdir = os.path.join(self.w.opt, "arh-tool-local", "git-template")
        os.makedirs(tdir)
        for dry in (True, False):
            with self.assertRaises(RS.Stop) as e:
                RS.tools(self.w.run, self.w.opt, dry, self.w.work, self.w.home, self.w.tool_rev)
            self.assertIn("git-template", str(e.exception))
        self.assertFalse(os.path.exists(os.path.join(self.w.opt, "arh-tool")))
        self.assertEqual(os.listdir(tdir), [])

    def test_a_different_non_executable_or_linked_gate_stops(self):
        """既に在る門は「ひな形と同じ中身・実行できる・リンクでない」時だけ受ける。条件を 1 つずつ外した門で止まり、
        上書きしない（E 7524241143 の Major・C 7524217533 の軽微：各条件を単独で押さえる）。"""
        cases = {"中身が違う（実行できる）": (False, 0o755, False),
                 "実行できない（中身は同じ）": (True, 0o644, False),
                 "リンク（中身は同じ・実行できる）": (True, 0o755, True)}
        for name, (is_same, mode, link) in cases.items():
            with self.subTest(name):
                w = World()
                self.addCleanup(w.close)
                text = RS.gate_text(GATE, w.opt) if is_same else "# 前から在る門\n"   # ひな形の中身は、その World の opt で
                real = w.run

                def run(argv, _real=real, _body=text, _mode=mode, _link=link, _w=w, **kw):
                    p = _real(argv, **kw)
                    if argv[0] == "git" and "clone" in argv and argv[-1].endswith(os.path.join("session-g", "basilisk-cupy")):
                        h = os.path.join(argv[-1], ".git", "hooks", "pre-push")
                        target = os.path.join(_w.root, "linked-gate") if _link else h
                        with open(target, "w", encoding="utf-8") as f:
                            f.write(_body)
                        os.chmod(target, _mode)
                        if _link:
                            os.symlink(target, h)
                    return p
                w.run = run
                code, out = w.main("--from-archive", w.archive(), "--roles", "g", "--no-venv")
                self.assertEqual(code, 1, out)
                self.assertIn("中身の違う門が既に在る", out)
                h = os.path.join(w.work, "session-g", "basilisk-cupy", ".git", "hooks", "pre-push")
                self.assertEqual(os.path.islink(h), link)
                with open(h, encoding="utf-8") as f:
                    self.assertEqual(f.read(), text)                                 # 上書きしない
                self.assertEqual(os.stat(h).st_mode & 0o777, mode)

    def test_tools_refuses_an_existing_template_dir_when_writing(self):
        """書く段も、別の init.templateDir が在れば止まる（dry-run の確かめと別に。変異 w2 の穴）。"""
        gc = os.path.join(self.w.home, ".gitconfig")
        self.w.template[gc] = "/elsewhere"
        with self.assertRaises(RS.Stop):
            RS.tools(self.w.run, self.w.opt, False, self.w.work, self.w.home, self.w.tool_rev)
        self.assertEqual(self.w.template, {gc: "/elsewhere"})
        self.assertFalse(os.path.exists(os.path.join(self.w.opt, "arh-tool-local", "git-template")))

    def test_identical_gate_from_the_template_is_kept(self):
        """init.templateDir で、クローンの時に既に同じ門が入っていれば、そのまま受ける（違う中身なら止まる）。"""
        real = self.w.run

        def run(argv, **kw):
            p = real(argv, **kw)
            if argv[0] == "git" and "clone" in argv and "session-g" in argv[-1]:
                h = os.path.join(argv[-1], ".git", "hooks", "pre-push")
                with open(h, "w", encoding="utf-8") as f:
                    f.write(RS.gate_text(GATE, self.w.opt))
                os.chmod(h, 0o755)
            return p
        self.w.run = run
        code, out = self.w.main("--from-archive", self.w.archive(), "--roles", "g", "--no-venv")
        self.assertEqual(code, 0, out)
        self.assertIn("門は既に在る（ひな形と同じ。init.templateDir から）", out)

    def test_restore_from_repo_takes_the_latest_snapshot(self):
        code, out = self.w.main("--roles", "a", "--no-venv")
        self.assertEqual(code, 0, out)
        self.assertIn(f"写し：{STAMP}", out)
        self.assertTrue(any(c[0] == "gh" for c in self.w.calls))

    def test_dry_run_places_nothing(self):
        code, out = self.w.main("--from-archive", self.w.archive(), "--dry-run")
        self.assertEqual(code, 0, out)
        self.assertIn("DRY-RUN", out)
        self.assertFalse(os.path.exists(self.w.work) or os.path.exists(self.w.opt))
        self.assertFalse([c for c in self.w.calls if c[0] == "git" and c[4:6] != ["--get", "init.templateDir"]])  # 読むだけ
        self.assertEqual(self.w.template, {})

    def test_manifest_mismatch_stops_before_placing(self):
        self.w.write_snap(lambda m: m["files"][0].update(sha256="0" * 64))
        code, out = self.w.main("--from-archive", self.w.archive())
        self.assertEqual(code, 1)
        self.assertIn("MANIFEST と合わない", out)
        self.assertFalse(os.path.exists(self.w.work))

    def test_unknown_name_and_traversal_in_manifest_stop(self):
        self.w.files["other/x"] = b"x"
        self.w.write_snap()
        code, out = self.w.main("--from-archive", self.w.archive())
        self.assertEqual((code, "戻し先の決まっていない物" in out), (1, True))
        del self.w.files["other/x"]
        self.w.write_snap(lambda m: m["files"].append({"name": "extra/../../x", "sha256": "0" * 64}))
        code, out = self.w.main("--from-archive", self.w.archive())
        self.assertEqual((code, "許さない名" in out), (1, True))

    def test_archive_with_link_or_traversal_or_two_tops_stops(self):
        def link(tar):
            ti = tarfile.TarInfo(f"{STAMP}/ln")
            ti.type, ti.linkname = tarfile.SYMTYPE, "/etc/passwd"
            tar.addfile(ti)

        def up(tar):
            ti = tarfile.TarInfo("../evil")
            ti.size = 1
            tar.addfile(ti, io.BytesIO(b"x"))

        def two(tar):
            ti = tarfile.TarInfo("other/x")
            ti.size = 1
            tar.addfile(ti, io.BytesIO(b"x"))
        for fn, why in ((link, "許さない物"), (up, "許さない物"), (two, "最上位が 1 つでない")):
            code, out = self.w.main("--from-archive", self.w.archive(fn))
            self.assertEqual((code, why in out), (1, True), why)
            self.assertFalse(os.path.exists(self.w.work))

    def test_existing_targets_are_not_overwritten(self):
        os.makedirs(self.w.work)
        with open(os.path.join(self.w.work, "CLAUDE.md"), "w") as f:
            f.write("old\n")
        code, out = self.w.main("--from-archive", self.w.archive())
        self.assertEqual(code, 1)
        self.assertIn("上書きしない", out)
        with open(os.path.join(self.w.work, "CLAUDE.md")) as f:
            self.assertEqual(f.read(), "old\n")
        self.assertFalse(os.path.exists(self.mem("a.md")))                        # 1 つでも在れば何も置かない

    def test_place_refuses_existing_and_dry_run_sees_it(self):
        os.makedirs(self.w.root + "/x")
        dst = os.path.join(self.w.root, "x", "d")
        with open(dst, "w") as f:
            f.write("old")
        with self.assertRaises(RS.Stop):
            RS.place([(os.path.join(self.w.snap, "CLAUDE.md"), dst)])
        with open(dst) as f:
            self.assertEqual(f.read(), "old")
        os.makedirs(self.w.work)
        with open(os.path.join(self.w.work, "CLAUDE.md"), "w") as f:
            f.write("old\n")
        code, out = self.w.main("--from-archive", self.w.archive(), "--dry-run")
        self.assertEqual((code, "上書きしない" in out), (1, True))

    def test_existing_tools_or_clones_stop(self):
        os.makedirs(os.path.join(self.w.opt, "arh-tool"))
        code, out = self.w.main("--from-archive", self.w.archive())
        self.assertEqual((code, "道具の置き場が既に在る" in out), (1, True))
        shutil.rmtree(self.w.opt)
        os.makedirs(os.path.join(self.w.work, "session-a", "basilisk-cupy"))
        code, out = self.w.main("--from-archive", self.w.archive(), "--roles", "a")
        self.assertEqual((code, "クローンが既に在る" in out), (1, True))

    def test_venv_is_built_from_the_cpu_lock(self):
        code, out = self.w.main("--from-archive", self.w.archive(), "--roles", "a")
        self.assertEqual(code, 0, out)
        clones = [os.path.relpath(c[-1], self.w.root) for c in self.w.calls if c[0] == "git" and "clone" in c]
        self.assertNotIn("work/session-a/ai-research-harness", clones)                 # a は研究のリポジトリだけ
        pip = [c for c in self.w.calls if "pip" in c]
        self.assertEqual(len(pip), 1)
        self.assertTrue(pip[0][-1].endswith(os.path.join("basilisk-cupy", "requirements", "cpu.lock")))

    def test_bad_roles_and_private_check(self):
        code, out = self.w.main("--roles", "xyz")
        self.assertEqual(code, 1)
        real = self.w.run

        def run(argv, **kw):
            if argv[0] == "gh":
                return subprocess.CompletedProcess(argv, 0, json.dumps({"private": False, "visibility": "public"}), "")
            return real(argv, **kw)
        self.w.run = run
        code, out = self.w.main()
        self.assertEqual((code, "非公開でない" in out), (1, True))


class RestoreLightTests(unittest.TestCase):
    """E 7456326040 の軽微：権限・写しの中のリンク・途中で止まった時の手引き・hook の名・一時の場所。"""

    def setUp(self):
        self.w = World()
        self.addCleanup(self.w.close)

    def test_permissions_under_dot_claude(self):
        code, out = self.w.main("--from-archive", self.w.archive(), "--roles", "a", "--no-venv")
        self.assertEqual(code, 0, out)
        c = os.path.join(self.w.home, ".claude")
        self.assertEqual(os.stat(c).st_mode & 0o777, 0o700)
        self.assertEqual(os.stat(os.path.join(c, "settings.json")).st_mode & 0o777, 0o600)
        mem = os.path.join(c, "projects", RS._pv.slug(self.w.work), "memory")
        self.assertEqual((os.stat(mem).st_mode & 0o777, os.stat(os.path.join(mem, "a.md")).st_mode & 0o777), (0o700, 0o600))

    def test_link_in_repo_snapshot_stops(self):
        os.unlink(os.path.join(self.w.snap, "CLAUDE.md"))
        other = os.path.join(self.w.root, "other.md")
        with open(other, "wb") as f:
            f.write(b"# common\n")                                                  # SHA は合う
        os.symlink(other, os.path.join(self.w.snap, "CLAUDE.md"))
        code, out = self.w.main("--roles", "a", "--no-venv")                        # 置き先から取る経路
        self.assertEqual((code, "リンクがある" in out), (1, True))
        self.assertFalse(os.path.exists(os.path.join(self.w.work, "CLAUDE.md")))

    def test_failure_after_placing_prints_cleanup_guide(self):
        real = self.w.run

        def run(argv, **kw):
            if argv[0] == "git" and "clone" in argv and argv[-2] == RS.RESEARCH:
                return subprocess.CompletedProcess(argv, 128, "", "network")
            return real(argv, **kw)
        self.w.run = run
        code, out = self.w.main("--from-archive", self.w.archive(), "--roles", "a", "--no-venv")
        self.assertEqual(code, 1)
        self.assertIn("写しは置いた後に止まった", out)
        self.assertTrue(os.path.isfile(os.path.join(self.w.work, "CLAUDE.md")))

    def test_hook_names_are_pinned(self):
        self.assertEqual(RS.HOOKS, ("session_start.py", "no_wait.py"))

    def test_temp_dir_is_removed(self):
        from unittest import mock
        made = []
        real = tempfile.mkdtemp

        def mk(*a, **k):
            k["dir"] = self.w.root
            d = real(*a, **k)
            made.append(d)
            return d
        with mock.patch.object(RS.tempfile, "mkdtemp", mk):
            code, out = self.w.main("--from-archive", self.w.archive(), "--roles", "a", "--no-venv")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(made), 1)
        self.assertFalse(os.path.exists(made[0]))


class BootstrapTests(unittest.TestCase):
    def test_bootstrap_parses_and_guards(self):
        p = os.path.join(HERE, "..", "tools", "ops", "bootstrap.sh")
        self.assertEqual(subprocess.run(["bash", "-n", p]).returncode, 0)
        with open(p, encoding="utf-8") as f:
            src = f.read()
        self.assertIn("人の操作は 2 回", src)
        self.assertIn('CLAUDE_VERSION=2.1.332', src)
        for guard in ("/opt/arh-tool-local", "/etc/arh-test-host", "$WORK/CLAUDE.md"):
            self.assertIn(guard, src)
        self.assertLess(src.index('rm -rf "$T"'), src.index("exec claude"))         # exec の前に一時の場所を消す
        self.assertIn('[ "${ARH_TRIAL:-1}" = 1 ]', src)                               # 確かめの会話は既定で読むだけ
        self.assertIn("GitHub に書かないでください", src)
        self.assertIn("$NOTE\"", src)
        # #1 B 7457179783：台本の外の端末でも claude が見つかる（1 回だけ足す）。B 7457119384：信頼の問いの説明
        self.assertIn('grep -qsF "# arh-bootstrap: claude" "$HOME/.bashrc"', src)
        self.assertIn('export PATH="$HOME/.local/bin:$PATH"\\n\' >> "$HOME/.bashrc"', src)
        self.assertIn("Yes, I trust this folder", src)
        self.assertLess(src.index("Yes, I trust this folder"), src.index("exec claude"))
        r = subprocess.run(["bash", p], capture_output=True, text=True, env={"PATH": os.environ["PATH"], "REV": "abc"})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("step=rev", r.stdout)


LATER = "20261207T120000Z"


class UpdateTests(unittest.TestCase):
    """v0.5 の T2：既に戻した環境を、後の写しに合わせて、差だけを戻す。"""

    def setUp(self):
        self.w = World()
        self.addCleanup(self.w.close)
        self.assertEqual(self.w.main("--no-venv")[0], 0)                          # 先に全て戻した環境
        self.mem = os.path.join(self.w.home, ".claude", "projects", RS._pv.slug(self.w.work), "memory")

    def later(self, **changes):
        """後の写し（LATER）を作る。changes：名 → 中身（None は写しから外す）。"""
        files = dict(self.w.files)
        for k, v in changes.items():
            if v is None:
                files.pop(k)
            else:
                files[k] = v
        d = os.path.join(os.path.dirname(self.w.snap), LATER)
        shutil.rmtree(d, ignore_errors=True)
        for n, b in files.items():
            q = os.path.join(d, n)
            os.makedirs(os.path.dirname(q), exist_ok=True)
            with open(q, "wb") as f:
                f.write(b)
        with open(os.path.join(d, "MANIFEST.json"), "w", encoding="utf-8") as f:
            json.dump({"files": [{"name": n, "sha256": hashlib.sha256(b).hexdigest(), "bytes": len(b)}
                                 for n, b in files.items()]}, f)
        return d

    def read(self, p):
        with open(p, "rb") as f:
            return f.read()

    def test_same_snapshot_writes_nothing(self):
        code, out = self.w.main("--update", "--snapshot", STAMP)
        self.assertEqual(code, 0, out)
        self.assertIn("同じ 6・書く 0（うち今の物を退ける 0）・人が確かめる 0", out)
        self.assertFalse(os.path.exists(os.path.join(self.w.work, "restore", "before-")))

    def test_update_replaces_adds_and_sets_aside(self):
        self.later(**{"memory/a.md": b"a2\n", "memory/b.md": b"b\n",
                                         "claude/settings.json": b'{"x": 1}\n'})
        before = {n: self.read(os.path.join(self.mem, n)) for n in os.listdir(self.mem)}
        code, out = self.w.main("--update", "--snapshot", LATER, "--dry-run")
        self.assertEqual(code, 0, out)
        self.assertIn("同じ 4・書く 2（うち今の物を退ける 1）・人が確かめる 1", out)
        self.assertIn("替える：memory/a.md", out)
        self.assertIn("足す：memory/b.md", out)
        self.assertIn("許可の設定。道具は書き換えない：人が確かめる）：claude/settings.json", out)
        self.assertEqual({n: self.read(os.path.join(self.mem, n)) for n in os.listdir(self.mem)}, before)   # 空流しは書かない
        code, out = self.w.main("--update", "--snapshot", LATER)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.read(os.path.join(self.mem, "a.md")), b"a2\n")
        self.assertEqual(self.read(os.path.join(self.mem, "b.md")), b"b\n")
        self.assertEqual(os.stat(os.path.join(self.mem, "b.md")).st_mode & 0o777, 0o600)
        self.assertEqual(self.read(os.path.join(self.w.home, ".claude", "settings.json")), b"{}\n")   # 許可の設定は書かない
        self.assertTrue(all(n.endswith(".md") for n in os.listdir(self.mem)), os.listdir(self.mem))  # 保全が止まらない
        aside = [d for d in os.listdir(os.path.join(self.w.work, "restore")) if d.startswith("before-")]
        self.assertEqual(len(aside), 1)
        self.assertEqual(self.read(os.path.join(self.w.work, "restore", aside[0], "memory", "a.md")), b"a\n")   # 消さない
        code, out = self.w.main("--update", "--snapshot", LATER)                 # 流し直し：書けた物は同じとして飛ばす
        self.assertEqual(code, 0, out)
        self.assertIn("書く 0", out)

    def test_removed_from_snapshot_is_kept(self):
        self.later(**{"memory/a.md": None})
        code, out = self.w.main("--update", "--snapshot", LATER)
        self.assertEqual(code, 0, out)
        self.assertTrue(os.path.exists(os.path.join(self.mem, "a.md")))           # 写しに無い物は消さない

    def test_expect_base_refuses_local_changes(self):
        self.later(**{"memory/a.md": b"a2\n", "CLAUDE.md": b"# common 2\n"})
        with open(os.path.join(self.w.work, "CLAUDE.md"), "wb") as f:              # 前の写しの後に、この環境で書き換えた
            f.write(b"# local\n")
        code, out = self.w.main("--update", "--snapshot", LATER, "--expect-base", STAMP)
        self.assertEqual(code, 1, out)
        self.assertIn("前の写しと違う（CLAUDE.md）", out)
        self.assertEqual(self.read(os.path.join(self.mem, "a.md")), b"a\n")      # 何も書かない（ほかの物も）
        self.assertEqual(self.read(os.path.join(self.w.work, "CLAUDE.md")), b"# local\n")
        with open(os.path.join(self.w.work, "CLAUDE.md"), "wb") as f:
            f.write(b"# common\n")
        code, out = self.w.main("--update", "--snapshot", LATER, "--expect-base", STAMP)
        self.assertEqual(code, 0, out)
        self.assertIn(f"前の写し {STAMP} と、書く先の今の物が全て同じ", out)
        self.assertEqual(self.read(os.path.join(self.w.work, "CLAUDE.md")), b"# common 2\n")
        os.remove(os.path.join(self.mem, "a.md"))                                  # 前の写しに在った物が消えていても止まる
        self.later(**{"memory/a.md": b"a3\n"})
        code, out = self.w.main("--update", "--snapshot", LATER, "--expect-base", STAMP)
        self.assertEqual(code, 1, out)

    def test_expect_base_refuses_a_missing_target_the_base_had(self):
        """C の #208 の軽微：戻し先が無く、前の写しに在る（退けた後・書く前に止まった形）だけでも止まる。"""
        self.later(**{"memory/a.md": b"a2\n"})
        os.remove(os.path.join(self.mem, "a.md"))
        code, out = self.w.main("--update", "--snapshot", LATER, "--expect-base", STAMP)
        self.assertEqual(code, 1, out)
        self.assertIn("前の写しと違う（memory/a.md）", out)
        self.assertFalse(os.path.exists(os.path.join(self.mem, "a.md")))

    def test_expect_base_refuses_a_target_the_base_did_not_have(self):
        """E の #208 の軽微 1：前の写しに無い名で、戻し先に今ある物（後から足された）も止める。"""
        self.later(**{"memory/new.md": b"n2\n"})
        with open(os.path.join(self.mem, "new.md"), "wb") as f:
            f.write(b"local\n")
        code, out = self.w.main("--update", "--snapshot", LATER, "--expect-base", STAMP)
        self.assertEqual(code, 1, out)
        self.assertIn("前の写しと違う（memory/new.md）", out)
        self.assertEqual(self.read(os.path.join(self.mem, "new.md")), b"local\n")

    def test_aside_place_taken_stops_before_writing_it(self):
        """E の #208 の軽微 2：退け先が既に在る（同じ秒に 2 回）時は、退けずに止まる（上書きしない）。"""
        self.later(**{"memory/a.md": b"a2\n"})
        write, _, _ = RS.update_plan(os.path.join(os.path.dirname(self.w.snap), LATER), self.w.work, self.w.home, None)
        keep = os.path.join(self.w.work, "restore", "before-20261207T120000Z", "memory", "a.md")
        os.makedirs(os.path.dirname(keep))
        with open(keep, "wb") as f:
            f.write(b"earlier\n")
        with self.assertRaises(RS.Stop):
            RS.apply_update(write, self.w.work, "20261207T120000Z")
        self.assertEqual(self.read(keep), b"earlier\n")
        self.assertEqual(self.read(os.path.join(self.mem, "a.md")), b"a\n")

    def test_link_or_odd_target_stops(self):
        self.later(**{"memory/a.md": b"a2\n"})
        os.remove(os.path.join(self.mem, "a.md"))
        os.symlink("/etc/hostname", os.path.join(self.mem, "a.md"))
        code, out = self.w.main("--update", "--snapshot", LATER)
        self.assertEqual(code, 1, out)
        self.assertIn("リンクか読めない", out)
        os.remove(os.path.join(self.mem, "a.md"))
        os.mkfifo(os.path.join(self.mem, "a.md"))
        code, out = self.w.main("--update", "--snapshot", LATER)
        self.assertEqual(code, 1, out)

    def test_refusals(self):
        for args, word in ((["--update"], "--update --snapshot"), (["--snapshot", STAMP], "--update --snapshot"),
                           (["--update", "--snapshot", "2026-12-07"], "YYYYMMDDTHHMMSSZ"),
                           (["--update", "--snapshot", STAMP, "--expect-base", "x"], "YYYYMMDDTHHMMSSZ"),
                           (["--update", "--snapshot", "20991231T000000Z"], "写し 20991231T000000Z が無い"),
                           (["--update", "--snapshot", STAMP, "--from-archive", "x.tar.gz"], "置き先の写しから")):
            code, out = self.w.main(*args)
            self.assertEqual(code, 1, args)
            self.assertIn(word, out, args)

    def test_manifest_mismatch_writes_nothing(self):
        d = self.later(**{"memory/a.md": b"a2\n", "memory/b.md": b"b\n"})
        with open(os.path.join(d, "memory", "b.md"), "wb") as f:
            f.write(b"tampered\n")
        code, out = self.w.main("--update", "--snapshot", LATER)
        self.assertEqual(code, 1, out)
        self.assertIn("MANIFEST と合わない", out)
        self.assertEqual(self.read(os.path.join(self.mem, "a.md")), b"a\n")


if __name__ == "__main__":
    unittest.main()


class OldUserTextTests(unittest.TestCase):
    def test_the_user_text_is_version_5_and_names_version_3_only_to_forbid_it(self):
        """#1 B 7527953548 の R0・R1 の起こし役：版 3（f4c9b3b）は使えない。版 5 は起こし役を、決めた版で SHA-256 を照らして流す。"""
        import hashlib
        import re as _re
        with open(os.path.join(HERE, "..", "docs", "v0.1-user-text.md"), encoding="utf-8") as f:
            s = f.read()
        self.assertIn("利用者の文の版 5", s.split("\n", 1)[0])
        self.assertEqual(s.count("f4c9b3b"), 1)
        self.assertIn("**版 3 の文（`f4c9b3b` を指す物）を貼らない**", s)
        block = _re.findall(r"^```\n(.*?)^```$", s, _re.S | _re.M)
        self.assertEqual(len(block), 1)
        er = _re.search(r"ENTRY_REV=([0-9a-f]{40}) bash /var/tmp/arh-entry.sh", block[0]).group(1)
        es = _re.search(r'echo "([0-9a-f]{64})  /var/tmp/arh-entry.sh" \| sha256sum -c -', block[0]).group(1)
        self.assertIn(f"/{er}/tools/ops/deploy_entry.sh", block[0])
        got = subprocess.run(["git", "-C", os.path.join(HERE, ".."), "show", f"{er}:tools/ops/deploy_entry.sh"],
                             capture_output=True).stdout
        if got:                                                                  # 照らす SHA-256 は、その版の起こし役の物
            self.assertEqual(hashlib.sha256(got).hexdigest(), es)
        old = subprocess.run(["git", "-C", os.path.join(HERE, ".."), "show", "0e5a97c:docs/v0.1-user-text.md"],
                             capture_output=True, text=True).stdout
        if old:                                                                  # 最初のホストの確かめは版 3 と同じ（文字のまま）
            guard = lambda b: b[:b.index("apt-get update")]
            self.assertEqual(guard(block[0]), guard(_re.findall(r"^```\n(.*?)^```$", old, _re.S | _re.M)[0]))
