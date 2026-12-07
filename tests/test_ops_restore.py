"""tools/ops/restore.py（v0.1 の復元）の試験。git・gh は偽（本物の GitHub に触れない）。書庫のファイルは試験の中で作る。"""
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


class World:
    def __init__(self):
        self.root = tempfile.mkdtemp(prefix="arh-rs-test-")
        self.work, self.home, self.opt = (os.path.join(self.root, x) for x in ("work", "home", "opt"))
        self.snap = os.path.join(self.root, "src", STAMP)
        self.files = {"CLAUDE.md": b"# common\n", "claude/settings.json": b"{}\n", "memory/MEMORY.md": b"- x\n",
                      "memory/a.md": b"a\n", "extra/session-e/keep/r.py": b"print(1)\n", "triggers.json": b"[]\n"}
        self.calls = []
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
        if argv[0] == "git":
            assert argv[1:5] == RS._pv.GIT_AUTH and kw.get("env", {}).get("GIT_TERMINAL_PROMPT") == "0"
            args = argv[5:]
            if args[0] == "clone":
                dst = args[-1]
                os.makedirs(dst)
                if args[-2].endswith(RS._pv.DEST + ".git"):                      # 置き先：写しを 2 つ（後の写しが在れば足す）
                    for n in os.listdir(os.path.dirname(self.snap)):
                        shutil.copytree(os.path.join(os.path.dirname(self.snap), n), os.path.join(dst, "snapshots", n),
                                        symlinks=True)                         # git はリンクをリンクのまま
                    os.makedirs(os.path.join(dst, "snapshots", "20261205T000000Z"))
                elif args[-2] == RS.HARNESS:
                    for h in RS.HOOKS:
                        p = os.path.join(dst, "tools", "ops", "hooks", h)
                        os.makedirs(os.path.dirname(p), exist_ok=True)
                        with open(p, "w") as f:
                            f.write(f"# {h}\n")
                return subprocess.CompletedProcess(argv, 0, "", "")
        return subprocess.CompletedProcess(argv, 0, "", "")                    # venv・pip

    def main(self, *args):
        out = io.StringIO()
        code = RS.main(["--work", self.work, "--home", self.home, "--opt", self.opt, *args], run=self.run, out=out)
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
        self.assertFalse(any(c[0] == "git" for c in self.w.calls))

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
