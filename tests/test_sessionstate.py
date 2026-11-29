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
            extra_lines: list[str] = (), with_transcript: bool = True,
            proc_start: str | None = None) -> str:
        self.n += 1
        sid = f"00000000-0000-0000-0000-{self.n:012d}"
        reg = {"pid": os.getpid() if pid is None else pid, "sessionId": sid, "cwd": CWD,
               "name": name, "status": status,
               "statusUpdatedAt": int(ss.parse_ts(status_ts) * 1000), "version": "0.0.0"}
        if proc_start is not None:
            reg["procStart"] = proc_start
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
        self.assertEqual(r.to_dict()["last_active"], "2026-01-10T11:00:00Z")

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


class ReviewCasesTests(unittest.TestCase):
    """C の判定（PR #8、42c4985）の表の各行と、それに対応する規則。"""

    def setUp(self):
        self.h = Home()

    def tearDown(self):
        self.h.tmp.cleanup()

    def test_rate_limited_then_process_died_needs_attention(self):
        self.h.add("[A]", [ok("2026-01-10T08:00:00Z"), rate_limit("2026-01-10T09:00:00Z", NOW - 60)],
                   pid=dead_pid())
        r = self.h.one()
        self.assertEqual(r.state, ss.UNKNOWN)
        self.assertTrue(r.needs_attention)
        self.assertIn("利用枠の誤り", r.reason)

    def test_busy_then_process_died_needs_attention(self):
        self.h.add("[A]", [ok("2026-01-10T08:00:00Z"), user("2026-01-10T11:00:00Z")],
                   status="busy", pid=dead_pid())
        r = self.h.one()
        self.assertTrue(r.needs_attention)
        self.assertIn("応答の途中", r.reason)

    def test_expected_role_without_registry_needs_attention(self):
        self.assertTrue(self.h.one("b").needs_attention)

    def test_idle_trailing_user_attention_depends_on_age(self):
        self.h.add("[A]", [ok("2026-01-10T08:00:00Z"), user("2026-01-10T09:00:00Z")])
        self.h.add("[B]", [ok("2026-01-10T08:00:00Z"), user("2026-01-10T11:50:00Z")])
        res, _ = self.h.detect(["a", "b"])
        self.assertEqual([r.needs_attention for r in res], [True, False])

    def test_busy_without_updates_for_long_needs_attention(self):
        self.h.add("[A]", [ok("2026-01-09T12:00:00Z"), user("2026-01-09T12:00:01Z")],
                   status="busy", status_ts="2026-01-09T12:00:00Z")
        r = self.h.one()
        self.assertEqual(r.state, ss.RUNNING)
        self.assertTrue(r.needs_attention)

    def test_rate_limit_without_reset_attention_depends_on_age(self):
        self.h.add("[A]", [ok("2026-01-09T11:00:00Z"), rate_limit("2026-01-09T12:00:00Z", None)])
        self.h.add("[B]", [ok("2026-01-10T11:00:00Z"), rate_limit("2026-01-10T11:50:00Z", None)])
        res, _ = self.h.detect(["a", "b"])
        self.assertEqual([r.needs_attention for r in res], [True, False])

    def test_reset_in_milliseconds_is_treated_as_missing_and_others_survive(self):
        self.h.add("[A]", [ok("2026-01-10T08:00:00Z"), rate_limit("2026-01-10T11:50:00Z", NOW * 1000)])
        self.h.add("[B]", [ok("2026-01-10T08:00:00Z")])
        res, _ = self.h.detect(["a", "b"])
        self.assertEqual(res[0].state, ss.RATE_LIMITED)
        self.assertIsNone(res[0].resets_at)
        self.assertTrue(any("範囲外" in e for e in res[0].evidence))
        self.assertEqual(res[1].state, ss.IDLE)
        doc = json.dumps([r.to_dict() for r in res])  # 出力の変換でも落ちない
        self.assertIn("rate_limited", doc)

    def test_busy_exception_needs_new_record_or_recent_update(self):
        recs = [ok("2026-01-10T08:00:00Z"), rate_limit("2026-01-10T08:30:00Z", NOW - 3600)]
        # 登録の更新が誤りの後でも、古く（stale 超え）、誤りの後の記録も無い → 停止のまま
        self.h.add("[A]", recs, status="busy", status_ts="2026-01-10T09:00:00Z")
        # 誤りの後に user の記録がある → 再開済み
        self.h.add("[B]", recs + [user("2026-01-10T09:00:01Z")], status="busy", status_ts="2026-01-10T09:00:00Z")
        res, _ = self.h.detect(["a", "b"])
        self.assertEqual([r.state for r in res], [ss.RATE_LIMITED, ss.RUNNING])

    def test_pid_reuse_detected_by_start_time(self):
        mine = ss._proc_starttime(os.getpid())
        if mine is None:
            self.skipTest("/proc が無い")
        self.h.add("[A]", [ok("2026-01-10T08:00:00Z")], proc_start=mine)
        self.h.add("[B]", [ok("2026-01-10T08:00:00Z")], proc_start=str(int(mine) + 1))
        res, _ = self.h.detect(["a", "b"])
        self.assertEqual(res[0].state, ss.IDLE)
        self.assertEqual(res[1].state, ss.UNKNOWN)
        self.assertIn("プロセスが無い", res[1].reason)

    def test_internal_error_isolated_to_one_role(self):
        self.h.add("[A]", [ok("2026-01-10T08:00:00Z")])
        self.h.add("[B]", [ok("2026-01-10T08:00:00Z")])
        orig = ss.classify

        def boom(role, *a, **k):
            if role == "a":
                raise RuntimeError("x")
            return orig(role, *a, **k)
        ss.classify = boom
        try:
            res, _ = self.h.detect(["a", "b"])
        finally:
            ss.classify = orig
        self.assertEqual((res[0].state, res[0].needs_attention), (ss.UNKNOWN, True))
        self.assertEqual(res[1].state, ss.IDLE)


