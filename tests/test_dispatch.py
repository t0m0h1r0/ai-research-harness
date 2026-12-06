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
tools = ["Read", "Edit"] + (["ScheduleWakeup"] if mode == "tools" else [])
mcp = [{{"name": "claude-code-remote"}}] if mode == "mcp" else []
if mode == "hang":
    time.sleep(float(os.environ.get("FAKE_SLEEP", "1")))
print(json.dumps({{"type": "system", "subtype": "init", "model": model, "tools": tools, "mcp_servers": mcp,
                  "session_id": "fake-session"}}), flush=True)
if mode == "sleep":
    time.sleep(float(os.environ.get("FAKE_SLEEP", "1")))
if mode == "limit":
    print(json.dumps({{"type": "rate_limit_event", "rate_limit_info": {{"status": "rejected", "resetsAt": 1768050000}}}}))
    print(json.dumps({{"type": "result", "is_error": True, "modelUsage": {{}}}}))
    sys.exit(1)
if mode == "limit-noreset":
    print(json.dumps({{"type": "rate_limit_event", "rate_limit_info": {{"status": "rejected"}}}}))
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


def make_locks(paths, roles):
    os.makedirs(paths.lock(""), exist_ok=True)
    for name in ["dispatch", "gpu"] + [f"role-{r}" for r in roles]:
        open(paths.lock(name), "a").close()


from tests_helpers_token import fake_token_file  # noqa: E402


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
        for r in self.c["roles"]:          # デプロイの直後の初期の記録
            dp.record_init(self.paths, r, NOW)
        make_locks(self.paths, self.c["roles"])   # 鍵のファイルはデプロイが作る（判定は作らない）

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


class ShadowNoteAndRunsTests(Env):
    """K4-1（harness #20）：役割の追加の指示（prompt_note）と、起動ごとの結果の写し（runs/）。"""
    def test_prompt_note_is_appended_only_when_set(self):
        self.assertNotIn("追加の指示", dp.role_prompt(self.c, "c", "r"))
        self.c["roles"]["c"]["prompt_note"] = "GitHub に書かない。結果の文の先頭を【C 役割・影】にする。"
        p = dp.role_prompt(self.c, "c", "r")
        self.assertTrue(p.endswith("この役割の今の段の追加の指示（規約より先に守る）：GitHub に書かない。結果の文の先頭を【C 役割・影】にする。"))
        self.assertNotIn("追加の指示", dp.role_prompt(self.c, "a", "r"))
        self.c["roles"]["c"]["prompt_note"] = "影の指示。"
        self.run_dispatch(reads(it(2, "owner:c", "status:review")))
        argv = self.calls()[0]
        self.assertIn("影の指示。", argv[argv.index("-p") + 1])       # 判定の起動の文に届く

    def run_with(self, lines, inv="inv1", now=NOW):
        dp.record_start(self.paths, "c", inv, now)
        return dp.record_end(self.c, self.paths, "c", inv, lines, 0, False, now + 5)

    def test_each_run_is_kept_with_result_turns_usage_denials(self):
        m = self.c["roles"]["c"]["model"]
        lines = [json.dumps({"type": "system", "subtype": "init", "model": m, "tools": ["Read"], "mcp_servers": []}),
                 json.dumps({"type": "assistant", "message": {"model": m, "content": []}}),
                 json.dumps({"type": "result", "is_error": False, "result": "【C 役割・影】メモ", "num_turns": 3,
                             "usage": {"input_tokens": 10}, "modelUsage": {m: {}},
                             "permission_denials": [{"tool_name": "Bash", "tool_input": {"command": "gh api -X PUT x"}}]})]
        self.run_with(lines)
        d = self.paths.runs("c")
        names = os.listdir(d)
        self.assertEqual(len(names), 1)
        with open(os.path.join(d, names[0])) as f:
            doc = json.load(f)
        self.assertEqual((doc["result"], doc["num_turns"], doc["usage"], doc["end_reason"]),
                         ("【C 役割・影】メモ", 3, {"input_tokens": 10}, "completed"))
        self.assertEqual(doc["permission_denials"], [{"tool": "Bash", "command": "gh api -X PUT x"}])
        self.assertEqual(oct(os.stat(os.path.join(d, names[0])).st_mode & 0o777), "0o640")

    def test_runs_limits_permissions_and_names(self):
        # E の #154 の重要 1（R1〜R4）：場所の権限 0750、結果の文 20000 字・拒否の命令 500 字で切る、名前は無害化
        m = self.c["roles"]["c"]["model"]
        lines = [json.dumps({"type": "system", "subtype": "init", "model": m, "tools": ["Read"], "mcp_servers": []}),
                 json.dumps({"type": "assistant", "message": {"model": m, "content": []}}),
                 json.dumps({"type": "result", "is_error": False, "result": "あ" * 30000, "modelUsage": {m: {}},
                             "permission_denials": [{"tool_name": "Bash", "tool_input": {"command": "x" * 900}}]})]
        self.run_with(lines, inv="../../evil/x")
        d = self.paths.runs("c")
        self.assertEqual(oct(os.stat(d).st_mode & 0o777), "0o750")                        # R1
        names = os.listdir(d)
        self.assertEqual(len(names), 1)
        self.assertRegex(names[0], r"^[0-9TZ]+-[0-9A-Za-z]{1,16}\.json$")                 # R4：外に書かない
        self.assertFalse(os.path.exists(os.path.join(self.paths.state, "evil")))
        with open(os.path.join(d, names[0])) as f:
            doc = json.load(f)
        self.assertEqual(len(doc["result"]), 20000)                                         # R2
        self.assertEqual(len(doc["permission_denials"][0]["command"]), 500)                 # R3

    def test_odd_shapes_do_not_skip_the_session_save(self):
        # C の #154 の重要 1：写しの中で想定外の形（permission_denials が数、usage が文字など）でも、record_end は
        # 最後まで進み、会話の続きの ID を保存する
        m = self.c["roles"]["c"]["model"]
        lines = [json.dumps({"type": "system", "subtype": "init", "model": m, "tools": ["Read"], "mcp_servers": [],
                             "session_id": "s-odd"}),
                 json.dumps({"type": "assistant", "message": {"model": m, "content": []}}),
                 json.dumps({"type": "result", "is_error": False, "result": 5, "num_turns": "x", "usage": "u",
                             "modelUsage": {m: {}}, "permission_denials": 7, "session_id": "s-odd"})]
        with mock.patch.object(dp, "_save_run", side_effect=TypeError("x")):
            out = self.run_with(lines)
        self.assertEqual(out["end_reason"], "completed")
        self.assertEqual(dp.read_session(self.paths, "c"), "s-odd")
        self.run_with(lines, inv="inv9", now=NOW + 50)             # 本物の _save_run でも落ちない
        self.assertEqual(dp.read_session(self.paths, "c"), "s-odd")

    def test_runs_are_pruned_and_broken_output_still_recorded(self):
        with mock.patch.object(dp, "RUN_KEEP", 2):
            for k in range(3):
                self.run_with(["not json"], inv=f"inv{k}", now=NOW + 100 * k)
                os.unlink(self.paths.hold("c"))       # 読めない出力は保留になる：次の回のために運用者の戻し方で消す
        names = sorted(os.listdir(self.paths.runs("c")))
        self.assertEqual(len(names), 2)
        self.assertTrue(names[-1].endswith("inv2.json"))
        with open(os.path.join(self.paths.runs("c"), names[-1])) as f:
            doc = json.load(f)
        self.assertEqual((doc["result"], doc["end_reason"]), (None, "failed"))
class RoleSubsetTests(Env):
    """K4（harness #20）：deploy.roles で絞ると、判定は絞った役割だけを読み・起こす（ほかの役割の仕事があっても）。"""
    def test_only_subset_roles_are_judged_and_launched(self):
        from arh import config
        self.c["deploy"]["roles"] = ["c"]
        self.c = config.apply_role_subset(self.c)
        rep = self.run_dispatch(reads(it(1, "owner:a", "status:ready"), it(2, "owner:c", "status:review")))
        self.assertEqual([j["role"] for j in rep["judge"]], ["c"])
        self.assertEqual([x["role"] for x in rep["launched"]], ["c"])
        self.assertTrue(all(c[c.index("--model") + 1] == self.c["roles"]["c"]["model"] for c in self.calls()))


