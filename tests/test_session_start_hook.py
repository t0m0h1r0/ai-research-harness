"""tools/ops/hooks/session_start.py（正本から立ち上がる SessionStart の hook）の試験。"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import old_team  # noqa: E402,F401  前の役の文字の試験
import json
import os
import subprocess
import sys
import unittest

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "ops", "hooks", "session_start.py")


def run(stdin):
    # 役割の分からない場所で流す（試験の場所が session-<x> の下でも、本物の待ちの記録・GitHub を読まない）
    env = dict(os.environ, ARH_TOOL=os.path.join(os.sep, "nonexistent-arh-tool"))
    return subprocess.run([sys.executable, "-I", HOOK], input=stdin, capture_output=True, text=True, timeout=30, cwd=os.sep,
                          env=env)


class SessionStartHookTests(unittest.TestCase):
    def test_output_shape_and_pointers(self):
        for src in ("startup", "clear", "compact"):
            with self.subTest(source=src):
                p = run(json.dumps({"hook_event_name": "SessionStart", "source": src, "session_id": "x"}))
                self.assertEqual(p.returncode, 0)
                h = json.loads(p.stdout)["hookSpecificOutput"]
                self.assertEqual(h["hookEventName"], "SessionStart")
                t = h["additionalContext"]
                for want in ("docs/operations.md", "2 節の先頭の表", "MEMORY.md", "labels=owner:", "Issue・PR",
                             "SHA-256", "ghview.py", "6.1a", "7 節", "gh issue list は PR を出さない", "needs:<役割>",
                             "会話の中だけで言われた指示・約束は残っていない"):
                    self.assertIn(want, t)
                self.assertLess(len(t), 2000)               # 役割の分からない場所：前からの文だけ（2,000 字の内）

    def test_unreadable_input_still_outputs(self):
        p = run("not json")
        self.assertEqual(p.returncode, 0)
        self.assertIn("additionalContext", json.loads(p.stdout)["hookSpecificOutput"])

    def test_reads_and_writes_nothing_itself(self):
        """その 97＋#272 の順 4：hook が呼ぶのは waits.py の table・next と plan.py --brief・team.py line（どれも読むだけ）の 4 つだけ。hook 自身はファイル・網を開かない。"""
        with open(HOOK) as f:
            src = f.read()
        for bad in ("open(", "os.system", "urllib", "socket", "Popen", "shell=True", '"take"', '"done"', '"set"', '"clear"'):
            self.assertNotIn(bad, src)
        self.assertEqual(src.count("run(["), 4)
        self.assertIn('tool, "line", cwd', src)
        self.assertIn('tool, "--brief", *(["--role", role]', src)
        self.assertIn('"table", role]', src)
        self.assertIn('"next", role, "--json"]', src)


import importlib.util  # noqa: E402
import tempfile  # noqa: E402
import shutil  # noqa: E402

_spec = importlib.util.spec_from_file_location("session_start", HOOK)
SS = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(SS)


