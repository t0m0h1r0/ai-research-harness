"""tools/ops/hooks/session_start.py（正本から立ち上がる SessionStart の hook）の試験。"""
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
        """その 97：hook が呼ぶのは waits.py table の 1 つだけ。hook 自身はファイル・網を開かない。"""
        src = open(HOOK).read()
        for bad in ("open(", "os.system", "urllib", "socket", "Popen", "shell=True"):
            self.assertNotIn(bad, src)
        self.assertEqual(src.count("run(["), 1)
        self.assertIn('"table", role]', src)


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


if __name__ == "__main__":
    unittest.main()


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
        self.assertIsNone(SS.role_of(os.path.join(os.sep, "w", "session-h", "x")))      # a〜g の外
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