class AnomalyRewakeTests(Env):
    """同じラベルの不整合で、f を判定のたびに起こし直さない（#128 S3。記録の anomaly_signature を判定が書かなかった）。"""
    BAD = staticmethod(lambda n=7: it(n))          # 担当・状態のラベルが無い＝構造の不整合

    def f_launches(self, *rounds):
        out = []
        for k, items in enumerate(rounds):
            rep = self.run_dispatch(reads(*items), now=NOW + 3600 * (k + 1))
            out.append([x["role"] for x in rep["launched"]].count("f"))
        return out

    def test_same_anomaly_wakes_f_once(self):
        self.assertEqual(self.f_launches([self.BAD()], [self.BAD()], [self.BAD()]), [1, 0, 0])
        self.assertRegex(self.record("f")["anomaly_signature"], r"^[0-9a-f]{16}$")

    def test_new_anomaly_wakes_f_again(self):
        self.assertEqual(self.f_launches([self.BAD()], [self.BAD()], [self.BAD(), self.BAD(8)]), [1, 0, 1])

    def test_failed_run_does_not_mark_anomaly_handled(self):
        os.environ["FAKE_MODE"] = "fail"
        self.f_launches([self.BAD()])
        self.assertIsNone(self.record("f")["anomaly_signature"])     # 失敗：扱った印にしない
        self.assertEqual(self.record("f")["last_run"]["end_reason"], "failed")

    def test_systemd_pending_carries_anomaly_and_record_start_takes_it(self):
        # 試験用のホストの道（systemd の unit）：判定が pending に要約を書き、開始の段（record_start）が記録に写す
        rep = dp.dispatch(self.c, self.paths, "/cfg", reads(self.BAD()), NOW, launcher="systemd", no_lease=True,
                          run=systemctl({}), proc_root=self.fake_proc)
        self.assertEqual([x["role"] for x in rep["launched"]], ["f"])
        with open(self.paths.pending("f")) as fh:
            sig = json.load(fh)["anomaly_signature"]
        self.assertRegex(sig, r"^[0-9a-f]{16}$")
        dp.record_start(self.paths, "f", "inv", NOW + 1)
        self.assertEqual(self.record("f")["anomaly_signature"], sig)

    def test_other_work_in_between_keeps_the_mark(self):
        # E の #150 の重要 1（M10）：f に別の仕事が入って queue-changed で起きても、扱った印は落ちない
        work = it(3, "owner:f", "status:ready")
        self.assertEqual(self.f_launches([self.BAD()], [self.BAD(), work], [self.BAD(), work]), [1, 1, 0])

    def test_pending_signature_shape_is_checked(self):
        # E の #150 の重要 1（M3・M8・M9）：pending は判定の利用者の場所の物。形の違う値は記録に写さない（前の値のまま）
        self.f_launches([self.BAD()])
        mark = self.record("f")["anomaly_signature"]
        bad = ["a" * 15, "a" * 65, "A" * 16, "g" * 16, 12345, None, ["a" * 16]]
        good = ["b" * 16, "c" * 64]
        for k, v in enumerate(bad + good):
            dp.write_json(self.paths.pending("f"), {"reason": "x", "signature": "s", "at": dp.iso(NOW + k),
                                                    "anomaly_signature": v})
            dp.record_start(self.paths, "f", f"inv{k}", NOW + k)
            want = v if v in good else mark
            self.assertEqual(self.record("f")["anomaly_signature"], want, repr(v))
            dp.write_json(self.paths.role_record("f"), {**self.record("f"), "status": "ended",
                                                        "anomaly_signature": mark}, mode=0o644)

    def test_other_reason_first_does_not_mark(self):
        # f に仕事（owner:f）があり、理由が queue-changed の時は、不整合を扱った印にしない（起動の文に載らない）
        self.f_launches([it(3, "owner:f", "status:ready"), self.BAD()])
        self.assertIsNone(self.record("f")["anomaly_signature"])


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
        self.assertNotIn("--disable-slash-commands", argv)     # 既定は偽（#128 S2i）
        self.assertEqual(self.record("a")["last_run"]["end_reason"], "completed")

    def test_disable_slash_commands_from_profile(self):
        self.c["dispatch"]["disable_slash_commands"] = True     # resume-test の設定（#128 S2i）
        self.run_dispatch(reads(it(1, "owner:a", "status:ready")))
        argv = self.calls()[0]
        self.assertEqual(argv.count("--disable-slash-commands"), 1)
        self.assertIn("--strict-mcp-config", argv)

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

    def test_unknown_reported_once_then_every_12_hours(self):
        # 周期ごとに知らせを重ねない（E の判定 PR #51 の Minor 1：24 時間で 1 役割 238 件）
        times = []
        for k in range(288):                                         # 5 分ごとの 24 時間
            rep = self.run_dispatch(reads(ok=False), now=NOW + 300 * k)
            if any(n["role"] == "a" and "不明が" in n["problem"] for n in rep["notifications"]):
                times.append(k)
        self.assertEqual(times, [2, 2 + 12 * 12])                    # 3 回目と、その 12 時間後
        rep = self.run_dispatch(reads(ok=False), now=NOW + 300 * 288, dry_run=True)
        with open(self.paths.unknown_count("a")) as f:
            self.assertEqual(json.load(f)["n"], 288)                 # dry-run は数えない

    def test_unknown_reason_change_is_reported_again(self):
        for k in range(3):
            self.run_dispatch(reads(ok=False), now=NOW + 300 * k)       # 3 回目で知らせる
        dp.write_json(self.paths.hold("a"), {"problems": ["x"]})        # 原因が変わる（保留）
        rep = self.run_dispatch(reads(it(1, "owner:a", "status:ready")), now=NOW + 900)
        self.assertTrue(any(n["role"] == "a" and "不明が" in n["problem"] for n in rep["notifications"]))
        rep = self.run_dispatch(reads(it(1, "owner:a", "status:ready")), now=NOW + 1200)
        self.assertFalse(any(n["role"] == "a" and "不明が" in n["problem"] for n in rep["notifications"]))

    def test_alternating_causes_are_each_reported_once_per_12_hours(self):
        # 原因が周ごとに入れ替わっても、同じ原因は 12 時間に 1 回（E の判定 PR #58 の Minor 1：24 時間で 286 件だった）
        notes = 0
        for k in range(288):
            if k % 2:
                dp.write_json(self.paths.hold("a"), {"problems": ["x"]})
                rd = reads(it(1, "owner:a", "status:ready"))
            else:
                if os.path.exists(self.paths.hold("a")):
                    os.unlink(self.paths.hold("a"))
                rd = reads(ok=False)
            rep = self.run_dispatch(rd, now=NOW + 300 * k)
            notes += sum(n["role"] == "a" and "不明が" in n["problem"] for n in rep["notifications"])
        self.assertEqual(notes, 4)                                    # 2 つの原因 × （初回と 12 時間後）

    def test_cause_detail_distinguishes_session_unknowns(self):
        # 判定の種類が同じ session-unknown でも、保留と受け渡しは別の原因として知らせ直す（C の判定 PR #58 の軽微）
        dp.write_json(self.paths.unknown_count("a"), {"n": 5, "seen": {"session-unknown/handoff": NOW}})
        dp.write_json(self.paths.hold("a"), {"problems": ["x"]})
        rep = self.run_dispatch(reads(it(1, "owner:a", "status:ready")), now=NOW + 300)
        probs = [n["problem"] for n in rep["notifications"] if n["role"] == "a" and "不明が" in n["problem"]]
        self.assertEqual(len(probs), 1)
        self.assertIn("/hold", probs[0])

    def test_unknown_count_old_format_is_read(self):
        dp.write_json(self.paths.unknown_count("a"), 2)               # 前の版の形（回数だけ）
        rep = self.run_dispatch(reads(ok=False))
        self.assertTrue(any("不明が 3 回" in n["problem"] for n in rep["notifications"] if n["role"] == "a"))

    def test_lease_check_refuses_without_explicit_flag(self):
        rep = self.run_dispatch(reads(it(1, "owner:a", "status:ready")), no_lease=False)
        self.assertIn("refused", rep)
        self.assertEqual(self.calls(), [])

    def test_dry_run_launches_nothing_and_writes_nothing(self):
        rep = self.run_dispatch(reads(it(1, "owner:a", "status:ready")), dry_run=True)
        self.assertEqual(rep["launched"][0]["reason"], "dry-run")
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.record("a")["status"], "initial")
        self.assertFalse(os.path.exists(self.paths.notifications()))
        os.unlink(self.paths.lock("dispatch"))
        self.run_dispatch(reads(it(1, "owner:a", "status:ready")), dry_run=True)
        self.assertFalse(os.path.exists(self.paths.lock("dispatch")))   # 判定の鍵のファイルも作らない（#23 の段 11）
        before = sorted(os.path.join(d, f) for d, _, fs in os.walk(self.paths.state) for f in fs)
        self.run_dispatch(reads(it(1, "owner:a", "status:ready")), dry_run=True)
        self.assertEqual(sorted(os.path.join(d, f) for d, _, fs in os.walk(self.paths.state) for f in fs), before)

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
        held = False
        for _ in range(200):                    # 負荷の高い計算機でも 1 つ目が鍵を取るまで待つ（最大 10 秒）
            if dp.lock_held(self.paths.lock("role-a")):
                held = True
                break
            threading.Event().wait(0.05)
        if not held:
            t.join()
        self.assertTrue(held, f"1 つ目が鍵を取らなかった：{out.get('first')}")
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
        self.assertEqual((res["end_reason"], res["problems"]), ("timeout", []))
        os.environ["FAKE_MODE"] = "hang"                 # 何も出さずに時間切れ：モデルを確かめられない = 保留
        res = dp.role_run(self.c, "b", self.paths, "/cfg", "r", "s", timeout=0.5)
        self.assertEqual(res["end_reason"], "failed")
        self.assertTrue(os.path.exists(self.paths.hold("b")))


def systemctl(states, seen=None, start_rc=0):
    def run(argv, **k):
        if seen is not None:
            seen.append(argv)
        if argv[:2] == ["systemctl", "show"]:
            r = argv[-1][len("arh-role@"):-len(".service")]
            v = states.get(r, "inactive")
            if v is None:
                return subprocess.CompletedProcess(argv, 1, "", "")
            return subprocess.CompletedProcess(argv, 0, v + "\n", "")
        return subprocess.CompletedProcess(argv, start_rc, "", "")
    return run