class QaCasesTests(unittest.TestCase):
    """E の判定（PR #8、c86c1b3）の Major 1〜3・Minor 1〜2。"""

    def setUp(self):
        self.h = Home()

    def tearDown(self):
        self.h.tmp.cleanup()

    def cli(self, *args, home=None):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = main(["sessions", "--claude-home", home or self.h.root, "--now", "2026-01-10T12:00:00Z", *args])
        return code, buf.getvalue()

    def test_empty_or_missing_home_is_attention(self):
        code, out = self.cli()                       # 空の登録の場所
        self.assertEqual(code, 3)
        self.assertTrue(json.loads(out)["detector_problems"])
        code, out = self.cli(home=os.path.join(self.h.root, "nope"))
        self.assertEqual(code, 3)
        self.assertIn("登録の場所が無い", out)

    def test_broken_registry_is_attention(self):
        self.h.add("[C]", [ok("2026-01-10T08:00:00Z")])
        with open(os.path.join(self.h.root, "sessions", "999.json"), "w") as f:
            f.write("{")
        code, out = self.cli()
        self.assertEqual(code, 3)
        self.assertNotIn("999", out)                 # 壊れた登録のファイルの名前（pid）も出さない

    def test_missing_pid_is_unknown_attention(self):
        sid = self.h.add("[C]", [ok("2026-01-10T08:00:00Z")])
        path = os.path.join(self.h.root, "sessions", "1.json")
        with open(path) as f:
            d = json.load(f)
        del d["pid"]
        with open(path, "w") as f:
            json.dump(d, f)
        r = self.h.one("c")
        self.assertEqual((r.state, r.needs_attention), (ss.UNKNOWN, True))

    def test_unmatched_names_without_roles_is_attention(self):
        self.h.add("unnamed session", [ok("2026-01-10T08:00:00Z")])
        code, out = self.cli()
        self.assertEqual(code, 3)
        self.assertIn("指定なし", json.loads(out)["expected_roles"])

    def test_no_pid_or_session_id_anywhere_in_default_output(self):
        sid = self.h.add("[C]", [ok("2026-01-10T08:00:00Z"), rate_limit("2026-01-10T09:00:00Z", NOW - 1)])
        self.h.add("[D]", [ok("2026-01-10T08:00:00Z")], pid=dead_pid())
        code, out = self.cli()
        for secret in (sid, str(os.getpid()), "1.json", "2.json"):
            self.assertNotIn(secret, out)

    def test_free_strings_are_not_copied(self):
        leak = "someone" + "@" + "example.org " + "/" + "home" + "/someone/secret"   # 実行時に組み立てる
        rec = rate_limit("2026-01-10T09:00:00Z", NOW - 1)
        rec.update({"error": "rate_limit", "apiError": leak, "apiErrorStatus": leak})
        bad = api_error("2026-01-10T09:00:00Z")
        bad["error"] = leak
        self.h.add("[C]", [ok("2026-01-10T08:00:00Z", model=leak), rec])
        self.h.add("[D]", [ok("2026-01-10T08:00:00Z"), bad])
        self.h.add("[E]", [ok(leak)], status="busy")  # 時刻の欄に自由な文字列
        path = os.path.join(self.h.root, "sessions", "1.json")
        with open(path) as f:
            d = json.load(f)
        d["version"] = leak
        with open(path, "w") as f:
            json.dump(d, f)
        code, out = self.cli("--roles", "c,d,e")
        self.assertNotIn("someone", out)
        self.assertIn(ss.UNKNOWN_VALUE, out)

    def test_busy_without_timestamp_is_attention(self):
        rec = ok("2026-01-10T08:00:00Z")
        del rec["timestamp"]
        self.h.add("[A]", [rec], status="busy")
        r = self.h.one()
        self.assertEqual((r.state, r.needs_attention), (ss.RUNNING, True))

    def test_existing_output_file_is_tightened_to_0600(self):
        self.h.add("[C]", [ok("2026-01-10T08:00:00Z")])
        out = os.path.join(self.h.root, "out.json")
        with open(out, "w") as f:
            f.write("old")
        os.chmod(out, 0o644)
        self.cli("--output", out, "--include-ids")
        self.assertEqual(stat.S_IMODE(os.stat(out).st_mode), 0o600)