class WaitsTableInHookTests(unittest.TestCase):
    """その 97（#1 B 7529504915）：始めの hook が、その役割の待ちの表を足す。異常の時も立ち上がりを止めない。"""
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="arh-hook-test-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.tool = os.path.join(self.root, "tool")
        os.makedirs(os.path.join(self.tool, "tools", "ops"))
        self.work = os.path.join(self.root, "work")
        os.makedirs(os.path.join(self.work, "session-g", "repo"))

    def fake_waits(self, body):
        with open(os.path.join(self.tool, "tools", "ops", "waits.py"), "w") as f:
            f.write("import sys\n" + body)

    def run_hook(self, cwd):
        env = dict(os.environ, ARH_TOOL=self.tool)
        p = subprocess.run([sys.executable, "-I", HOOK], input=json.dumps({"source": "startup", "cwd": cwd}),
                           capture_output=True, text=True, timeout=60, env=env)
        self.assertEqual(p.returncode, 0)
        return json.loads(p.stdout)["hookSpecificOutput"]["additionalContext"]

    def test_role_table_is_added_with_the_note(self):
        self.fake_waits("print('== 役割 G の待ち（偽）'); print(' '.join(sys.argv[1:]))\n")
        t = self.run_hook(os.path.join(self.work, "session-g", "repo"))
        self.assertIn("【役割 G の待ちの今の状態", t)
        self.assertIn(f"--work {self.work} table g", t)                         # 作業の場所と役割を cwd から
        self.assertIn("「まだ」「分からない」の待ちに依る作業・マージ・承認済みと見た実行は、始めない", t)
        self.assertIn("真正さは保証しない", t)
        self.assertIn("docs/operations.md", t)                                   # 前からの文は残る

    def test_no_role_no_table(self):
        self.fake_waits("raise SystemExit('呼ばれてはいけない')\n")
        t = self.run_hook(self.root)
        self.assertNotIn("待ちの今の状態", t)

    def test_failures_never_stop_the_start(self):
        for body, want in (("raise SystemExit(3)\n", "確かめられなかった（終了 3）"),
                           ("print('x' * 10000)\n", "長いので切った")):
            with self.subTest(want=want):
                self.fake_waits(body)
                t = self.run_hook(os.path.join(self.work, "session-g"))
                self.assertIn(want, t)
                self.assertLess(len(t), 10000)
        def boom(*a, **k):
            raise subprocess.TimeoutExpired("waits.py", SS.TIMEOUT)
        self.assertIn(f"確かめられなかった（{SS.TIMEOUT} 秒で打ち切った）", SS.waits_table(os.path.join(self.work, "session-g"), run=boom))
        def oserr(*a, **k):
            raise OSError("無い")
        self.assertIn("確かめられなかった（OSError）", SS.waits_table(os.path.join(self.work, "session-g"), run=oserr))
        os.remove(os.path.join(self.tool, "tools", "ops", "waits.py"))          # 道具が無い：python が終了 2 で返す
        self.assertIn("確かめられなかった（終了 2）", self.run_hook(os.path.join(self.work, "session-g")))


class HookGapTests(unittest.TestCase):
    """#249 E の Minor：時間切れの値と渡し方・外側の例外・役割の読み・出力が None の時。"""
    def capture(self):
        seen = {}

        def run(argv, **kw):
            seen["argv"], seen["kw"] = argv, kw
            return subprocess.CompletedProcess(argv, 0, None, "")             # 出力が None でも落ちない
        return seen, run

    def test_timeout_isolation_and_stdin_are_passed(self):
        seen, run = self.capture()
        t = SS.waits_table(os.path.join(os.sep, "w", "session-g"), run=run)
        self.assertLessEqual(SS.TIMEOUT + 2, SS.SETTINGS_TIMEOUT)               # v0.6.3：設定の上限 10 秒より 2 秒以上短い（#1 7535839345）
        self.assertEqual(SS.SETTINGS_TIMEOUT, 10)
        self.assertEqual(seen["kw"]["timeout"], SS.TIMEOUT)
        self.assertIs(seen["kw"]["stdin"], subprocess.DEVNULL)
        self.assertEqual(seen["argv"][1], "-I")
        self.assertEqual(seen["argv"][-4:], ["--work", os.path.join(os.sep, "w"), "table", "g"])
        self.assertIn(SS.NOTE, t)                                                # 出力が None でも注まで出る

    def test_role_reading(self):
        self.assertIsNone(SS.role_of(os.path.join(os.sep, "w", "session-G", "x")))      # 小文字 1 字でない
        self.assertIsNone(SS.role_of(os.path.join(os.sep, "w", "session-g2", "x")))
        self.assertEqual(SS.role_of(os.path.join(os.sep, "a", "session-c", "b", "session-g", "c")),
                         ("g", os.path.join(os.sep, "a", "session-c", "b")))             # 一番内側の物
        self.assertIsNone(SS.role_of(os.path.join(os.sep, "w", "session-gg")))

    def test_any_unexpected_error_still_outputs(self):
        import io
        orig = SS.waits_table

        def boom(cwd):
            raise RuntimeError("想定外")
        SS.waits_table = boom
        self.addCleanup(setattr, SS, "waits_table", orig)
        old_in, old_out = sys.stdin, sys.stdout
        sys.stdin, sys.stdout = io.StringIO(json.dumps({"cwd": "/w/session-g"})), io.StringIO()
        try:
            code = SS.main()
            out = sys.stdout.getvalue()
        finally:
            sys.stdin, sys.stdout = old_in, old_out
        self.assertEqual(code, 0)
        t = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("確かめられなかった（RuntimeError）", t)
        self.assertIn("docs/operations.md", t)