class CReviewTests(Env):
    """C の判定（PR #30 の 16:42・16:57・17:32）の再現。"""

    def item_at(self, t):
        return q.Item("research", 1, "issue", frozenset({"owner:a", "status:ready"}), dp.iso(t))

    def test_rate_limit_not_relaunched_for_six_cycles_before_reset(self):
        for mode, reset in (("limit", 1768050000), ("limit-noreset", NOW + dp.RATE_LIMIT_FALLBACK)):
            with self.subTest(mode=mode):
                for r in self.c["roles"]:
                    os.unlink(self.paths.role_record(r))
                    dp.record_init(self.paths, r, NOW)
                if os.path.exists(self.log):
                    os.unlink(self.log)
                os.environ["FAKE_MODE"] = mode
                self.run_dispatch(reads(self.item_at(NOW - 60)))
                self.assertEqual(self.record("a")["last_run"]["end_reason"], "rate_limited")
                os.environ["FAKE_MODE"] = "ok"
                for k in range(1, 7):                       # 5 分ごと、Issue の更新の時刻が毎回変わる
                    t = NOW + 300 * k
                    rep = self.run_dispatch(reads(self.item_at(t - 30)), now=t)
                    a = next(j for j in rep["judge"] if j["role"] == "a")
                    self.assertEqual((a["wake"], a["reason_kind"]), (False, "rate-limited"), k)
                self.assertEqual(len(self.calls()), 1)      # 解除の前の 6 周で起動は 0 回
                rep = self.run_dispatch(reads(self.item_at(NOW - 60)), now=reset + 60)   # キューは利用枠の時と同じ
                a = next(j for j in rep["judge"] if j["role"] == "a")
                self.assertEqual((a["wake"], a["reason_kind"]), (True, "limit-lifted"))   # 解除の後に 1 回起こす
                self.assertEqual([x["role"] for x in rep["launched"]], ["a"])

    def test_held_role_lock_is_running_for_both_launchers(self):
        rd = reads(it(1, "owner:a", "status:ready"))
        with dp.try_lock(self.paths.lock("role-a")) as got:      # attach などが役割の鍵を持つ
            self.assertTrue(got)
            seen = []
            rep = dp.dispatch(self.c, self.paths, "/cfg", rd, NOW, launcher="systemd", no_lease=True,
                              run=systemctl({"a": "inactive"}, seen), proc_root=self.fake_proc)
            self.assertEqual(rep["launched"], [])
            self.assertEqual(next(j for j in rep["judge"] if j["role"] == "a")["reason_kind"], "running")
            self.assertFalse(any(x[1] == "start" for x in seen))
            rep = self.run_dispatch(rd)
            self.assertEqual(rep["launched"], [])
        self.assertEqual(self.calls(), [])

    def test_busy_body_leaves_record_and_hold_unchanged(self):
        # 判定と鍵の取得の間に attach が入った場合：本体は 75 で終わり、出力は空
        before = self.record("a")
        dp.record_start(self.paths, "a", "0123abcd", NOW)
        res = dp.record_end(self.c, self.paths, "a", "0123abcd", [], dp.LOCK_BUSY, False, NOW)
        self.assertFalse(res["started"])
        strip = lambda d: {k: v for k, v in d.items() if k not in ("busy_count", "busy_at")}   # 75 の回数と時刻は数える
        self.assertEqual(strip(self.record("a")), before)
        self.assertFalse(os.path.exists(self.paths.hold("a")))
        for _ in range(4):                                       # 何度あっても失敗の回数を使わない・保留にしない
            dp.record_start(self.paths, "a", "0123abcd", NOW)
            dp.record_end(self.c, self.paths, "a", "0123abcd", [], dp.LOCK_BUSY, False, NOW)
        self.assertEqual(strip(self.record("a")), before)
        self.assertFalse(os.path.exists(self.paths.hold("a")))
        dp.record_start(self.paths, "a", "0123abcd", NOW)        # 75 でも出力があれば通常の扱い（保留）
        res = dp.record_end(self.c, self.paths, "a", "0123abcd", ["x"], dp.LOCK_BUSY, False, NOW)
        self.assertTrue(res["started"])
        self.assertTrue(os.path.exists(self.paths.hold("a")))

    def test_missing_out_dir_is_unknown(self):
        import shutil
        shutil.rmtree(os.path.dirname(self.paths.stream("a")))
        rep = self.run_dispatch(reads(it(1, "owner:a", "status:ready")))
        self.assertEqual(rep["launched"], [])
        self.assertEqual(next(j for j in rep["judge"] if j["role"] == "a")["reason_kind"], "session-unknown")


class EReviewTests(Env):
    """E の判定（PR #30、669b91d）の注入の再現。"""
    M = "claude-opus-5-5"

    def init(self, model=None, **kw):
        d = {"type": "system", "subtype": "init", "model": model or self.M, "tools": ["Read"], "mcp_servers": []}
        d.update(kw)
        return json.dumps(d)

    def result(self, usage=None, err=False):
        return json.dumps({"type": "result", "is_error": err, "modelUsage": {self.M: {}} if usage is None else usage})

    def end(self, lines, code=0, r="a"):
        dp.record_start(self.paths, r, "0123abcd", NOW)
        res = dp.record_end(self.c, self.paths, r, "0123abcd", lines, code, False, NOW + 60)
        rec = self.record(r)
        return res, rec

    def test_unexpected_shapes_hold_instead_of_raising(self):
        cases = {
            "resetsAt がミリ秒": [self.init(), json.dumps({"type": "rate_limit_event", "rate_limit_info":
                                  {"status": "rejected", "resetsAt": 1768050000000}}), self.result(usage={}, err=True)],
            "違うモデルで message が文字列": [self.init(), json.dumps({"type": "assistant", "message": "x"}),
                                     self.result(usage={"claude-sonnet-5-5": {}})],
            "モデルが配列": [self.init(model=["claude-sonnet-5-5"]), self.result()],
            "modelUsage が配列": [self.init(), self.result(usage=["claude-sonnet-5-5"])],
            "tools の欄が無い": [json.dumps({"type": "system", "subtype": "init", "model": self.M}), self.result()],
            "禁止の Skill": [self.init(slash_commands=["/loop", "review"]), self.result()],
        }
        for name, lines in cases.items():
            with self.subTest(name):
                if os.path.exists(self.paths.hold("a")):
                    os.unlink(self.paths.hold("a"))
                res, rec = self.end(lines, code=1 if "ミリ秒" in name else 0)
                self.assertEqual(rec["status"], "ended", name)              # running のまま残さない
                if "ミリ秒" in name:
                    self.assertEqual(rec["last_run"]["end_reason"], "rate_limited")
                    self.assertIsNone(rec["last_run"]["resets_at"])       # 範囲の外の時刻は使わない
                else:
                    self.assertEqual(res["end_reason"], "failed", name)
                    self.assertTrue(os.path.exists(self.paths.hold("a")), name)

    def test_exception_in_check_is_hold_and_failure(self):
        with mock.patch.object(dp, "check_stream", side_effect=RuntimeError("x")):
            res, rec = self.end([self.init(), self.result()])
        self.assertEqual((res["end_reason"], rec["status"]), ("failed", "ended"))
        self.assertIn("例外", res["problems"][0])
        self.assertTrue(os.path.exists(self.paths.hold("a")))

    def test_past_reset_time_does_not_relaunch_every_cycle(self):
        # 報告された解除の時刻が既に過ぎている利用枠：E の再現は 5 分ごとの 24 周で 24 回の起動
        lines = [self.init(), json.dumps({"type": "rate_limit_event", "rate_limit_info":
                                          {"status": "rejected", "resetsAt": NOW - 600}}), self.result(usage={}, err=True)]
        self.end(lines, code=1)
        self.assertIsNone(self.record("a")["last_run"]["resets_at"])
        rd = reads(it(1, "owner:a", "status:ready"))
        launched = 0
        for k in range(1, 25):
            launched += len(self.run_dispatch(rd, now=NOW + 60 + 300 * k)["launched"])
        self.assertEqual(launched, 0)                   # 2 時間（< 5 時間の代わりの間隔）起こさない
        # 古い記録（解除の時刻が終わり以前）も判定の側で代わりの間隔にする
        rec = self.record("a")
        rec["last_run"]["resets_at"] = dp.iso(NOW - 600)
        dp.write_json(self.paths.role_record("a"), rec)
        st, sess = dp.build_state(self.paths, ["a"], now=NOW + 3600)
        self.assertEqual(sess["a"], {"state": "rate_limited", "reset_passed": False})

    def test_consecutive_rate_limits_stop_at_limit(self):
        lines = [self.init(), json.dumps({"type": "rate_limit_event", "rate_limit_info": {"status": "rejected"}}),
                 self.result(usage={}, err=True)]
        for k in range(1, dp.RATE_LIMIT_MAX):
            res, rec = self.end(lines, code=1)
            self.assertEqual((rec["last_run"]["end_reason"], rec["last_run"]["consecutive_rate_limits"]),
                             ("rate_limited", k))
            self.assertFalse(os.path.exists(self.paths.hold("a")))
        res, rec = self.end(lines, code=1)
        self.assertTrue(os.path.exists(self.paths.hold("a")))      # 上限で保留（不明の報告で F に届く）
        self.assertIn("利用枠で", res["problems"][0])

    def test_broken_record_of_one_role_does_not_stop_others(self):
        dp.write_json(self.paths.role_record("b"), {"status": "running", "started_at": "2026-01-10T11:00:00Z",
                                                    "last_run": {"consecutive_failures": "x"}})
        st, sess = dp.build_state(self.paths, sorted(self.c["roles"]), now=NOW)
        self.assertEqual(sess["b"], {"state": "unknown", "cause": "broken-record"})
        self.assertEqual(sess["a"], {"state": "idle"})
        rep = self.run_dispatch(reads(it(1, "owner:a", "status:ready")))
        self.assertEqual([x["role"] for x in rep["launched"]], ["a"])


