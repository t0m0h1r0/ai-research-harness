"""arh.dispatch の単体の試験（偽の claude を PATH に置く。本物の claude は起動しない）。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import tomllib
import unittest
from unittest import mock

from arh import dispatch as dp
from arh import queue as q

HERE = os.path.dirname(os.path.abspath(__file__))
PROFILE = os.path.join(HERE, "..", "profiles", "basilisk-cupy", "project.toml")
NOW = q._parse_ts("2026-01-10T12:00:00Z")

FAKE = f"""#!{sys.executable}
import json, os, sys, time
log = os.environ["FAKE_LOG"]
with open(log, "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
mode = os.environ.get("FAKE_MODE", "ok")
model = os.environ.get("FAKE_MODEL") or sys.argv[sys.argv.index("--model") + 1]
if mode == "sleep":
    time.sleep(float(os.environ.get("FAKE_SLEEP", "1")))
tools = ["Read", "Edit"] + (["ScheduleWakeup"] if mode == "tools" else [])
mcp = [{{"name": "claude-code-remote"}}] if mode == "mcp" else []
print(json.dumps({{"type": "system", "subtype": "init", "model": model, "tools": tools, "mcp_servers": mcp,
                  "session_id": "fake-session"}}))
if mode == "limit":
    print(json.dumps({{"type": "rate_limit_event", "rate_limit_info": {{"status": "rejected", "resetsAt": 1768050000}}}}))
    print(json.dumps({{"type": "result", "is_error": True, "modelUsage": {{}}}}))
    sys.exit(1)
if mode == "fail":
    print(json.dumps({{"type": "result", "is_error": True, "modelUsage": {{}}}}))
    sys.exit(1)
if mode == "garbage":
    print("not json")
print(json.dumps({{"type": "assistant", "message": {{"model": model, "content": []}}}}))
print(json.dumps({{"type": "result", "is_error": False, "modelUsage": {{model: {{}}}}, "session_id": "fake-session"}}))
"""


def cfg() -> dict:
    with open(PROFILE, "rb") as f:
        return tomllib.load(f)


def it(n, *labels):
    return q.Item("research", n, "issue", frozenset(labels), "2026-01-10T11:00:00Z")


def reads(*items, ok=True):
    return {"research": q.RepoRead(ok, list(items) if ok else [], None if ok else "x"),
            "harness": q.RepoRead(True, [])}


class Env(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.bin = os.path.join(self.tmp.name, "bin")
        os.makedirs(self.bin)
        with open(os.path.join(self.bin, "claude"), "w") as f:
            f.write(FAKE)
        os.chmod(os.path.join(self.bin, "claude"), 0o755)
        self.log = os.path.join(self.tmp.name, "claude.log")
        self.paths = dp.Paths(os.path.join(self.tmp.name, "state"))
        self.env = mock.patch.dict(os.environ, {"PATH": self.bin + os.pathsep + os.environ["PATH"],
                                                "FAKE_LOG": self.log, "FAKE_MODE": "ok"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.c = cfg()
        self.fake_proc = os.path.join(self.tmp.name, "proc")     # 既存の環境の無いホストを模す
        os.makedirs(os.path.join(self.fake_proc, "1"))
        with open(os.path.join(self.fake_proc, "1", "cmdline"), "wb") as f:
            f.write(b"/sbin/init\0")

    def calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return [json.loads(l) for l in f]

    def run_dispatch(self, rd, now=NOW, **kw):
        kw.setdefault("no_lease", True)
        kw.setdefault("proc_root", self.fake_proc)
        return dp.dispatch(self.c, self.paths, "/cfg", rd, now, launcher="inline", clock=lambda: now, **kw)

    def record(self, r):
        with open(self.paths.role_record(r)) as f:
            return json.load(f)


class DispatchTests(Env):
    def test_only_roles_with_work_are_launched(self):
        rep = self.run_dispatch(reads(it(1, "owner:a", "status:ready")))
        self.assertEqual([x["role"] for x in rep["launched"]], ["a"])
        calls = self.calls()
        self.assertEqual(len(calls), 1)
        argv = calls[0]
        self.assertEqual(argv[argv.index("--model") + 1], "claude-opus-5-5")
        for flag in ("--strict-mcp-config", "--permission-mode", "--output-format"):
            self.assertIn(flag, argv)
        self.assertNotIn("--fallback-model", argv)
        self.assertEqual(self.record("a")["last_run"]["end_reason"], "completed")

    def test_empty_queue_launches_nobody_including_fable_roles(self):
        rep = self.run_dispatch(reads())
        self.assertEqual(rep["launched"], [])
        self.assertEqual(self.calls(), [])

    def test_unchanged_queue_not_relaunched_and_resume_used(self):
        rd = reads(it(1, "owner:a", "status:ready"))
        self.run_dispatch(rd)
        self.run_dispatch(rd)
        self.assertEqual(len(self.calls()), 1)                     # 変化なし = 起こさない
        rd2 = reads(it(1, "owner:a", "status:review"))
        self.run_dispatch(rd2)
        calls = self.calls()
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[1][calls[1].index("--resume") + 1], "fake-session")

    def test_session_id_not_in_record(self):
        self.run_dispatch(reads(it(1, "owner:a", "status:ready")))
        with open(self.paths.role_record("a")) as f:
            self.assertNotIn("fake-session", f.read())
        self.assertEqual(oct(os.stat(self.paths.role_session("a")).st_mode & 0o777), "0o600")

    def test_unknown_repo_launches_nobody_and_reports_after_three(self):
        for i in range(3):
            rep = self.run_dispatch(reads(ok=False))
        self.assertEqual(rep["launched"], [])
        self.assertTrue(any("不明が 3 回" in n["problem"] for n in rep["notifications"]))

    def test_lease_check_refuses_without_explicit_flag(self):
        rep = self.run_dispatch(reads(it(1, "owner:a", "status:ready")), no_lease=False)
        self.assertIn("refused", rep)
        self.assertEqual(self.calls(), [])

    def test_dry_run_launches_nothing_and_writes_nothing(self):
        rep = self.run_dispatch(reads(it(1, "owner:a", "status:ready")), dry_run=True)
        self.assertEqual(rep["launched"][0]["reason"], "dry-run")
        self.assertEqual(self.calls(), [])
        self.assertFalse(os.path.exists(self.paths.role_record("a")))

    def test_existing_remote_control_refuses_launch(self):
        os.makedirs(os.path.join(self.fake_proc, "42"))
        with open(os.path.join(self.fake_proc, "42", "cmdline"), "wb") as f:
            f.write(b"claude\0rc\0")
        rep = self.run_dispatch(reads(it(1, "owner:a", "status:ready")))
        self.assertIn("Remote Control", rep["refused"])
        self.assertEqual(self.calls(), [])
        rep = self.run_dispatch(reads(it(1, "owner:a", "status:ready")), dry_run=True)   # dry-run は判定だけ
        self.assertNotIn("refused", rep)
        rep = self.run_dispatch(reads(it(1, "owner:a", "status:ready")), proc_root="/nonexistent-proc")
        self.assertIn("確かめられない", rep["refused"])

    def test_concurrent_dispatch_refused(self):
        with dp.try_lock(self.paths.lock("dispatch")) as got:
            self.assertTrue(got)
            rep = self.run_dispatch(reads(it(1, "owner:a", "status:ready")))
        self.assertIn("refused", rep)


class RoleRunTests(Env):
    def test_double_launch_of_same_role_refused(self):
        os.environ["FAKE_MODE"] = "sleep"
        os.environ["FAKE_SLEEP"] = "1.5"
        out = {}

        def first():
            out["first"] = dp.role_run(self.c, "a", self.paths, "/cfg", "r", "s")
        t = threading.Thread(target=first)
        t.start()
        for _ in range(50):
            if dp.lock_held(self.paths.lock("role-a")):
                break
            threading.Event().wait(0.05)
        second = dp.role_run(self.c, "a", self.paths, "/cfg", "r", "s")
        t.join()
        self.assertFalse(second["started"])
        self.assertTrue(out["first"]["started"])
        self.assertEqual(len(self.calls()), 1)
        # 動作中の間の判定は、その役割を起こさない
        st, sess = dp.build_state(self.paths, ["a"])
        self.assertEqual(sess["a"]["state"], "idle")    # 終わった後は idle

    def test_running_record_with_free_lock_is_interrupted_failure(self):
        dp.write_json(self.paths.role_record("a"), {"status": "running", "started_at": "2026-01-10T11:59:00Z",
                                                    "signature": "x", "last_run": None})
        st, sess = dp.build_state(self.paths, ["a"])
        self.assertEqual(sess["a"]["state"], "failed")
        self.assertEqual(st["roles"]["a"]["last_run"]["consecutive_failures"], 1)
        # 判定：再試行の間隔（10 分）の前は起こさない
        doc = q.judge(self.c, reads(it(1, "owner:a", "status:ready")), sess, now=NOW, state=st)
        a = next(x for x in doc["roles"] if x["role"] == "a")
        self.assertEqual((a["wake"], a["reason_kind"]), (False, "retry-wait"))

    def test_failures_count_up_to_retry_limit(self):
        os.environ["FAKE_MODE"] = "fail"
        rd = reads(it(1, "owner:a", "status:ready"))
        t = NOW
        launched = 0
        for k in range(8):
            rep = self.run_dispatch(rd, now=t)
            launched += len(rep["launched"])
            t += 3 * 3600   # 再試行の間隔を十分に過ぎる
        self.assertEqual(launched, 3)                      # retry_max = 3
        self.assertEqual(self.record("a")["last_run"]["consecutive_failures"], 3)
        self.assertTrue(any(n.get("problem") == "再試行の上限" for n in rep["notifications"]))

    def test_model_mismatch_holds_role(self):
        os.environ["FAKE_MODEL"] = "claude-sonnet-5-5"
        res = dp.role_run(self.c, "a", self.paths, "/cfg", "r", "s")
        self.assertEqual(res["end_reason"], "failed")
        self.assertTrue(os.path.exists(self.paths.hold("a")))
        st, sess = dp.build_state(self.paths, ["a"])
        self.assertEqual(sess["a"]["state"], "unknown")    # 保留：判定は起こさない
        del os.environ["FAKE_MODEL"]

    def test_unreadable_model_holds_role(self):
        os.environ["FAKE_MODE"] = "garbage"
        res = dp.role_run(self.c, "a", self.paths, "/cfg", "r", "s")
        self.assertEqual(res["end_reason"], "failed")      # 読めない行がある = 失敗

    def test_forbidden_tools_or_mcp_hold_role(self):
        for mode in ("tools", "mcp"):
            os.environ["FAKE_MODE"] = mode
            res = dp.role_run(self.c, "c", self.paths, "/cfg", "r", "s")
            self.assertIn("起動の経路を増やす道具が残っている", res["problems"])
            os.unlink(self.paths.hold("c"))

    def test_rate_limit_recorded_and_lifted_later(self):
        os.environ["FAKE_MODE"] = "limit"
        rd = reads(it(1, "owner:a", "status:ready"))
        self.run_dispatch(rd)
        last = self.record("a")["last_run"]
        self.assertEqual(last["end_reason"], "rate_limited")
        self.assertEqual(last["consecutive_failures"], 0)
        os.environ["FAKE_MODE"] = "ok"
        rep = self.run_dispatch(rd, now=NOW + 60)                     # 解除の前
        self.assertEqual(rep["launched"], [])
        rep = self.run_dispatch(rd, now=1768050000 + 60)              # 解除の後
        self.assertEqual([x["role"] for x in rep["launched"]], ["a"])

    def test_invalid_record_is_unknown(self):
        os.makedirs(os.path.dirname(self.paths.role_record("a")), exist_ok=True)
        with open(self.paths.role_record("a"), "w") as f:
            f.write("{")
        rep = self.run_dispatch(reads(it(1, "owner:a", "status:ready")))
        self.assertEqual(rep["launched"], [])
        self.assertEqual(next(j for j in rep["judge"] if j["role"] == "a")["reason_kind"], "state-invalid")

    def test_timeout(self):
        os.environ["FAKE_MODE"] = "sleep"
        os.environ["FAKE_SLEEP"] = "3"
        res = dp.role_run(self.c, "a", self.paths, "/cfg", "r", "s", timeout=0.5)
        self.assertEqual(res["end_reason"], "timeout")


class SystemdLauncherTests(Env):
    def test_systemd_launcher_uses_unit_and_pending(self):
        seen = []

        def run(argv, **k):
            seen.append(argv)
            return subprocess.CompletedProcess(argv, 0, "", "")
        rep = dp.dispatch(self.c, self.paths, "/cfg", reads(it(1, "owner:a", "status:ready")), NOW,
                          launcher="systemd", no_lease=True, run=run, proc_root=self.fake_proc)
        self.assertEqual(seen, [["systemctl", "start", "--no-block", "arh-role@a.service"]])
        self.assertTrue(os.path.exists(os.path.join(self.paths.state, "roles", "a.pending")))
        self.assertTrue(rep["launched"][0]["started"])


if __name__ == "__main__":
    unittest.main()
