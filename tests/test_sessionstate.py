"""arh.sessionstate の単体の試験（合成のデータだけ。実際の記録を使わない）。

  python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import io
import json
import os
import stat
import tempfile
import unittest
from contextlib import redirect_stdout

from arh import sessionstate as ss
from arh.__main__ import main

NOW = ss.parse_ts("2026-01-10T12:00:00Z")
CWD = "/work/example"


def dead_pid() -> int:
    pid = 4_000_000
    while ss.pid_alive(pid) is not False:
        pid += 1
    return pid


def ok(ts: str, model: str = "model-x", stop: str = "end_turn", **kw) -> dict:
    d = {"type": "assistant", "timestamp": ts,
         "message": {"model": model, "stop_reason": stop, "content": [{"type": "text", "text": "…"}]}}
    d.update(kw)
    return d


def user(ts: str, **kw) -> dict:
    d = {"type": "user", "timestamp": ts, "message": {"role": "user", "content": "…"}}
    d.update(kw)
    return d


def rate_limit(ts: str, resets: float | None, **kw) -> dict:
    d = {"type": "assistant", "timestamp": ts, "isApiErrorMessage": True, "error": "rate_limit",
         "apiError": "usage_limit_reached", "apiErrorStatus": 429, "apiErrorType": "rate_limit_error",
         "message": {"model": "<synthetic>", "content": [{"type": "text", "text": "limit"}]}}
    if resets is not None:
        d["apiErrorParams"] = {"rate_limit_info": {"status": "rejected", "resetsAt": resets}}
    d.update(kw)
    return d


def api_error(ts: str) -> dict:
    return {"type": "assistant", "timestamp": ts, "isApiErrorMessage": True, "error": "server_error",
            "apiErrorStatus": 500, "message": {"model": "<synthetic>", "content": []}}


class Home:
    """合成の claude_home。"""

    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        os.makedirs(os.path.join(self.root, "sessions"))
        self.n = 0

    def add(self, name: str, records: list[dict] | None, status: str = "idle",
            status_ts: str = "2026-01-10T11:00:00Z", pid: int | None = None,
            extra_lines: list[str] = (), with_transcript: bool = True) -> str:
        self.n += 1
        sid = f"00000000-0000-0000-0000-{self.n:012d}"
        reg = {"pid": os.getpid() if pid is None else pid, "sessionId": sid, "cwd": CWD,
               "name": name, "status": status,
               "statusUpdatedAt": int(ss.parse_ts(status_ts) * 1000), "version": "0.0.0"}
        with open(os.path.join(self.root, "sessions", f"{self.n}.json"), "w") as f:
            json.dump(reg, f)
        if with_transcript and records is not None:
            d = os.path.join(self.root, "projects", "-work-example")
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, sid + ".jsonl"), "w") as f:
                f.write(json.dumps({"type": "custom-title", "title": "x"}) + "\n")
                for r in records:
                    f.write(json.dumps(r) + "\n")
                for line in extra_lines:
                    f.write(line)
        return sid

    def detect(self, roles=None, **kw):
        return ss.detect(self.root, NOW, roles, **kw)

    def one(self, role="a"):
        res, _ = self.detect([role])
        return res[0]


class ClassifyTests(unittest.TestCase):
    def setUp(self):
        self.h = Home()

    def tearDown(self):
        self.h.tmp.cleanup()

    def test_idle_normal(self):
        self.h.add("[A実装]", [user("2026-01-10T10:00:00Z"), ok("2026-01-10T10:01:00Z", "model-a")])
        r = self.h.one()
        self.assertEqual(r.state, ss.IDLE)
        self.assertEqual(r.last_model, "model-a")
        self.assertFalse(r.needs_attention)

    def test_rate_limited_before_reset(self):
        resets = NOW + 600
        self.h.add("[A]", [ok("2026-01-10T10:00:00Z"), user("2026-01-10T11:50:00Z"),
                           rate_limit("2026-01-10T11:50:01Z", resets)])
        r = self.h.one()
        self.assertEqual(r.state, ss.RATE_LIMITED)
        self.assertEqual(r.resets_at, resets)
        self.assertIs(r.reset_passed, False)
        self.assertFalse(r.needs_attention)

    def test_rate_limited_after_reset_is_attention_and_first_error_is_stop_time(self):
        resets = NOW - 3600
        self.h.add("[A]", [ok("2026-01-10T08:00:00Z"),
                           user("2026-01-10T09:00:00Z"), rate_limit("2026-01-10T09:00:01Z", resets),
                           user("2026-01-10T09:30:00Z"), rate_limit("2026-01-10T09:30:01Z", resets)])
        r = self.h.one()
        self.assertEqual(r.state, ss.RATE_LIMITED)
        self.assertIs(r.reset_passed, True)
        self.assertTrue(r.needs_attention)
        self.assertEqual(ss._iso(r.stopped_at), "2026-01-10T09:00:01Z")

    def test_rate_limited_without_reset_time(self):
        self.h.add("[A]", [ok("2026-01-10T08:00:00Z"), rate_limit("2026-01-10T09:00:01Z", None)])
        r = self.h.one()
        self.assertEqual(r.state, ss.RATE_LIMITED)
        self.assertIsNone(r.reset_passed)
        self.assertIsNone(r.resets_at)

    def test_quota_limits_field_is_used_when_params_missing(self):
        rec = rate_limit("2026-01-10T09:00:01Z", None, quotaLimits={"resetsAt": NOW + 5})
        self.h.add("[A]", [ok("2026-01-10T08:00:00Z"), rec])
        self.assertEqual(self.h.one().resets_at, NOW + 5)

    def test_busy_after_rate_limit_is_running(self):
        self.h.add("[A]", [ok("2026-01-10T08:00:00Z"), rate_limit("2026-01-10T09:00:01Z", NOW - 60)],
                   status="busy", status_ts="2026-01-10T11:59:00Z")
        self.assertEqual(self.h.one().state, ss.RUNNING)

    def test_busy_before_rate_limit_stays_limited(self):
        # 登録の更新が誤りより前なら、busy でも停止と見る（busy のまま止まった場合）
        self.h.add("[A]", [ok("2026-01-10T08:00:00Z"), rate_limit("2026-01-10T09:00:01Z", NOW - 60)],
                   status="busy", status_ts="2026-01-10T09:00:00Z")
        self.assertEqual(self.h.one().state, ss.RATE_LIMITED)

    def test_other_api_error_is_failed(self):
        self.h.add("[A]", [ok("2026-01-10T08:00:00Z"), api_error("2026-01-10T09:00:00Z")])
        r = self.h.one()
        self.assertEqual(r.state, ss.FAILED)
        self.assertTrue(r.needs_attention)

    def test_busy_normal_is_running(self):
        self.h.add("[A]", [ok("2026-01-10T08:00:00Z"), user("2026-01-10T11:59:00Z")], status="busy")
        self.assertEqual(self.h.one().state, ss.RUNNING)

    def test_idle_with_trailing_user_is_unknown(self):
        self.h.add("[A]", [ok("2026-01-10T08:00:00Z"), user("2026-01-10T09:00:00Z")])
        self.assertEqual(self.h.one().state, ss.UNKNOWN)

    def test_unknown_status_is_unknown(self):
        self.h.add("[A]", [ok("2026-01-10T08:00:00Z")], status="weird")
        self.assertEqual(self.h.one().state, ss.UNKNOWN)

    def test_missing_registry_is_unknown(self):
        r = self.h.one("b")
        self.assertEqual(r.state, ss.UNKNOWN)
        self.assertIn("登録が無い", r.reason)

    def test_dead_process_is_unknown(self):
        self.h.add("[A]", [ok("2026-01-10T08:00:00Z")], pid=dead_pid())
        r = self.h.one()
        self.assertEqual(r.state, ss.UNKNOWN)
        self.assertIn("プロセスが無い", r.reason)

    def test_missing_transcript_is_unknown(self):
        self.h.add("[A]", [ok("2026-01-10T08:00:00Z")], with_transcript=False)
        self.assertEqual(self.h.one().state, ss.UNKNOWN)

    def test_empty_transcript_is_unknown(self):
        self.h.add("[A]", [])
        self.assertEqual(self.h.one().state, ss.UNKNOWN)

    def test_truncated_and_garbage_lines_are_ignored(self):
        self.h.add("[A]", [ok("2026-01-10T08:00:00Z")], extra_lines=["not json\n", '{"type": "assist'])
        self.assertEqual(self.h.one().state, ss.IDLE)

    def test_sidechain_rate_limit_does_not_mark_main(self):
        self.h.add("[A]", [ok("2026-01-10T08:00:00Z"),
                           rate_limit("2026-01-10T09:00:00Z", NOW + 60, isSidechain=True)])
        self.assertEqual(self.h.one().state, ss.IDLE)

    def test_success_after_rate_limit_is_idle(self):
        self.h.add("[A]", [rate_limit("2026-01-10T07:00:00Z", NOW - 9000), ok("2026-01-10T08:00:00Z")])
        self.assertEqual(self.h.one().state, ss.IDLE)

    def test_duplicate_live_sessions_flagged(self):
        self.h.add("[A]", [ok("2026-01-10T08:00:00Z")], status_ts="2026-01-10T08:00:00Z")
        self.h.add("[A2]", [ok("2026-01-10T09:00:00Z", "model-new")], status_ts="2026-01-10T09:00:00Z")
        r = self.h.one()
        self.assertEqual(r.duplicates, 1)
        self.assertTrue(r.needs_attention)
        self.assertEqual(r.last_model, "model-new")  # 新しい方を代表にする

    def test_dead_duplicate_not_counted(self):
        self.h.add("[A]", [ok("2026-01-10T08:00:00Z")], pid=dead_pid())
        self.h.add("[A]", [ok("2026-01-10T09:00:00Z")])
        r = self.h.one()
        self.assertEqual((r.duplicates, r.state), (0, ss.IDLE))

    def test_malformed_registry_reported_and_others_work(self):
        with open(os.path.join(self.h.root, "sessions", "bad.json"), "w") as f:
            f.write("{")
        self.h.add("[A]", [ok("2026-01-10T08:00:00Z")])
        res, errors = self.h.detect(["a"])
        self.assertEqual(res[0].state, ss.IDLE)
        self.assertEqual(len(errors), 1)

    def test_explicit_map(self):
        self.h.add("custom name", [ok("2026-01-10T08:00:00Z")])
        res, _ = self.h.detect(["c"], explicit={"c": {"session_name": "custom name"}})
        self.assertEqual(res[0].state, ss.IDLE)

    def test_path_traversal_session_id_rejected(self):
        e = ss.RegistryEntry(1, "../../etc/passwd", "[A]", CWD, "idle", 0, None, "x")
        self.assertIsNone(ss.transcript_path(self.h.root, e))


class TailTests(unittest.TestCase):
    def test_tail_expands_until_ok_assistant(self):
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as f:
            f.write(json.dumps(ok("2026-01-10T08:00:00Z")) + "\n")
            for i in range(300):  # 正常の応答の後に、大きい誤りの記録を並べる
                f.write(json.dumps(rate_limit(f"2026-01-10T09:{i // 60:02d}:{i % 60:02d}Z", NOW,
                                              pad="x" * 200)) + "\n")
            path = f.name
        try:
            recs = ss.tail_turn_records(path, chunk=4096)
            self.assertTrue(any(ss._is_ok_assistant(r) for r in recs))
            capped = ss.tail_turn_records(path, max_bytes=4096, chunk=4096)
            self.assertFalse(any(ss._is_ok_assistant(r) for r in capped))
        finally:
            os.unlink(path)


class CliTests(unittest.TestCase):
    def setUp(self):
        self.h = Home()

    def tearDown(self):
        self.h.tmp.cleanup()

    def run_cli(self, *args):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = main(["sessions", "--claude-home", self.h.root, "--now", "2026-01-10T12:00:00Z", *args])
        return code, buf.getvalue()

    def test_ids_hidden_by_default_and_exit_code(self):
        sid = self.h.add("[C]", [ok("2026-01-10T08:00:00Z"), rate_limit("2026-01-10T09:00:00Z", NOW - 1)])
        code, out = self.run_cli()
        self.assertEqual(code, 3)
        self.assertNotIn(sid, out)
        doc = json.loads(out)
        self.assertEqual(doc["roles"][0]["state"], "rate_limited")
        code, out = self.run_cli("--include-ids")
        self.assertIn(sid, out)

    def test_exit_zero_when_nothing_needs_attention(self):
        self.h.add("[C]", [ok("2026-01-10T08:00:00Z")])
        self.assertEqual(self.run_cli()[0], 0)

    def test_output_file_mode_0600(self):
        self.h.add("[C]", [ok("2026-01-10T08:00:00Z")])
        out = os.path.join(self.h.root, "out.json")
        self.run_cli("--output", out)
        self.assertEqual(stat.S_IMODE(os.stat(out).st_mode), 0o600)

    def test_bad_now_is_usage_error(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(main(["sessions", "--claude-home", self.h.root, "--now", "x"]), 2)

    def test_read_only(self):
        self.h.add("[C]", [ok("2026-01-10T08:00:00Z")])
        before = {p: os.stat(os.path.join(d, p)).st_mtime_ns
                  for d, _, fs in os.walk(self.h.root) for p in fs}
        self.run_cli()
        after = {p: os.stat(os.path.join(d, p)).st_mtime_ns
                 for d, _, fs in os.walk(self.h.root) for p in fs}
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