class SymlinkTests(Env):
    """E の判定（PR #12 の Minor 1）：管理者の権限の段がリンクをたどって別の場所を書き換えない・読まない。"""

    def victim(self, text="大事な中身\n"):
        v = os.path.join(self.tmp.name, "victim")
        os.makedirs(v, exist_ok=True)
        f = os.path.join(v, "stream.jsonl")
        with open(f, "w") as fh:
            fh.write(text)
        os.chmod(v, 0o755)
        return v, f

    def test_pending_symlink_is_not_followed(self):
        v, secret = self.victim('{"reason": "秘密", "signature": "s"}')
        os.makedirs(os.path.dirname(self.paths.pending("a")), exist_ok=True)
        os.symlink(secret, self.paths.pending("a"))
        rec = dp.record_start(self.paths, "a", "0123abcd", NOW)
        self.assertEqual(rec["reason"], "manual")                  # リンク先を読まない
        self.assertFalse(os.path.lexists(self.paths.pending("a")))  # リンクそのものは消す
        with open(secret) as f:
            self.assertIn("秘密", f.read())                          # リンク先は残る

    def test_fresh_small_pending_is_read(self):
        # 対照：通常のファイルの小さい新しい依頼は読む（下の 3 つの試験が、古い依頼の経路で空に通らないことの確かめ）
        dp.write_json(self.paths.pending("a"), {"reason": "ok-work", "signature": "s", "at": dp.iso(NOW - 60)})
        self.assertEqual(dp.record_start(self.paths, "a", "0123abcd", NOW)["reason"], "ok-work")

    def test_oversized_pending_is_ignored(self):
        # 時刻は新しい（古い依頼として理由を捨てる経路に頼らず、大きさの上限そのものを確かめる。#26 の残りの洗い出し）
        dp.write_json(self.paths.pending("a"), {"reason": "x" * (dp.PENDING_MAX + 10), "signature": "s",
                                               "at": dp.iso(NOW - 60)})
        self.assertEqual(dp.record_start(self.paths, "a", "0123abcd", NOW)["reason"], "manual")

    def test_out_symlink_refuses_and_leaves_target(self):
        import shutil
        v, f = self.victim()
        out = os.path.dirname(self.paths.stream("a"))
        shutil.rmtree(out)
        os.symlink(v, out)
        with self.assertRaises(dp.RecordError):
            dp.record_start(self.paths, "a", "0123abcd", NOW)
        self.assertEqual(oct(os.stat(v).st_mode & 0o777), "0o755")   # リンク先の権限を変えない
        with open(f) as fh:
            self.assertEqual(fh.read(), "大事な中身\n")              # リンク先を空にしない
        self.assertEqual(self.record("a")["status"], "initial")

    def test_record_path_symlink_is_replaced_not_written_through(self):
        v, f = self.victim()
        os.unlink(self.paths.role_record("a"))
        os.symlink(f, self.paths.role_record("a"))
        dp.write_json(self.paths.role_record("a"), {"status": "initial"})
        self.assertFalse(os.path.islink(self.paths.role_record("a")))
        with open(f) as fh:
            self.assertEqual(fh.read(), "大事な中身\n")

    def test_long_held_lock_is_reported(self):
        rd = reads(it(1, "owner:a", "status:ready"))
        with dp.try_lock(self.paths.lock("role-b")) as got:      # ほかの役割が b の鍵を持ち続ける
            self.assertTrue(got)
            rep = self.run_dispatch(rd)
            self.assertFalse(any("鍵が" in n["problem"] for n in rep["notifications"]))
            rep = self.run_dispatch(rd, now=NOW + dp.LOCK_REPORT_AFTER + 3600)
            self.assertTrue(any(n["role"] == "b" and "鍵が 13 時間" in n["problem"] for n in rep["notifications"]))
        self.run_dispatch(rd, now=NOW + dp.LOCK_REPORT_AFTER + 7200)
        self.assertFalse(os.path.exists(self.paths.lock_since("b")))     # 放したら数え直す


class RemainderTests(Env):
    """PR #30 の残り（C の軽微、E の Minor 3 件。#26）。"""

    def test_long_lock_reported_once_then_every_12_hours(self):
        rd = reads(it(1, "owner:a", "status:ready"))
        n = lambda rep: sum("鍵が" in x["problem"] for x in rep["notifications"])
        with dp.try_lock(self.paths.lock("role-b")) as got:
            self.assertTrue(got)
            self.run_dispatch(rd)
            t0 = NOW + dp.LOCK_REPORT_AFTER + 60
            counts = [n(self.run_dispatch(rd, now=t0 + 300 * k)) for k in range(6)]   # 5 分ごとの 6 周
            self.assertEqual(counts, [1, 0, 0, 0, 0, 0])
            self.assertEqual(n(self.run_dispatch(rd, now=t0 + dp.LOCK_REPORT_AFTER)), 1)  # 12 時間後にまた 1 回

    def test_far_future_reset_time_is_not_used(self):
        far = NOW + 200 * 365 * 86400
        lines = [json.dumps({"type": "system", "subtype": "init", "model": "claude-opus-5-5", "tools": [],
                             "mcp_servers": []}),
                 json.dumps({"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": 9.9e9}}),
                 json.dumps({"type": "result", "is_error": True, "modelUsage": {}})]
        dp.record_start(self.paths, "a", "0123abcd", NOW)
        dp.record_end(self.c, self.paths, "a", "0123abcd", lines, 1, False, NOW)
        self.assertIsNone(self.record("a")["last_run"]["resets_at"])       # 7 日より先は使わない
        rec = self.record("a")                                              # 古い記録の遠い時刻も判定で使わない
        rec["last_run"]["resets_at"] = dp.iso(far)
        dp.write_json(self.paths.role_record("a"), rec)
        st, sess = dp.build_state(self.paths, ["a"], now=NOW + dp.RATE_LIMIT_FALLBACK + 60)
        self.assertEqual(sess["a"], {"state": "rate_limited", "reset_passed": True})

    def test_infinite_counts_do_not_stop_other_roles(self):
        dp.write_json(self.paths.role_record("b"), {"status": "running", "started_at": "2026-01-10T11:00:00Z",
                                                    "last_run": {"consecutive_failures": float("inf")}})
        st, sess = dp.build_state(self.paths, sorted(self.c["roles"]), now=NOW)
        self.assertEqual(sess["b"], {"state": "unknown", "cause": "broken-record"})
        self.assertEqual(sess["a"], {"state": "idle"})
        dp.write_json(self.paths.role_record("c"), {"status": "running", "invocation": "0123abcd",
                                                    "last_run": {"consecutive_failures": float("inf")}})
        res = dp.record_end(self.c, self.paths, "c", "0123abcd", [], 1, False, NOW)
        self.assertIn("前回の記録の回数を読めない", res["problems"])

    def test_pending_fifo_with_data_is_not_read(self):
        os.makedirs(os.path.dirname(self.paths.pending("a")), exist_ok=True)
        os.mkfifo(self.paths.pending("a"))
        w = os.open(self.paths.pending("a"), os.O_RDWR | os.O_NONBLOCK)     # 先にデータを入れておく
        self.addCleanup(os.close, w)
        os.write(w, ('{"reason": "fifo", "signature": "s", "at": "%s"}' % dp.iso(NOW - 60)).encode())   # 時刻は新しい
        self.assertEqual(dp.record_start(self.paths, "a", "0123abcd", NOW)["reason"], "manual")

    def test_oversized_pending_with_valid_prefix_is_not_read(self):
        os.makedirs(os.path.dirname(self.paths.pending("a")), exist_ok=True)
        with open(self.paths.pending("a"), "w") as f:            # 先頭は読める JSON、後ろは空白で埋めて大きく
            f.write('{"reason": "big", "signature": "s", "at": "%s"}' % dp.iso(NOW - 60) + " " * (dp.PENDING_MAX + 100))
        self.assertEqual(dp.record_start(self.paths, "a", "0123abcd", NOW)["reason"], "manual")

    def test_temp_name_symlink_is_not_followed(self):
        victim = os.path.join(self.tmp.name, "victim.txt")
        with open(victim, "w") as f:
            f.write("大事な中身\n")
        target = self.paths.role_record("a")
        with mock.patch.object(dp.os, "urandom", return_value=bytes(4)):
            os.symlink(victim, f"{target}.tmp-{os.getpid()}-{bytes(4).hex()}")
            with self.assertRaises(OSError):
                dp.write_json(target, {"status": "x"})
        with open(victim) as f:
            self.assertEqual(f.read(), "大事な中身\n")