R = "ccd-two-phase"


def plan_out(ready, counts=None):
    return json.dumps({"role": "g", "places": [], "bad": [], "ready": ready,
                       "counts": counts if counts is not None else {"READY": len(ready or []), "依存待ち": 1, "WAITING": 2}})


class NextWorkInHookTests(unittest.TestCase):
    """#272 の順 4：始めの hook に、主・次・予備の先頭の READY を足す。読めない時は「作業が無い」と書かない。"""
    def fake(self, code=0, out="", exc=None):
        seen = []

        def run(argv, **kw):
            seen.append((argv, kw))
            if exc:
                raise exc
            return subprocess.CompletedProcess(argv, code, out, "")
        return seen, run

    def test_top_of_each_priority_and_counts(self):
        ready = [{"id": f"{R}#482/1.{i}", "priority": p, "goal": "G4", "done_when": "表" if i == 1 else ""}
                 for i, p in ((1, "主"), (2, "主"), (3, "予備"))]
        seen, run = self.fake(out=plan_out(ready))
        t = SS.work_section(os.path.join(os.sep, "w", "session-g", "x"), run=run)
        self.assertIn("【役割 G の次の作業（基盤の hook：waits.py next。#272）】", t)
        self.assertIn(f"- 主：{R}#482/1.1（G4・完了＝表）。ほかに 1", t)
        self.assertIn("- 次：READY は無い", t)
        self.assertIn(f"- 予備：{R}#482/1.3（G4・完了＝―）", t)
        self.assertIn("- 内訳：READY 3・依存待ち 1・RUNNING ?・COMPUTING ?・WAITING 2", t)
        argv, kw = seen[0]
        self.assertEqual((argv[1], argv[-5:]), ("-I", ["--work", os.path.join(os.sep, "w"), "next", "g", "--json"]))
        self.assertEqual((kw["timeout"], kw["stdin"]), (SS.TIMEOUT, subprocess.DEVNULL))
        seen, run = self.fake(out=plan_out([]))
        t = SS.work_section("/w/session-g", run=run)
        self.assertEqual([x for x in t.splitlines() if "READY は無い" in x], ["- 主：READY は無い", "- 次：READY は無い",
                                                                             "- 予備：READY は無い"])
        self.assertEqual(SS.work_section("/w/elsewhere", run=run), "")

    def test_unreadable_never_says_no_work(self):
        for seen_run in (self.fake(code=1, out="読めない"), self.fake(out="壊れ"), self.fake(out=plan_out(None)),
                         self.fake(out=json.dumps({"ready": []})), self.fake(out=plan_out(["x"])),
                         self.fake(out=plan_out([], counts=[])),
                         self.fake(exc=subprocess.TimeoutExpired("x", 7)), self.fake(exc=OSError("x"))):
            t = SS.work_section("/w/session-d", run=seen_run[1])
            self.assertIn("確かめられなかった", t)
            self.assertIn("作業が無い、とは読まない", t)
            self.assertNotIn("READY は無い", t)
        _, run = self.fake(code=1, out=plan_out([{"id": "x", "priority": "主", "goal": "G", "done_when": ""}]))
        t = SS.work_section("/w/session-d", run=run)                      # 終了 1 なら、出力が読めても使わない
        self.assertIn("確かめられなかった（終了 1）", t)
        self.assertNotIn("- 主：x", t)

    def test_fields_are_capped(self):
        ready = [{"id": "i" * 500, "priority": "主", "goal": "g" * 500, "done_when": "あ" * 50000}]
        _, run = self.fake(out=plan_out(ready, counts={"READY": "9" * 500}))
        t = SS.work_section("/w/session-d", run=run)
        self.assertLess(len(t), 1200)
        self.assertIn("あ" * 120 + "…（切った）", t)
        self.assertNotIn("あ" * 121, t)

    def test_sections_are_isolated(self):
        orig = SS.waits_table, SS.work_section
        self.addCleanup(lambda: (setattr(SS, "waits_table", orig[0]), setattr(SS, "work_section", orig[1])))

        def boom(cwd):
            raise RuntimeError("x")
        SS.waits_table, SS.work_section = boom, (lambda cwd: "\n\n【次の作業の節】")
        t = SS.sections("/w/session-g")
        self.assertIn("【待ちの今の状態】確かめられなかった（RuntimeError）", t)
        self.assertIn("【次の作業の節】", t)
        SS.waits_table, SS.work_section = (lambda cwd: "\n\n【表の節】"), boom
        t = SS.sections("/w/session-g")
        self.assertIn("【表の節】", t)
        self.assertIn("【次の作業】確かめられなかった（RuntimeError）。作業が無い、とは読まない。", t)

    def test_launch_form_runs_both_in_parallel_within_the_limit(self):
        """配る形：table と next がそれぞれ 4 秒かかっても、合わせて設定の上限（10 秒）より十分に短い（並んで流す）。"""
        import time
        root = tempfile.mkdtemp(prefix="arh-hook-par-")
        self.addCleanup(shutil.rmtree, root, True)
        os.makedirs(os.path.join(root, "tool", "tools", "ops"))
        os.makedirs(os.path.join(root, "work", "session-d"))
        with open(os.path.join(root, "tool", "tools", "ops", "waits.py"), "w") as f:
            f.write("import sys, time, json\ntime.sleep(4)\n"
                    "print(json.dumps({'ready': [{'id': 'x', 'priority': '次', 'goal': 'K3', 'done_when': ''}], 'counts': {}})"
                    " if 'next' in sys.argv else '== 表（偽）')\n")
        env = dict(os.environ, ARH_TOOL=os.path.join(root, "tool"))
        t0 = time.monotonic()
        p = subprocess.run([sys.executable, "-I", HOOK], input=json.dumps({"cwd": os.path.join(root, "work", "session-d")}),
                           capture_output=True, text=True, timeout=60, env=env)
        took = time.monotonic() - t0
        t = json.loads(p.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("== 表（偽）", t)
        self.assertIn("- 次：x（K3・完了＝―）", t)
        self.assertLess(took, 7.5, f"{took:.1f} 秒")


class VersionLineTests(unittest.TestCase):
    """#328：動いている版とずれの 1 行。読めない時は「ずれは無い」と書かない。"""
    def test_line_and_failures(self):
        def ok(argv, **kw):
            self.assertEqual((argv[1], argv[-2:], kw["timeout"]), ("-I", ["line", "/w/session-v"], SS.TIMEOUT))
            return subprocess.CompletedProcess(argv, 0, "【版】規則と道具 v9.9.9（abcdef0）。ずれ：無い。\n", "")
        self.assertEqual(SS.version_line("/w/session-v", run=ok), "\n\n【版】規則と道具 v9.9.9（abcdef0）。ずれ：無い。")

        def fails(code, out):
            return lambda argv, **kw: subprocess.CompletedProcess(argv, code, out, "")

        def slow(argv, **kw):
            raise subprocess.TimeoutExpired("x", 7)

        def gone(argv, **kw):
            raise OSError("x")
        for run_ in (fails(2, ""), fails(0, "別の字"), fails(1, "【版】x"), slow, gone):
            t = SS.version_line("/w", run=run_)
            self.assertIn("【版】確かめられなかった", t)
            self.assertIn("ずれが無い、とは読まない", t)


class BoardCutTests(unittest.TestCase):
    """「問題と、始める票」は 10 行まで。落ちる行が在れば、その数を 10 行目に出す。"""

    def rows(self, n):
        run = lambda argv, **kw: subprocess.CompletedProcess(argv, 0, "".join(f"- {i}\n" for i in range(n)), "")      # noqa: E731
        return SS.board(".", run=run).strip().splitlines()[1:]

    def test_ten_lines_are_all_shown(self):
        self.assertEqual(self.rows(10), [f"- {i}" for i in range(10)])

    def test_dropped_lines_are_counted_within_ten(self):
        for n in (11, 25):
            with self.subTest(n=n):
                self.assertEqual(self.rows(n), [f"- {i}" for i in range(9)] + [f"ほか {n - 9} 行（plan.py --brief で読む）"])


class CutTests(unittest.TestCase):
    def test_long_field_is_cut_with_a_mark(self):
        n = SS.MAX_FIELD
        self.assertEqual(SS._cut("長" * n), "長" * n)
        self.assertEqual(SS._cut("長" * (n + 1)), "長" * n + "…（切った）")
        self.assertEqual(SS._cut(None), "")

if __name__ == "__main__":
    unittest.main()
