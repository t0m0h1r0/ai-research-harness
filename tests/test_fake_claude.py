"""M5 の区間 B で使う偽の claude（tests/fixtures/bin/claude、#54）の試験。

偽の claude は害の無い局所の Python の台本（ファイルを書かず、ネットワークに触れない）なので、本物のプロセスで動かし、
出力を判定の本体と同じ検査（`check_stream`・`end_reason_of`）に通す。本物の claude は呼ばない。
"""

import os
import subprocess
import sys
import unittest

from arh import dispatch as dp

FAKE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "bin", "claude")
MODEL = "claude-test-model-1"


def run(mode, *extra, sleep=None):
    argv = [sys.executable, "-I", FAKE, "-p", "x", "--model", MODEL, "--output-format", "stream-json", *extra]
    env = {"PATH": "/usr/bin:/bin", "FAKE_MODE": mode}
    if sleep is not None:
        env["FAKE_SLEEP"] = sleep
    p = subprocess.run(argv, capture_output=True, text=True, timeout=30, env=env)
    chk = dp.check_stream(p.stdout.splitlines(), MODEL)
    return p, chk, dp.end_reason_of(chk, p.returncode, False)


class FakeClaudeTests(unittest.TestCase):
    def test_is_executable_and_runs_with_isolated_python(self):
        self.assertTrue(os.access(FAKE, os.X_OK))
        with open(FAKE, encoding="utf-8") as f:
            self.assertEqual(f.readline().strip(), "#!/usr/bin/python3 -I")

    def test_ok_completes_with_the_requested_model(self):
        p, chk, end = run("ok")
        self.assertEqual((p.returncode, end), (0, "completed"))
        self.assertFalse(chk["model_mismatch"])
        self.assertTrue(chk["model_seen"])
        self.assertEqual((chk["parse_errors"], chk["shape_errors"], chk["forbidden"]), (0, 0, []))
        self.assertEqual(run("ok")[0].stdout, p.stdout)                          # 毎回同じ（決まった出力）

    def test_mismatch_is_detected(self):
        p, chk, end = run("mismatch")
        self.assertEqual(p.returncode, 0)
        self.assertTrue(chk["model_mismatch"])                                   # 判定は保留にする（T-23）

    def test_model_unavailable_fails_without_another_model(self):
        p, chk, end = run("model-unavailable")
        self.assertEqual((p.returncode, end), (1, "failed"))                     # T-23b
        self.assertFalse(chk["model_mismatch"])                                  # 代わりのモデルで応答していない
        self.assertFalse(chk["models"] | chk["usage_models"])

    def test_slow_sleeps_then_completes_like_ok(self):
        # 本体が動いている間を作るモード（T-21 の二重の起動の拒否を実機で見るため）。眠った後は ok と同じ出力
        import time
        t0 = time.monotonic()
        p, chk, end = run("slow", sleep="0.4")
        self.assertGreaterEqual(time.monotonic() - t0, 0.4)
        self.assertEqual((p.returncode, end), (0, "completed"))
        self.assertEqual(p.stdout, run("ok")[0].stdout)

    def test_slow_rejects_bad_sleep(self):
        for v in ("abc", "-1", "601", "nan"):
            with self.subTest(v=v):
                p, chk, end = run("slow", sleep=v)
                self.assertEqual((p.returncode, p.stdout), (2, ""))
                self.assertIn("FAKE_SLEEP", p.stderr)

    def test_unknown_mode_fails_instead_of_passing(self):
        # 綴りの誤りなどを黙って ok にしない（E の判定 PR #87 の Minor 1）
        for mode in ("model_unavailable", "OK", ""):
            with self.subTest(mode=mode):
                p, chk, end = run(mode)
                self.assertEqual((p.returncode, end), (2, "failed"))
                self.assertEqual(p.stdout, "")
                self.assertIn("FAKE_MODE", p.stderr)

    def test_log_keeps_flags_but_not_the_prompt(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            log = os.path.join(d, "argv.jsonl")
            for mode in ("ok", "model-unavailable"):
                subprocess.run([sys.executable, "-I", FAKE, "-p", "秘密の文", "--model", MODEL, "--effort", "high"],
                               capture_output=True, text=True, timeout=30,
                               env={"PATH": "/usr/bin:/bin", "FAKE_MODE": mode, "FAKE_LOG": log})
            with open(log, encoding="utf-8") as f:
                rows = [json.loads(l) for l in f]
        self.assertEqual(len(rows), 2)
        for r in rows:
            self.assertEqual(r["argv"], ["-p", "--model", MODEL, "--effort", "high"])   # 文は残さない、引数は残す
            self.assertNotIn("秘密の文", json.dumps(r, ensure_ascii=False))

    def test_writes_nothing_and_default_mode_is_ok(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = subprocess.run([sys.executable, "-I", FAKE, "--model", MODEL], capture_output=True, text=True,
                               timeout=30, cwd=d, env={"PATH": "/usr/bin:/bin"})
            self.assertEqual(os.listdir(d), [])
        chk = dp.check_stream(p.stdout.splitlines(), MODEL)
        self.assertEqual(dp.end_reason_of(chk, p.returncode, False), "completed")
        self.assertFalse(chk["model_mismatch"])                                  # 既定は ok（違うモデルを出さない）



from tests.test_dispatch import Env as _DispatchEnv  # noqa: E402  判定の試験と同じ状態の場所の用意


class SlowRoleRunTests(_DispatchEnv):
    """本物の role_run を 2 つ重ね、この偽の claude（slow）が動いている間の 2 回目が役割の鍵で拒まれることを、本物の
    プロセスで確かめる（T-21 の二重の起動の拒否。M5 の手順で使う形。判定の試験の Env の中の偽物でなく、
    tests/fixtures/bin/claude を使う）。"""

    def setUp(self):
        super().setUp()
        import shutil
        shutil.copy(FAKE, os.path.join(self.bin, "claude"))
        os.environ["FAKE_MODE"] = "slow"
        os.environ["FAKE_SLEEP"] = "1.5"

    def test_second_launch_refused_while_slow_runs(self):
        import threading
        out = {}
        t = threading.Thread(target=lambda: out.update(first=dp.role_run(self.c, "a", self.paths, "/cfg", "r", "s")))
        t.start()
        held = False
        for _ in range(200):
            if dp.lock_held(self.paths.lock("role-a")):
                held = True
                break
            threading.Event().wait(0.05)
        if not held:
            t.join()
        self.assertTrue(held, f"1 つ目が鍵を取らなかった：{out.get('first')}")
        st, sess = dp.build_state(self.paths, ["a"])            # 動いている間の判定は、その役割を起こさない
        self.assertEqual(sess["a"]["state"], "running")
        second = dp.role_run(self.c, "a", self.paths, "/cfg", "r", "s")
        t.join()
        self.assertFalse(second["started"])
        self.assertIn("二重の起動を拒否", second["reason"])
        self.assertTrue(out["first"]["started"])
        self.assertEqual(len(self.calls()), 1)                  # 本体は 1 回だけ動いた


if __name__ == "__main__":
    unittest.main()