class LockProbeTests(Env):
    """C・E の判定（PR #39）：/proc/locks に出ない保持も検出する（一瞬取って確かめる）。本体は鍵を待つ。"""

    def test_shell_fd_lock_is_seen_as_held(self):
        import shutil
        if not shutil.which("flock"):
            self.skipTest("flock の命令が無い")
        p = self.paths.lock("role-a")
        sh = subprocess.Popen(["bash", "-c", f"exec 9<{p}; flock -n 9 || exit 3; echo held; sleep 30"],
                              stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (sh.kill(), sh.wait()))
        self.assertEqual(sh.stdout.readline().strip(), "held")
        self.assertTrue(dp.lock_held(p))                       # シェルの記述子に残った保持も見える
        rep = self.run_dispatch(reads(it(1, "owner:a", "status:ready")))
        self.assertEqual(next(j for j in rep["judge"] if j["role"] == "a")["reason_kind"], "running")
        self.assertEqual(self.calls(), [])

    def test_body_waits_briefly_for_the_probe(self):
        p = self.paths.lock("role-a")
        done = threading.Event()

        def probe():                                            # 判定が確かめるために鍵を短く持つ
            with dp.try_lock(p) as got:
                self.assertTrue(got)
                done.set()
                threading.Event().wait(0.3)
        t = threading.Thread(target=probe)
        t.start()
        done.wait(5)
        rc = dp.role_body(self.c, "a", self.paths, "/cfg")      # 本体は待って取る（75 にならない）
        t.join()
        self.assertEqual(rc, 0)

    def test_busy_unknown_recovers_after_time_or_clear(self):
        for _ in range(dp.BUSY_REPORT_AFTER):                  # 一時の衝突で 75 が 3 回続いた
            dp.record_start(self.paths, "a", "0123abcd", NOW)
            dp.record_end(self.c, self.paths, "a", "0123abcd", [], dp.LOCK_BUSY, False, NOW)
        rd = reads(it(1, "owner:a", "status:ready"))
        rep = self.run_dispatch(rd, now=NOW + 60)
        self.assertEqual(next(j for j in rep["judge"] if j["role"] == "a")["reason_kind"], "session-unknown")
        rep = self.run_dispatch(rd, now=NOW + dp.BUSY_RETRY_AFTER + 60)   # 鍵が空いたまま時間がたてば起こす
        self.assertEqual([x["role"] for x in rep["launched"]], ["a"])
        self.assertNotIn("busy_count", self.record("a"))       # 通常の終わりで数え直す
        for _ in range(dp.BUSY_REPORT_AFTER):
            dp.record_start(self.paths, "a", "0123abcd", NOW)
            dp.record_end(self.c, self.paths, "a", "0123abcd", [], dp.LOCK_BUSY, False, NOW)
        with dp.try_lock(self.paths.lock("role-a")) as got:   # 鍵が使われている間は、時間がたっても動作中
            self.assertTrue(got)
            st, sess = dp.build_state(self.paths, ["a"], now=NOW + dp.BUSY_RETRY_AFTER + 60)
            self.assertEqual(sess["a"]["state"], "running")
        from arh import __main__ as m                          # 運用者の戻し方
        args = ["--profile", PROFILE, "--state", self.paths.state]
        self.assertEqual(m.main(["role-record", "clear-busy", "a", *args]), 0)
        self.assertNotIn("busy_count", self.record("a"))
        st, sess = dp.build_state(self.paths, ["a"], now=NOW + 60)
        self.assertEqual(sess["a"]["state"], "idle")

    def test_repeated_busy_exits_become_unknown(self):
        before = self.record("a")
        for k in range(dp.BUSY_REPORT_AFTER):
            dp.record_start(self.paths, "a", "0123abcd", NOW)
            dp.record_end(self.c, self.paths, "a", "0123abcd", [], dp.LOCK_BUSY, False, NOW)
            self.assertEqual(self.record("a")["busy_count"], k + 1)
        self.assertEqual({k: v for k, v in self.record("a").items() if k not in ("busy_count", "busy_at")}, before)
        st, sess = dp.build_state(self.paths, ["a"], now=NOW)
        self.assertEqual(sess["a"], {"state": "unknown", "cause": "busy"})       # 見えない保持がある：起こさない（3 周で報告）
        dp.record_start(self.paths, "a", "0123abcd", NOW)        # 通常の終わりで数え直す
        lines = [json.dumps({"type": "system", "subtype": "init", "model": "claude-opus-5-5", "tools": [],
                             "mcp_servers": []}),
                 json.dumps({"type": "assistant", "message": {"model": "claude-opus-5-5"}}),
                 json.dumps({"type": "result", "is_error": False, "modelUsage": {"claude-opus-5-5": {}}})]
        dp.record_end(self.c, self.paths, "a", "0123abcd", lines, 0, False, NOW)
        self.assertNotIn("busy_count", self.record("a"))


class LockFileTests(Env):
    """#37：判定・本体は鍵のファイルを作らない。無ければ止めて報告の形にする。"""

    def test_missing_dispatch_lock_refuses(self):
        os.unlink(self.paths.lock("dispatch"))
        rep = self.run_dispatch(reads(it(1, "owner:a", "status:ready")))
        self.assertIn("判定の鍵のファイルが無い", rep["refused"])
        self.assertFalse(os.path.exists(self.paths.lock("dispatch")))       # 作らない
        rep = self.run_dispatch(reads(it(1, "owner:a", "status:ready")), dry_run=True)
        self.assertNotIn("refused", rep)                                     # dry-run は判定だけ出す

    def test_missing_role_lock_is_unknown_and_reported(self):
        os.unlink(self.paths.lock("role-a"))
        for _ in range(3):
            rep = self.run_dispatch(reads(it(1, "owner:a", "status:ready")))
        self.assertEqual(rep["launched"], [])
        self.assertEqual(next(j for j in rep["judge"] if j["role"] == "a")["reason_kind"], "session-unknown")
        self.assertTrue(any(n["role"] == "a" and "不明が 3 回" in n["problem"] for n in rep["notifications"]))
        self.assertFalse(os.path.exists(self.paths.lock("role-a")))
        seen = []                                   # systemd の起動でも unit を起こさない（unit は止まっている）
        rep = dp.dispatch(self.c, self.paths, "/cfg", reads(it(1, "owner:a", "status:ready")), NOW,
                          launcher="systemd", no_lease=True, run=systemctl({"a": "inactive"}, seen),
                          proc_root=self.fake_proc)
        self.assertEqual(rep["launched"], [])
        self.assertFalse(any(x[1] == "start" for x in seen))
        self.assertEqual(dp.role_body(self.c, "a", self.paths, "/cfg"), 2)
        self.assertFalse(dp.role_run(self.c, "a", self.paths, "/cfg", "r", "s")["started"])
        self.assertEqual(self.calls(), [])