class FollowupTests(unittest.TestCase):
    """PR #8 の C の軽微 1・E の Minor 1〜3。"""

    def setUp(self):
        self.h = Home()

    def tearDown(self):
        self.h.tmp.cleanup()

    def test_busy_after_rate_limit_with_stale_records_needs_attention(self):
        # 利用枠の誤りの後に user の記録があり、busy のまま 24 時間進まない
        self.h.add("[A]", [ok("2026-01-09T08:00:00Z"), rate_limit("2026-01-09T09:00:00Z", NOW - 80000),
                           user("2026-01-09T09:30:00Z")], status="busy", status_ts="2026-01-09T09:30:00Z")
        r = self.h.one()
        self.assertEqual((r.state, r.needs_attention), (ss.RUNNING, True))

    def test_busy_after_rate_limit_recent_is_fine(self):
        self.h.add("[A]", [ok("2026-01-10T08:00:00Z"), rate_limit("2026-01-10T09:00:00Z", NOW - 3600),
                           user("2026-01-10T11:50:00Z")], status="busy", status_ts="2026-01-10T11:50:00Z")
        r = self.h.one()
        self.assertEqual((r.state, r.needs_attention), (ss.RUNNING, False))

    def test_free_text_in_timestamp_fields_is_not_copied(self):
        leak = "free " + "text" + " in timestamp"
        rec = rate_limit(leak, NOW - 1)
        self.h.add("[A]", [ok("2026-01-10T08:00:00Z"), rec])
        self.h.add("[B]", [ok("2026-01-10T08:00:00Z"), api_error(leak)])
        self.h.add("[C]", [ok("2026-01-10T08:00:00Z"), user(leak)], pid=dead_pid())
        res, _ = self.h.detect(["a", "b", "c"])
        out = json.dumps([r.to_dict() for r in res], ensure_ascii=False)
        self.assertNotIn(leak, out)
        self.assertIn(ss.UNKNOWN_VALUE, out)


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

    def test_missing_expected_role_exit_3(self):
        self.h.add("[C]", [ok("2026-01-10T08:00:00Z")])
        self.assertEqual(self.run_cli("--roles", "c,b")[0], 3)

    def test_bad_stale_is_usage_error(self):
        self.assertEqual(self.run_cli("--stale", "soon")[0], 2)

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