class SystemdLauncherTests(Env):
    def test_systemd_launcher_uses_unit_and_pending(self):
        seen = []
        rep = dp.dispatch(self.c, self.paths, "/cfg", reads(it(1, "owner:a", "status:ready")), NOW,
                          launcher="systemd", no_lease=True, run=systemctl({}, seen), proc_root=self.fake_proc)
        self.assertEqual([x for x in seen if x[1] == "start"], [["systemctl", "start", "--no-block", "arh-role@a.service"]])
        with open(self.paths.pending("a")) as f:
            pend = json.load(f)
        self.assertTrue(pend["reason"].startswith("queue-changed"))
        self.assertRegex(pend["signature"], r"^[0-9a-f]{16}$")
        self.assertEqual(pend["at"], dp.iso(NOW))
        # --no-block の終了 0 は「頼んだ」だけ：started と書かない（開始は次の判定で答え合わせ。#26）
        self.assertEqual(rep["launched"][0], {"role": "a", "requested": True, "attempt": 1, "via": "systemd"})
        with open(self.paths.launch("a")) as f:
            self.assertEqual(json.load(f), {"at": dp.iso(NOW), "attempts": 1, "reported": None})

    def cycle(self, k, states=None, start_rc=0, dry_run=False, step=300):
        seen = []
        rep = dp.dispatch(self.c, self.paths, "/cfg", reads(it(1, "owner:a", "status:ready")), NOW + step * k,
                          launcher="systemd", no_lease=True, dry_run=dry_run,
                          run=systemctl(states or {}, seen, start_rc=start_rc), proc_root=self.fake_proc)
        return rep, [x for x in seen if x[1] == "start"]

    def test_unobserved_start_three_times_becomes_unknown_and_reported_once(self):
        # unit が開始の段より前に失敗する（209 など）：開始の記録が書かれないまま頼み続けない（#26 の欠け 1）
        for k in range(3):
            rep, starts = self.cycle(k)
            self.assertEqual(len(starts), 1, k)
            self.assertEqual(rep["launched"][0]["attempt"], k + 1)
            if k:
                self.assertEqual(rep["handoff"], [{"role": "a", "requested_at": dp.iso(NOW + 300 * (k - 1)),
                                                   "attempts": k, "started": False}])
        rep, starts = self.cycle(3)
        self.assertEqual(starts, [])                                   # 4 回目は頼まない
        a = next(j for j in rep["judge"] if j["role"] == "a")
        self.assertIsNone(a["wake"])                                   # 不明
        probs = [n["problem"] for n in rep["notifications"] if n["role"] == "a"]
        self.assertTrue(any("開始の記録が書かれない" in p for p in probs), probs)
        rep, starts = self.cycle(4)
        self.assertEqual(starts, [])
        self.assertFalse(any("開始の記録が書かれない" in n["problem"] for n in rep["notifications"]))  # 知らせは 1 回
        # 最後に頼んでから HANDOFF_RETRY_AFTER の後に、もう一度だけ頼む
        k = 2 + dp.HANDOFF_RETRY_AFTER // 300
        rep, starts = self.cycle(k)
        self.assertEqual(len(starts), 1)
        self.assertEqual(rep["launched"][0]["attempt"], 4)
        rep, starts = self.cycle(k + 1)
        self.assertEqual(starts, [])
        # 頼み直しの後も答え合わせできなければ、受け渡しの知らせは出し直さない（E の判定 PR #51 の Minor 1）
        notes = 0
        for j in range(k + 2, k + 2 + 3 * 12):                       # さらに 3 時間（頼み直しを 2 回含む）
            rep, _ = self.cycle(j)
            notes += sum("開始の記録が書かれない" in n["problem"] for n in rep["notifications"])
        self.assertEqual(notes, 0)

    def test_start_in_the_same_second_confirms_handoff(self):
        self.cycle(0)
        dp.record_start(self.paths, "a", "ab", NOW)                  # 頼んだ時刻と同じ秒の開始（境界）
        rec = dp.read_record(self.paths, "a")[1]
        dp.write_json(self.paths.role_record("a"), {
            "status": "ended", "started_at": rec["started_at"], "reason": rec["reason"],
            "last_run": {"ended_at": dp.iso(NOW + 30), "end_reason": "completed", "signature": rec["signature"],
                         "consecutive_failures": 0, "consecutive_rate_limits": 0, "jobs_done_since": []}})
        rep, _ = self.cycle(1)
        self.assertTrue(rep["handoff"][0]["started"])

    def test_broken_time_in_launch_record_is_unknown(self):
        dp.write_json(self.paths.launch("a"), {"at": "not-a-time", "attempts": 1, "reported": None})
        rep, starts = self.cycle(0)
        self.assertEqual(starts, [])                                  # 回数は上限として扱う：不明
        self.assertIsNone(next(j for j in rep["judge"] if j["role"] == "a")["wake"])
        self.assertEqual(rep["handoff"][0]["attempts"], dp.HANDOFF_MAX)

    def test_late_start_keeps_signature_and_does_not_relaunch(self):
        # 開始が期限より遅れても、要約を残すので、同じ仕事を起動し直さない（E の判定 PR #51 の Minor 3）
        self.cycle(0)
        late = NOW + dp.pending_ttl(self.c) + 120
        dp.record_start(self.paths, "a", "ab", late, dp.pending_ttl(self.c))
        rec = dp.read_record(self.paths, "a")[1]
        self.assertTrue(rec["pending_stale"])
        self.assertEqual(rec["reason"], "manual")
        dp.write_json(self.paths.role_record("a"), {
            "status": "ended", "started_at": rec["started_at"], "reason": rec["reason"],
            "last_run": {"ended_at": dp.iso(late + 60), "end_reason": "completed", "signature": rec["signature"],
                         "consecutive_failures": 0, "consecutive_rate_limits": 0, "jobs_done_since": []}})
        rep, starts = self.cycle(4)                                   # 同じキュー
        self.assertEqual(starts, [])

    def test_unknown_notes_for_handoff_follow_once_then_12h_across_retries(self):
        # 受け渡しの不明：1 時間ごとの頼み直しの周で数え直さない（E の判定 PR #56 の Minor 1。24 時間で 24 件だった）
        times = []
        for k in range(288):
            rep, _ = self.cycle(k)
            if any(n["role"] == "a" and "不明が" in n["problem"] for n in rep["notifications"]):
                times.append(k)
        self.assertEqual(len(times), 2, times)                         # 不明の 3 回目と、その 12 時間後
        self.assertEqual(times[1] - times[0], 12 * 12)

    def test_empty_queue_drops_unconfirmed_handoff_only_after_an_hour(self):
        # 仕事が無いまま 1 時間たてば、答え合わせできない頼みの記録を消す（E の判定 PR #58 の Minor 2）。
        # 1 周だけ空の周では消さない（E の判定 PR #60 の Major 1）
        self.cycle(0)
        self.cycle(1)                                                  # attempt 2（まだ不明でない）

        def empty(t):
            seen = []
            dp.dispatch(self.c, self.paths, "/cfg", reads(), t, launcher="systemd", no_lease=True,
                        run=systemctl({}, seen), proc_root=self.fake_proc)
        empty(NOW + 600)
        self.assertTrue(os.path.exists(self.paths.launch("a")))       # 1 周だけ空：残す
        rep, _ = self.cycle(3)
        self.assertEqual(rep["launched"][0]["attempt"], 3)             # 数え続ける
        empty(NOW + 900 + dp.HANDOFF_RETRY_AFTER)                      # 最後の頼みから 1 時間、仕事が無い
        self.assertFalse(os.path.exists(self.paths.launch("a")))
        self.assertFalse(os.path.exists(self.paths.unknown_count("a")))

    def test_unit_that_never_starts_is_found_while_work_comes_and_goes(self):
        # 仕事が 2・3 周に 1 回空になっても、起動しない unit を 3 回で不明にして知らせる（E の判定 PR #60 の Major 1）
        for every in (2, 3):
            with self.subTest(every=every):
                for p in (self.paths.launch("a"), self.paths.unknown_count("a")):
                    if os.path.exists(p):
                        os.unlink(p)
                starts = notes = 0
                for k in range(288):
                    rd = reads() if k % every == every - 1 else reads(it(1, "owner:a", "status:ready"))
                    seen = []
                    rep = dp.dispatch(self.c, self.paths, "/cfg", rd, NOW + 300 * k, launcher="systemd",
                                      no_lease=True, run=systemctl({}, seen), proc_root=self.fake_proc)
                    starts += sum(1 for x in seen if x[1] == "start")
                    notes += sum("開始の記録が書かれない" in n["problem"] for n in rep["notifications"])
                self.assertLessEqual(starts, 30)                       # main と同じ程度（3 回 + 1 時間ごとの頼み直し）
                self.assertGreaterEqual(notes, 1)

    def test_systemctl_start_timeout_is_not_requested(self):
        # 戻らない systemctl start で判定が止まらない（#70 の 3）
        def slow(argv, **k):
            if argv[1] == "start":
                self.assertIsNotNone(k.get("timeout"))
                raise subprocess.TimeoutExpired(argv, k["timeout"])
            return systemctl({})(argv, **k)
        rep = dp.dispatch(self.c, self.paths, "/cfg", reads(it(1, "owner:a", "status:ready")), NOW, launcher="systemd",
                          no_lease=True, run=slow, proc_root=self.fake_proc)
        self.assertEqual(rep["launched"][0]["requested"], False)

    def test_failed_start_records_exit_and_cause_without_message(self):
        # 頼めなかった理由を、終了コードと決まった語で残す。標準エラーの文字列は報告に入れない（M5 の 4 回目、C の判定。R-OPS-5）
        for err, cause in (("Failed to start arh-role@a.service: Access denied\n", "access-denied"),
                           ("Failed to start arh-role@a.service: Interactive authentication required.\n", "auth-required"),
                           ("Failed to connect to bus: No such file or directory\n", "bus"),
                           ("Failed to connect to bus: Permission denied\n", "bus"),      # polkit の拒否と読まない
                           ("Failed to start arh-role@a.service: No such file or directory\n", "other"),
                           ("Unit arh-role@a.service not found.\n", "unit-not-found"),
                           ("something at host-x9 " + "/ho" + "me/someone\n", "other"), ("", "no-message")):   # 場所は実行時に組み立てる
            if os.path.exists(self.paths.launch("a")):
                os.unlink(self.paths.launch("a"))                      # 毎回 1 回目として頼む（3 回で不明にしない）
            def fail(argv, **k):
                if argv[1] == "start":
                    return subprocess.CompletedProcess(argv, 4, "", err)
                return systemctl({})(argv, **k)
            rep = dp.dispatch(self.c, self.paths, "/cfg", reads(it(1, "owner:a", "status:ready")), NOW,
                              launcher="systemd", no_lease=True, run=fail, proc_root=self.fake_proc)
            self.assertEqual(rep["launched"][0], {"role": "a", "requested": False, "attempt": rep["launched"][0]["attempt"],
                                                  "via": "systemd", "exit": 4, "cause": cause})
            if err:
                self.assertNotIn(err.strip()[-12:], json.dumps(rep, ensure_ascii=False))

    def test_start_timeout_and_exec_error_causes(self):
        for exc, cause in ((subprocess.TimeoutExpired(["systemctl"], 60), "timeout"), (OSError("x"), "exec-error")):
            if os.path.exists(self.paths.launch("a")):
                os.unlink(self.paths.launch("a"))
            def boom(argv, **k):
                if argv[1] == "start":
                    raise exc
                return systemctl({})(argv, **k)
            rep = dp.dispatch(self.c, self.paths, "/cfg", reads(it(1, "owner:a", "status:ready")), NOW,
                              launcher="systemd", no_lease=True, run=boom, proc_root=self.fake_proc)
            self.assertEqual(rep["launched"][0]["cause"], cause)
            self.assertIsNone(rep["launched"][0]["exit"])                 # 終了していないので終了コードは無い
            self.assertEqual(rep["launched"][0]["requested"], False)

    def test_failed_systemctl_start_is_counted(self):
        for k in range(3):
            rep, starts = self.cycle(k, start_rc=4)                    # polkit の拒否など
            self.assertEqual(rep["launched"][0]["requested"], False)
        rep, starts = self.cycle(3, start_rc=4)
        self.assertEqual(starts, [])

    def test_observed_start_clears_handoff(self):
        self.cycle(0)
        dp.record_start(self.paths, "a", "ab", NOW + 10)              # 開始の段が動いた
        rep, _ = self.cycle(1, states={"a": "active"})                 # 動作中：答え合わせはまだ（消さない）
        self.assertTrue(os.path.exists(self.paths.launch("a")))
        rec = self.record("a") if hasattr(self, "record") else dp.read_record(self.paths, "a")[1]
        dp.write_json(self.paths.role_record("a"), {
            "status": "ended", "started_at": rec["started_at"], "reason": rec["reason"],
            "last_run": {"ended_at": dp.iso(NOW + 400), "end_reason": "completed", "signature": rec["signature"],
                         "consecutive_failures": 0, "consecutive_rate_limits": 0, "jobs_done_since": []}})
        rep, _ = self.cycle(2)
        self.assertEqual(rep["handoff"], [{"role": "a", "requested_at": dp.iso(NOW), "attempts": 1, "started": True}])
        self.assertFalse(os.path.exists(self.paths.launch("a")))       # 答え合わせできた
        self.assertEqual(rep["launched"], [])                          # 仕事の要約が同じ：起こさない

    def test_busy_return_also_confirms_handoff(self):
        self.cycle(0)
        rec = dp.read_record(self.paths, "a")[1]
        dp.write_json(self.paths.role_record("a"), {**rec, "busy_count": 1, "busy_at": dp.iso(NOW + 5)})
        rep, _ = self.cycle(1)
        self.assertTrue(rep["handoff"][0]["started"])                  # 開始の段は動いた（本体が鍵を取れなかった）
        self.assertEqual(rep["launched"][0]["attempt"], 1)             # 数え直し

    def test_dry_run_does_not_touch_handoff(self):
        self.cycle(0)
        with open(self.paths.launch("a")) as f:
            before = f.read()
        rep, starts = self.cycle(1, dry_run=True)
        self.assertEqual(starts, [])
        self.assertEqual(rep["handoff"][0]["attempts"], 1)
        with open(self.paths.launch("a")) as f:
            self.assertEqual(f.read(), before)
        for k in (1, 2):                                              # 3 回で不明：知らせの印を dry-run は書かない
            self.cycle(k)
        with open(self.paths.launch("a")) as f:
            before = f.read()
        rep, _ = self.cycle(3, dry_run=True)
        self.assertTrue(any("開始の記録が書かれない" in n["problem"] for n in rep["notifications"]))
        with open(self.paths.launch("a")) as f:
            self.assertEqual(f.read(), before)
        dp.write_json(self.paths.role_record("a"), {**dp.read_record(self.paths, "a")[1],
                                                    "busy_count": 1, "busy_at": dp.iso(NOW + 900)})
        rep, _ = self.cycle(4, dry_run=True)                           # 答え合わせできても、dry-run は消さない
        self.assertTrue(rep["handoff"][0]["started"])
        self.assertTrue(os.path.exists(self.paths.launch("a")))

    def test_clear_handoff_and_broken_launch_record(self):
        for k in range(4):
            self.cycle(k)
        self.assertTrue(dp.record_clear_handoff(self.paths, "a"))
        self.assertFalse(dp.record_clear_handoff(self.paths, "a"))
        rep, starts = self.cycle(4)
        self.assertEqual(len(starts), 1)                               # 数え直して頼む
        with open(self.paths.launch("a"), "w") as f:
            f.write("{broken")
        rep, starts = self.cycle(5)
        self.assertEqual(starts, [])                                   # 壊れた記録：答え合わせできない物として不明
        a = next(j for j in rep["judge"] if j["role"] == "a")
        self.assertIsNone(a["wake"])

    def test_unit_state_decides_running_or_unknown(self):
        rd = reads(it(1, "owner:a", "status:ready"))
        for state, kind in (("active", "running"), ("deactivating", "running"), (None, "session-unknown"),
                            ("weird", "session-unknown")):
            seen = []
            rep = dp.dispatch(self.c, self.paths, "/cfg", rd, NOW, launcher="systemd", no_lease=True,
                              run=systemctl({"a": state}, seen), proc_root=self.fake_proc)
            self.assertEqual(rep["launched"], [], state)
            a = next(j for j in rep["judge"] if j["role"] == "a")
            self.assertNotEqual(a["wake"], True, state)
            if kind == "session-unknown":
                self.assertIsNone(a["wake"], state)

    def test_running_record_with_inactive_unit_is_interrupted(self):
        dp.write_json(self.paths.role_record("a"), {"status": "running", "started_at": "2026-01-10T11:59:00Z",
                                                    "signature": "x", "last_run": None, "invocation": "ab"})
        st, sess = dp.build_state(self.paths, ["a"], dp.unit_activity(systemctl({"a": "failed"})))
        self.assertEqual(sess["a"]["state"], "failed")
        self.assertEqual(st["roles"]["a"]["last_run"]["consecutive_failures"], 1)


class RecordTests(Env):
    """記録を書くのは role-record（unit の管理者の権限の段）だけ（設計 0.5、E の M1）。"""

    def out(self, mode="ok", model="claude-opus-5-5"):
        env = {**os.environ, "FAKE_MODE": mode, "FAKE_MODEL": model}
        p = subprocess.run(["claude", "-p", "x", "--model", model], capture_output=True, text=True, env=env)
        return p.stdout.splitlines(), p.returncode

    def test_missing_record_is_unknown_until_init(self):
        os.unlink(self.paths.role_record("a"))
        rep = self.run_dispatch(reads(it(1, "owner:a", "status:ready")))
        self.assertEqual(rep["launched"], [])
        self.assertEqual(next(j for j in rep["judge"] if j["role"] == "a")["reason_kind"], "session-unknown")
        self.assertTrue(dp.record_init(self.paths, "a", NOW))
        self.assertFalse(dp.record_init(self.paths, "a", NOW))           # 冪等
        rep = self.run_dispatch(reads(it(1, "owner:a", "status:ready")))
        self.assertEqual([x["role"] for x in rep["launched"]], ["a"])
        self.assertFalse(dp.record_init(self.paths, "a", NOW))           # 既存の記録を消さない
        self.assertEqual(self.record("a")["status"], "ended")

    def test_start_refuses_without_record_or_with_hold(self):
        os.unlink(self.paths.role_record("a"))
        with self.assertRaises(dp.RecordError):
            dp.record_start(self.paths, "a", "ab", NOW)
        dp.record_init(self.paths, "a", NOW)
        dp.write_json(self.paths.hold("a"), {"problems": ["x"]})
        with self.assertRaises(dp.RecordError):
            dp.record_start(self.paths, "a", "ab", NOW)
        self.assertEqual(self.record("a")["status"], "initial")

    def test_stale_or_undated_pending_not_used(self):
        # 起動に失敗して残った古い理由の文を、後の手の起動の記録に入れない（#26 の欠け 2）。要約は期限に関わらず残す
        # （落とすと次の判定が同じ仕事を起動し直す。E の判定 PR #51 の Minor 3）
        ttl = dp.pending_ttl(self.c)
        for at, used in ((NOW - ttl - 1, False), (NOW - ttl, True), (NOW - ttl + 1, True), (None, False),
                         (NOW + 60, True), (NOW + 61, False), (NOW + 3600, False)):
            dp.record_init(self.paths, "a", NOW)
            d = {"reason": "new-work：#1", "signature": "sig"}
            if at is not None:
                d["at"] = dp.iso(at)
            dp.write_json(self.paths.pending("a"), d)
            rec = dp.record_start(self.paths, "a", "ab", NOW, ttl)
            self.assertEqual(rec["reason"], "new-work：#1" if used else "manual", at)
            self.assertEqual(rec["signature"], "sig", at)
            self.assertEqual(rec["pending_stale"], not used, at)
            self.assertFalse(os.path.exists(self.paths.pending("a")))     # 使わなくても消す
            os.unlink(self.paths.role_record("a"))

    def test_pending_ttl_is_two_cycles(self):
        for v, want in (("5min", 600), ("1h", 7200), ("30s", 60), ("2d", 345600), ("x", 600), ("", 600)):
            self.assertEqual(dp.pending_ttl({"dispatch": {"interval": v}}), want, v)

    def test_start_takes_pending_and_records_invocation(self):
        dp.write_json(self.paths.pending("a"), {"reason": "new-work：#1", "signature": "sig", "at": dp.iso(NOW - 60)})
        rec = dp.record_start(self.paths, "a", "0123abcd", NOW)
        self.assertEqual((rec["reason"], rec["signature"], rec["invocation"]), ("new-work：#1", "sig", "0123abcd"))
        self.assertFalse(os.path.exists(self.paths.pending("a")))
        self.assertEqual(oct(os.stat(self.paths.role_record("a")).st_mode & 0o777), "0o644")

    def test_end_completes_and_writes_session_for_owner(self):
        dp.record_start(self.paths, "a", "0123abcd", NOW)
        lines, code = self.out()
        res = dp.record_end(self.c, self.paths, "a", "0123abcd", lines, code, False, NOW + 60,
                            owner=(os.getuid(), os.getgid()))
        self.assertEqual((res["end_reason"], res["problems"]), ("completed", []))
        self.assertEqual(dp.read_session(self.paths, "a"), "fake-session")
        st = os.stat(self.paths.role_session("a"))
        self.assertEqual((oct(st.st_mode & 0o777), st.st_uid), ("0o600", os.getuid()))
        self.assertNotIn("fake-session", json.dumps(self.record("a")))

    def test_end_after_refused_start_changes_nothing(self):
        # systemd は ExecStartPre の失敗の後も ExecStopPost を動かす：記録・保留・失敗の回数を変えない
        dp.write_json(self.paths.hold("a"), {"problems": ["x"]})
        with self.assertRaises(dp.RecordError):
            dp.record_start(self.paths, "a", "0123abcd", NOW)
        before = self.record("a")
        res = dp.record_end(self.c, self.paths, "a", "0123abcd", None, -1, False, NOW)
        self.assertFalse(res["started"])
        self.assertEqual(self.record("a"), before)
        os.unlink(self.paths.hold("a"))
        os.unlink(self.paths.role_record("a"))                      # 記録が無い場合も、作らない
        dp.record_end(self.c, self.paths, "a", "0123abcd", None, -1, False, NOW)
        self.assertFalse(os.path.exists(self.paths.role_record("a")))
        self.assertFalse(os.path.exists(self.paths.hold("a")))
        dp.record_init(self.paths, "a", NOW)
        dp.record_start(self.paths, "a", "0123abcd", NOW)            # 別の起動の ID の終わりも変えない
        before = self.record("a")
        dp.record_end(self.c, self.paths, "a", "ffff", [], 0, False, NOW)
        self.assertEqual(self.record("a"), before)

    def test_end_with_unreadable_journal_holds(self):
        dp.record_start(self.paths, "c", "0123abcd", NOW)
        res = dp.record_end(self.c, self.paths, "c", "0123abcd", None, 0, False, NOW)
        self.assertIn("本体の出力を読めない", res["problems"])
        self.assertTrue(os.path.exists(self.paths.hold("c")))
        self.assertIsNone(dp.read_session(self.paths, "c"))

    def test_split_long_lines_are_rejoined(self):
        big = json.dumps({"type": "assistant", "message": {"model": "claude-opus-5-5", "content": "x" * 120000}})
        lines = [json.dumps({"type": "system", "subtype": "init", "model": "claude-opus-5-5", "tools": []})]
        lines += [big[i:i + 48 * 1024] for i in range(0, len(big), 48 * 1024)]
        lines += [json.dumps({"type": "result", "is_error": False, "modelUsage": {"claude-opus-5-5": {}}})]
        chk = dp.check_stream(lines, "claude-opus-5-5")
        self.assertEqual(chk["parse_errors"], 0)
        self.assertTrue(chk["model_seen"])
        self.assertEqual(dp.check_stream(lines[:-1] + ["{broken"], "claude-opus-5-5")["parse_errors"], 1)

    def test_stream_file_is_cleared_at_start_and_private(self):
        out = os.path.dirname(self.paths.stream("a"))
        self.assertEqual(oct(os.stat(out).st_mode & 0o777), "0o700")          # init が作る（unit が開く前に要る）
        with open(self.paths.stream("a"), "w") as f:
            f.write("前回の出力\n")
        dp.record_start(self.paths, "a", "0123abcd", NOW)
        self.assertEqual(dp.read_stream(self.paths, "a"), [])                   # 前回の出力と混ぜない
        self.assertEqual(oct(os.stat(self.paths.stream("a")).st_mode & 0o777), "0o600")
        os.unlink(self.paths.stream("a"))
        self.assertIsNone(dp.read_stream(self.paths, "a"))

    def test_incomplete_output_holds_even_when_failed(self):
        # #23 の実機：出力が欠けて結果の行が無い起動を、保留にせず失敗に数え、設定と違うモデルを見逃した
        lines, _ = self.out(model="claude-sonnet-5-5")
        for r, cut in (("a", lines[:1]), ("b", []), ("c", lines[1:])):        # 結果なし・空・初期化なし
            dp.record_start(self.paths, r, "0123abcd", NOW)
            res = dp.record_end(self.c, self.paths, r, "0123abcd", cut, 1, False, NOW)
            self.assertEqual(res["end_reason"], "failed", r)
            self.assertTrue(os.path.exists(self.paths.hold(r)), r)
        dp.record_start(self.paths, "d", "0123abcd", NOW)                    # 時間切れは結果の行が無くてよい
        lines, _ = self.out(model=self.c["roles"]["d"]["model"])
        res = dp.record_end(self.c, self.paths, "d", "0123abcd", lines[:2], -1, True, NOW)
        self.assertEqual((res["end_reason"], res["problems"]), ("timeout", []))

    def test_body_runs_claude_only_and_writes_no_record(self):
        before = self.record("a")
        err = os.path.join(self.tmp.name, "home", "err.log")
        os.makedirs(os.path.dirname(err))
        rc = dp.role_body(self.c, "a", self.paths, "/cfg", err)
        self.assertEqual(rc, 0)
        self.assertEqual(self.record("a"), before)
        self.assertEqual(len(self.calls()), 1)
        os.environ["FAKE_MODE"] = "fail"
        self.assertEqual(dp.role_body(self.c, "a", self.paths, "/cfg"), 1)
        with dp.try_lock(self.paths.lock("role-a")) as got:
            self.assertTrue(got)
            self.assertEqual(dp.role_body(self.c, "a", self.paths, "/cfg"), 75)   # 二重の起動の拒否

    def test_lock_file_opened_read_only_when_present(self):
        p = self.paths.lock("role-a")
        with dp.try_lock(p) as got:
            self.assertTrue(got)
        os.chmod(p, 0o444)                     # 役割の利用者は書けない鍵のファイルでも取れる
        with dp.try_lock(p) as got:
            self.assertTrue(got)

    @unittest.skipUnless(os.geteuid() == 0, "root だけ（トークンのファイルの形は root の所有が条件。CI の非 root の実行では飛ばす）")
    def test_cli_role_record_start_end_prints_nothing(self):
        from arh import __main__ as m
        lines, _ = self.out()
        env = {"INVOCATION_ID": "0123abcd", "SERVICE_RESULT": "success", "EXIT_CODE": "exited", "EXIT_STATUS": "0",
               "GH_TOKEN": "arh-test-" + "token-" + "mark"}
        args = ["--profile", PROFILE, "--state", self.paths.state]
        def body():          # unit の本体の代わり：StandardOutput=append: のファイルに出力を書く
            with open(self.paths.stream("a"), "a") as f:
                f.write("\n".join(lines) + "\n")
        tok = fake_token_file(self.tmp.name)       # GitHub のトークンのファイル（#128）：一時の場所の正しい形
        with mock.patch.dict(os.environ, env), mock.patch("arh.admin.token_file", lambda cfg, u: tok), \
                mock.patch("sys.stdout", new_callable=__import__("io").StringIO) as out:
            self.assertEqual(m.main(["role-record", "start", "a", *args]), 0)
            self.assertEqual(self.record("a")["status"], "running")
            body()
            self.assertEqual(m.main(["role-record", "end", "a", *args]), 0)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(self.record("a")["last_run"]["end_reason"], "completed")
        with mock.patch.dict(os.environ, {**env, "SERVICE_RESULT": "timeout", "EXIT_CODE": "killed"}), \
                mock.patch("arh.admin.token_file", lambda cfg, u: tok):
            m.main(["role-record", "start", "a", *args])
            with open(self.paths.stream("a"), "a") as f:
                f.write(lines[0] + "\n")
            m.main(["role-record", "end", "a", *args])
        self.assertEqual(self.record("a")["last_run"]["end_reason"], "timeout")


class UnitTemplateTests(unittest.TestCase):
    def test_only_record_steps_are_privileged(self):
        with open(os.path.join(HERE, "..", "arh", "units", "arh-role@.service"), encoding="utf-8") as f:
            lines = [l for l in f.read().splitlines() if l and not l.startswith("#")]
        get = lambda k: [l.split("=", 1)[1] for l in lines if l.startswith(k + "=")]
        self.assertTrue(get("ExecStartPre")[0].startswith("+") and "role-record start" in get("ExecStartPre")[0])
        self.assertTrue(get("ExecStopPost")[0].startswith("+") and "role-record end" in get("ExecStopPost")[0])
        self.assertFalse(get("ExecStart")[0].startswith(("+", "!")))       # 本体は役割の権限
        self.assertIn("role-run", get("ExecStart")[0])
        for l in get("ExecStartPre") + get("ExecStart") + get("ExecStopPost"):
            self.assertIn(" -I ", l)
        # 本体の出力は判定の側のファイル（journal は遅れ・抑制で欠ける：#23 の実機）
        self.assertEqual(get("StandardOutput"), ["append:@STATE@/%i/out/stream.jsonl"])
        self.assertEqual(get("User"), ["@ROLE_USER@"])
        # system の unit の %h は管理者のホーム（#23 の実機で確認）。役割の書き先は LogsDirectory= の下
        self.assertFalse(any("%h" in l for l in lines))
        self.assertEqual(get("LogsDirectory"), ["arh-role-%i"])
        self.assertEqual(get("LogsDirectoryMode"), ["0700"])
        self.assertIn("--stderr %L/arh-role-%i/", get("ExecStart")[0])


class RcDetectionTests(unittest.TestCase):
    def test_uses_doctor_and_unreadable_is_minus_one(self):
        from arh import doctor
        self.assertFalse(hasattr(dp, "existing_rc_servers"))
        self.assertEqual(doctor.count_rc_servers("/nonexistent-proc"), -1)


if __name__ == "__main__":
    unittest.main()
