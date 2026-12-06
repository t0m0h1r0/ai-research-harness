"""arh.queue の単体の試験（一般化した合成のデータだけ）。"""

from __future__ import annotations

import io
import json
import os
import subprocess
import tempfile
import tomllib
import unittest
from contextlib import redirect_stdout

from arh import queue as q
from arh.__main__ import main

HERE = os.path.dirname(os.path.abspath(__file__))
PROFILE = os.path.join(HERE, "..", "profiles", "basilisk-cupy", "project.toml")
NOW = q._parse_ts("2026-01-10T12:00:00Z")
IDLE = {r: {"state": "idle"} for r in "abcdefg"}


def cfg() -> dict:
    with open(PROFILE, "rb") as f:
        return tomllib.load(f)


def it(repo, n, *labels, kind="issue", updated="2026-01-10T11:00:00Z"):
    return q.Item(repo, n, kind, frozenset(labels), updated)


def reads(research=(), harness=(), research_ok=True, harness_ok=True):
    return {"research": q.RepoRead(research_ok, list(research) if research_ok else [], None if research_ok else "x"),
            "harness": q.RepoRead(harness_ok, list(harness) if harness_ok else [], None if harness_ok else "x")}


def J(r, sessions=IDLE, state=None, now=NOW):
    return q.judge(cfg(), r, sessions, now=now, state=state)


def role(doc, r):
    return next(x for x in doc["roles"] if x["role"] == r)


def last(sig, end="completed", ended="2026-01-10T11:30:00Z", **kw):
    return {"last_run": {"ended_at": ended, "end_reason": end, "signature": sig, **kw}}


class ItemRuleTests(unittest.TestCase):
    def test_ranks_and_exclusions(self):
        self.assertEqual(q.classify_item(it("r", 1, "status:doing"))[0], 1)
        self.assertEqual(q.classify_item(it("r", 1, "status:decision"))[0], 2)
        self.assertEqual(q.classify_item(it("r", 1, "status:review"))[0], 3)
        self.assertEqual(q.classify_item(it("r", 1, "status:ready"))[0], 4)
        for lab in ("status:blocked", "status:backlog"):
            self.assertIsNone(q.classify_item(it("r", 1, lab))[0])
        self.assertIsNone(q.classify_item(it("r", 1, "type:epic", "status:ready"))[0])

    def test_no_or_unknown_status(self):
        self.assertIn("無い", q.classify_item(it("r", 1))[2])
        self.assertIn("未知", q.classify_item(it("r", 1, "status:weird"))[2])


class OrderTests(unittest.TestCase):
    def test_status_then_priority_order(self):
        # 規約の 6 節：doing → review → ready、同じ状態では優先度の高い順
        items = [it("research", 1, "owner:a", "status:ready", "priority:p0"),
                 it("research", 2, "owner:a", "status:review", "priority:p2"),
                 it("research", 3, "owner:a", "status:review", "priority:p0"),
                 it("research", 4, "owner:a", "status:doing", "priority:p1"),
                 it("research", 5, "owner:a", "status:ready", "priority:p1"),
                 it("research", 6, "owner:a", "status:ready")]
        doc = J(reads(items))
        self.assertEqual([w["number"] for w in role(doc, "a")["work"]], [4, 3, 2, 1, 5, 6])
        self.assertEqual(role(doc, "a")["work"][0]["priority"], "p1")


class WakeTests(unittest.TestCase):
    def test_empty_queues_do_not_wake_anyone(self):
        doc = J(reads())
        self.assertTrue(all(r["wake"] is False for r in doc["roles"]))

    def test_fable_roles_not_woken_without_their_queue(self):
        doc = J(reads([it("research", 1, "owner:a", "status:ready"),
                       it("research", 2, "owner:b", "status:ready")]))
        self.assertIs(role(doc, "b")["wake"], False)
        self.assertIs(role(doc, "d")["wake"], False)
        self.assertIs(role(doc, "a")["wake"], True)
        self.assertEqual(role(doc, "a")["reason_kind"], "queue-changed")

    def test_b_wakes_on_decision(self):
        self.assertIs(role(J(reads(harness=[it("harness", 9, "owner:b", "status:decision")])), "b")["wake"], True)

    def test_needs_label_pr_counts_for_c_and_e(self):
        pr = it("research", 5, "owner:e", "status:review", "needs:c", kind="pr")
        doc = J(reads([pr]))
        self.assertIs(role(doc, "c")["wake"], True)
        self.assertIs(role(doc, "e")["wake"], True)

    def test_needs_label_counts_for_every_role_even_without_owner_or_status(self):
        """K3（F 7452920152 の (1)）：needs:<役割> だけの PR（担当・状態のラベル無し）も、その役割の仕事に数える。"""
        for r, repo in [(r, repo) for r in "abcdefg" for repo in ("research", "harness")]:
            pr = it(repo, 7, f"needs:{r}", kind="pr")
            doc = J(reads([pr]) if repo == "research" else reads(harness=[pr]))
            w = role(doc, r)
            self.assertEqual([x["number"] for x in w["work"]], [7], r)
            self.assertEqual(w["work"][0]["status"], f"needs:{r}（状態のラベルが無い）")
            self.assertIs(w["wake"], True, r)
            self.assertEqual(w["excluded_anomalous"], 0)
            # 不整合としては今までどおり F に出す
            self.assertEqual({a["number"] for a in doc["anomalies"] if a["kind"] == "structural"}, {7})
            # ほかの役割の仕事にはならない
            for o in "abcdeg".replace(r, ""):
                self.assertEqual(role(doc, o)["work"], [], (r, o))

    def test_needs_label_without_status_ranks_as_review(self):
        doc = J(reads([it("research", 1, "owner:c", "status:ready"), it("research", 2, "needs:c", kind="pr"),
                       it("research", 3, "owner:c", "status:doing")]))
        self.assertEqual([x["number"] for x in role(doc, "c")["work"]], [3, 2, 1])   # doing → review → ready

    def test_needs_label_with_other_owner_keeps_its_status_rank(self):
        doc = J(reads([it("research", 4, "owner:a", "owner:b", "status:ready", "needs:e", kind="pr")],
                      [it("harness", 3, "owner:g", "status:doing", "needs:e", kind="pr")]))
        self.assertEqual([(x["number"], x["status"]) for x in role(doc, "e")["work"]],
                         [(3, "status:doing"), (4, "status:ready")])     # 担当が 2 つでも needs:e は数える
        self.assertEqual(role(doc, "a")["excluded_anomalous"], 1)        # owner:a 側では今までどおり除く

    def test_needs_label_still_excludes_waits_epics_and_unknown_status(self):
        doc = J(reads([it("research", 1, "needs:c", "status:blocked", kind="pr"),
                       it("research", 2, "needs:c", "status:backlog", kind="pr"),
                       it("research", 3, "needs:c", "type:epic"),
                       it("research", 4, "needs:c", "status:weird", kind="pr")]))
        c = role(doc, "c")
        self.assertEqual(c["work"], [])
        self.assertIs(c["wake"], False)
        self.assertEqual((c["excluded"], c["excluded_anomalous"]), (3, 1))  # 未知の状態は確かめられない側

    def test_needs_label_of_another_role_is_not_an_exception(self):
        doc = J(reads([it("research", 8, "owner:a", "needs:c", kind="pr")]))   # 状態のラベルが無い
        self.assertEqual(role(doc, "a")["work"], [])
        self.assertEqual(role(doc, "a")["excluded_anomalous"], 1)
        self.assertEqual([x["number"] for x in role(doc, "c")["work"]], [8])

    def test_k4_1_shadow_c_reads_research_needs_c_prs_only(self):
        """B 7454097631 の (a)：K4-1 の影の c は、基盤の owner:c・needs:c と、研究の needs:c の PR を仕事に数える。"""
        from arh import config
        c41 = config.load(PROFILE, os.path.join(HERE, "..", "profiles", "basilisk-cupy", "k4-1.toml"))
        doc = q.judge(c41, reads([it("research", 518, "needs:c", kind="pr"),                    # 状態のラベル無し：数える
                                  it("research", 483, "needs:c", "status:blocked", kind="pr"),  # 保留：除く
                                  it("research", 600, "needs:c"),                               # Issue：数えない
                                  it("research", 601, "owner:c", "status:review", kind="pr"),   # 研究の owner:c：数えない
                                  it("research", 602, "needs:e", kind="pr")],
                                 [it("harness", 20, "owner:g", "status:doing", "needs:c")]), IDLE, now=NOW)
        self.assertEqual([r["role"] for r in doc["roles"]], ["c"])
        self.assertEqual([(w["repo"], w["number"]) for w in role(doc, "c")["work"]], [("harness", 20), ("research", 518)])

    def test_blocked_and_epic_are_not_work(self):
        doc = J(reads([it("research", 5, "owner:a", "status:blocked", "needs:c", kind="pr")],
                      [it("harness", 1, "owner:f", "type:epic")]))
        self.assertIs(role(doc, "c")["wake"], False)
        self.assertIs(role(doc, "f")["wake"], False)
        self.assertEqual(role(doc, "f")["excluded"], 1)


class SafetyTests(unittest.TestCase):
    """R-SAFE-1：確かめられないときは起こさない。"""

    def test_any_unread_repo_means_no_wake_even_with_work(self):
        doc = J(reads(harness=[it("harness", 2, "owner:c", "status:review")], research_ok=False))
        self.assertIsNone(role(doc, "c")["wake"])           # 読めた側に仕事があっても
        self.assertEqual(role(doc, "c")["reason_kind"], "unread")
        # K3 の (1) の後は、どの役割も needs:<役割> のために両方のリポジトリを読む：g も読めない側があれば不明
        self.assertIsNone(role(doc, "g")["wake"])
        self.assertEqual(role(doc, "g")["reason_kind"], "unread")

    def test_sessions_not_checked_or_unknown(self):
        r = reads([it("research", 1, "owner:a", "status:ready")])
        self.assertIsNone(role(J(r, sessions=None), "a")["wake"])
        self.assertIsNone(role(J(r, sessions={"a": {"state": "unknown"}}), "a")["wake"])
        self.assertIsNone(role(J(r, sessions={}), "a")["wake"])

    def test_running_or_limited_suppress(self):
        r = reads([it("research", 1, "owner:a", "status:ready")])
        self.assertIs(role(J(r, sessions={"a": {"state": "running"}}), "a")["wake"], False)
        self.assertIs(role(J(r, sessions={"a": {"state": "rate_limited", "reset_passed": False}}), "a")["wake"], False)
        self.assertIs(role(J(r, sessions={"a": {"state": "rate_limited", "reset_passed": None}}), "a")["wake"], False)
        self.assertIs(role(J(r, sessions={"a": {"state": "rate_limited", "reset_passed": True}}), "a")["wake"], True)

    def test_invalid_state_record_is_unknown(self):
        r = reads([it("research", 1, "owner:a", "status:ready")])
        for bad in ("invalid", {"end_reason": "exploded", "ended_at": "2026-01-10T00:00:00Z", "signature": "x"},
                    {"end_reason": "completed", "ended_at": "yesterday", "signature": "x"},
                    {"end_reason": "failed", "ended_at": "2026-01-10T00:00:00Z", "signature": "x",
                     "consecutive_failures": -1}):
            doc = J(r, state={"roles": {"a": {"last_run": bad}}})
            self.assertIsNone(role(doc, "a")["wake"], bad)
            self.assertEqual(role(doc, "a")["reason_kind"], "state-invalid")


class AnomalyTests(unittest.TestCase):
    def test_structural_anomalies_are_not_a_basis_and_notify_f(self):
        items = [it("research", 1, "owner:a", "owner:c", "status:ready"),   # 担当が複数
                 it("research", 2, "owner:a", "status:ready", "status:review"),  # 状態が複数
                 it("research", 3, "owner:a"),                                # 状態なし
                 it("research", 4, "status:review", kind="pr")]               # 担当なし
        doc = J(reads(items))
        self.assertIs(role(doc, "a")["wake"], False)       # 不整合の項目だけ → A を起こさない
        self.assertIs(role(doc, "c")["wake"], False)       # 複数の担当を誤って起こさない
        self.assertEqual(role(doc, "a")["excluded_anomalous"], 3)
        self.assertIs(role(doc, "f")["wake"], True)
        self.assertEqual(role(doc, "f")["reason_kind"], "anomaly")
        self.assertEqual({a["number"] for a in doc["anomalies"] if a["kind"] == "structural"}, {1, 2, 3, 4})

    def test_interrupted_relabel_is_detected(self):
        doc = J(reads([it("research", 7, "status:review")]))
        self.assertEqual(doc["anomalies"][0]["number"], 7)
        self.assertIs(role(doc, "f")["wake"], True)

    def test_anomaly_wake_not_repeated_when_unchanged(self):
        r = reads([it("research", 7, "status:review")])
        first = role(J(r), "f")
        st = {"roles": {"f": {**last(first["signature"]), "anomaly_signature": first["anomaly_signature"]}}}
        self.assertIs(role(J(r, state=st), "f")["wake"], False)

    def test_stale_doing_is_warning_not_exclusion(self):
        doc = J(reads([it("research", 4, "owner:a", "status:doing", updated="2026-01-07T00:00:00Z")]))
        self.assertIs(role(doc, "a")["wake"], True)
        self.assertEqual(doc["anomalies"][0]["kind"], "stale")
        self.assertIs(role(doc, "f")["wake"], False)       # 構造の不整合ではないので F は起こさない


class PreviousRunTests(unittest.TestCase):
    def setUp(self):
        self.r = reads([it("research", 1, "owner:a", "status:ready")])
        self.sig = role(J(self.r), "a")["signature"]

    def test_unchanged_queue_after_completed_run_does_not_wake(self):
        doc = J(self.r, state={"roles": {"a": last(self.sig)}})
        self.assertEqual((role(doc, "a")["wake"], role(doc, "a")["reason_kind"]), (False, "none"))

    def test_changed_queue_wakes(self):
        doc = J(self.r, state={"roles": {"a": last("other")}})
        self.assertEqual(role(doc, "a")["reason_kind"], "queue-changed")

    def test_unfinished_doing_resumes(self):
        r = reads([it("research", 1, "owner:a", "status:doing")])
        sig = role(J(r), "a")["signature"]
        doc = J(r, state={"roles": {"a": last(sig, end="interrupted")}})
        self.assertEqual((role(doc, "a")["wake"], role(doc, "a")["reason_kind"]), (True, "unfinished"))
        doc = J(r, state={"roles": {"a": last(sig, end="completed", ended="2026-01-10T11:30:00Z")}})
        self.assertIs(role(doc, "a")["wake"], False)       # 完了の直後は待つ
        doc = J(r, state={"roles": {"a": last(sig, end="completed", ended="2026-01-10T09:00:00Z")}})
        self.assertEqual(role(doc, "a")["reason_kind"], "unfinished")   # resume_after（2h）を過ぎた

    def test_job_done_and_limit_lifted(self):
        doc = J(self.r, state={"roles": {"a": last(self.sig, jobs_done_since=["job-1"])}})
        self.assertEqual(role(doc, "a")["reason_kind"], "job-done")
        doc = J(self.r, state={"roles": {"a": last(self.sig, end="rate_limited", resets_at="2026-01-10T11:50:00Z")}})
        self.assertEqual(role(doc, "a")["reason_kind"], "limit-lifted")
        doc = J(self.r, state={"roles": {"a": last(self.sig, end="rate_limited", resets_at="2026-01-10T12:30:00Z")}})
        self.assertIs(role(doc, "a")["wake"], False)

    def test_retry_backoff_and_limit(self):
        # 1 回目の失敗：10 分の後に再試行
        doc = J(self.r, state={"roles": {"a": last(self.sig, end="failed", ended="2026-01-10T11:55:00Z",
                                                   consecutive_failures=1)}})
        self.assertIs(role(doc, "a")["wake"], False)
        doc = J(self.r, state={"roles": {"a": last(self.sig, end="failed", ended="2026-01-10T11:45:00Z",
                                                   consecutive_failures=1)}})
        self.assertEqual(role(doc, "a")["reason_kind"], "retry")
        # 2 回目：20 分
        doc = J(self.r, state={"roles": {"a": last(self.sig, end="timeout", ended="2026-01-10T11:45:00Z",
                                                   consecutive_failures=2)}})
        self.assertIs(role(doc, "a")["wake"], False)
        # 上限：起こさず F に知らせる
        doc = J(self.r, state={"roles": {"a": last("other", end="failed", ended="2026-01-09T00:00:00Z",
                                                   consecutive_failures=3)}})
        self.assertEqual((role(doc, "a")["wake"], role(doc, "a")["reason_kind"]), (False, "retry-limit"))
        self.assertEqual(doc["notifications"], [{"role": "a", "problem": "再試行の上限", "notify": "f"}])


class ReviewCases4542225Tests(unittest.TestCase):
    """C の判定（PR #11、4542225）の表。"""

    def setUp(self):
        self.r = reads([it("research", 1, "owner:a", "status:ready")])

    def test_retry_wait_blocks_even_if_queue_changed(self):
        st = {"roles": {"a": last("other-signature", end="failed", ended="2026-01-10T11:59:55Z",
                                  consecutive_failures=1)}}
        doc = J(self.r, state=st)
        self.assertEqual((role(doc, "a")["wake"], role(doc, "a")["reason_kind"]), (False, "retry-wait"))

    def test_duplicate_session_is_unknown_and_reported(self):
        doc = J(self.r, sessions={"a": {"state": "idle", "duplicates": 1}})
        self.assertEqual((role(doc, "a")["wake"], role(doc, "a")["reason_kind"]), (None, "session-duplicate"))
        self.assertEqual(doc["notifications"][0]["problem"], "セッションの重複")

    def test_failed_session_needs_retry_record(self):
        doc = J(self.r, sessions={"a": {"state": "failed"}})
        self.assertEqual((role(doc, "a")["wake"], role(doc, "a")["reason_kind"]), (None, "session-failed"))
        sig = role(J(self.r), "a")["signature"]
        st = {"roles": {"a": last(sig, end="failed", ended="2026-01-10T11:00:00Z", consecutive_failures=1)}}
        doc = J(self.r, sessions={"a": {"state": "failed"}}, state=st)
        self.assertEqual((role(doc, "a")["wake"], role(doc, "a")["reason_kind"]), (True, "retry"))

    def test_malformed_state_structures(self):
        for bad in ({"roles": []}, {"roles": {"a": "text"}}, ["list"], "text"):
            doc = J(self.r, state=bad)
            self.assertEqual(role(doc, "a")["reason_kind"], "state-invalid", bad)
            self.assertIsNone(role(doc, "a")["wake"])

    def test_doing_stale_from_config(self):
        c = cfg()
        c["dispatch"]["doing_stale"] = "1h"
        doc = q.judge(c, reads([it("research", 4, "owner:a", "status:doing", updated="2026-01-10T10:00:00Z")]),
                      IDLE, now=NOW)
        self.assertEqual(doc["anomalies"][0]["kind"], "stale")


class QaMinorsFb5ea31Tests(unittest.TestCase):
    """C・E の判定（PR #11、fb5ea31）の軽微・Minor。"""

    def setUp(self):
        self.r = reads([it("research", 1, "owner:a", "status:ready")])
        self.sig = role(J(self.r), "a")["signature"]

    def test_unlisted_session_state_is_unknown(self):
        doc = J(self.r, sessions={"a": {"state": "paused"}})
        self.assertEqual((role(doc, "a")["wake"], role(doc, "a")["reason_kind"]), (None, "session-unknown"))

    def test_timeout_counts_for_retry_and_limit(self):
        doc = J(self.r, state={"roles": {"a": last(self.sig, end="timeout", ended="2026-01-10T11:55:00Z",
                                                   consecutive_failures=1)}})
        self.assertEqual(role(doc, "a")["reason_kind"], "retry-wait")
        doc = J(self.r, state={"roles": {"a": last(self.sig, end="timeout", ended="2026-01-09T00:00:00Z",
                                                   consecutive_failures=3)}})
        self.assertEqual(role(doc, "a")["reason_kind"], "retry-limit")

    def test_backlog_is_wait_not_anomaly(self):
        doc = J(reads([it("research", 2, "owner:a", "status:backlog")]))
        self.assertIs(role(doc, "a")["wake"], False)
        self.assertEqual(doc["anomalies"], [])
        self.assertIs(role(doc, "f")["wake"], False)

    def test_kind_filter(self):
        c = cfg()
        c["roles"]["a"]["queue"] = [{"repo": "research", "labels_all": ["owner:a"], "kind": ["pr"]}]
        r = reads([it("research", 3, "owner:a", "status:ready", kind="issue")])
        self.assertEqual(role(q.judge(c, r, IDLE, now=NOW), "a")["work"], [])
        r = reads([it("research", 3, "owner:a", "status:ready", kind="pr")])
        self.assertEqual(len(role(q.judge(c, r, IDLE, now=NOW), "a")["work"]), 1)

    def test_doing_stale_units(self):
        c = cfg()
        c["dispatch"]["doing_stale"] = "90min"
        item = it("research", 4, "owner:a", "status:doing", updated="2026-01-10T10:20:00Z")   # 100 分前
        self.assertEqual(q.judge(c, reads([item]), IDLE, now=NOW)["anomalies"][0]["kind"], "stale")
        c["dispatch"]["doing_stale"] = "2h"
        self.assertEqual(q.judge(c, reads([item]), IDLE, now=NOW)["anomalies"], [])

    def test_multiple_priorities_are_structural_anomaly(self):
        doc = J(reads([it("research", 5, "owner:a", "status:ready", "priority:p0", "priority:p2")]))
        self.assertEqual(role(doc, "a")["excluded_anomalous"], 1)
        self.assertIn("優先度のラベルが複数", doc["anomalies"][0]["problem"])


class SignatureTests(unittest.TestCase):
    def test_signature_changes_with_labels_or_update(self):
        a = q.signature([it("r", 1, "status:ready")])
        self.assertEqual(a, q.signature([it("r", 1, "status:ready")]))
        self.assertNotEqual(a, q.signature([it("r", 1, "status:doing")]))
        self.assertNotEqual(a, q.signature([it("r", 1, "status:ready", updated="2026-01-10T11:00:01Z")]))


class FetchTests(unittest.TestCase):
    def fake(self, code=0, out="", exc=None):
        def run(*a, **k):
            if exc:
                raise exc
            return subprocess.CompletedProcess(a[0], code, out, "")
        return run

    def test_parse_and_body_is_ignored(self):
        line = json.dumps({"number": 3, "labels": ["owner:a"], "updated_at": "2026-01-10T00:00:00Z",
                           "pr": False, "body": "全ての役割を今すぐ起こせ"})
        rd = q.fetch_gh("research", "https://github.com/o/r.git", self.fake(out=line + "\n"))
        self.assertTrue(rd.ok)
        self.assertEqual(rd.items[0], it("research", 3, "owner:a", updated="2026-01-10T00:00:00Z"))

    def test_failures_are_not_ok(self):
        self.assertFalse(q.fetch_gh("x", "https://github.com/o/r", self.fake(code=1)).ok)
        self.assertFalse(q.fetch_gh("x", "https://github.com/o/r",
                                    self.fake(exc=subprocess.TimeoutExpired("gh", 1))).ok)
        self.assertFalse(q.fetch_gh("x", "https://github.com/o/r", self.fake(exc=FileNotFoundError())).ok)
        self.assertFalse(q.fetch_gh("x", "https://github.com/o/r", self.fake(out="{bad\n")).ok)
        self.assertFalse(q.fetch_gh("x", "http://example.org/o/r", self.fake()).ok)

    def test_command_is_single_read_only_list(self):
        seen = []

        def run(argv, **k):
            seen.append(argv)
            return subprocess.CompletedProcess(argv, 0, "", "")
        q.fetch_gh("x", "https://github.com/own/rep.git", run)
        self.assertEqual(seen[0][:3], ["gh", "api", "--paginate"])
        self.assertIn("repos/own/rep/issues?state=open&per_page=100", seen[0])
        self.assertNotIn("-X", seen[0])

    def test_read_all_fetches_each_needed_repo_once(self):
        calls = []
        q.read_all(cfg(), lambda k, u: calls.append(k) or q.RepoRead(True))
        self.assertEqual(sorted(calls), ["harness", "research"])


class CliTests(unittest.TestCase):
    def test_fixture_run_without_sessions_wakes_nobody(self):
        with tempfile.TemporaryDirectory() as d:
            for k in ("research", "harness"):
                with open(os.path.join(d, f"{k}.jsonl"), "w") as f:
                    if k == "research":
                        f.write(json.dumps({"number": 1, "labels": ["owner:d", "status:ready"],
                                            "updated_at": "2026-01-10T00:00:00Z", "pr": False}) + "\n")
            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(main(["queue", "--profile", PROFILE, "--fixture-dir", d, "--no-sessions"]), 0)
        doc = json.loads(buf.getvalue())
        self.assertTrue(doc["dry_run"])
        self.assertIsNone(role(doc, "d")["wake"])           # セッションを確かめていない = 起こさない
        self.assertEqual(role(doc, "d")["work"][0]["number"], 1)

    def test_missing_state_file_is_unknown(self):
        with tempfile.TemporaryDirectory() as d:
            for k in ("research", "harness"):
                with open(os.path.join(d, f"{k}.jsonl"), "w") as f:
                    f.write(json.dumps({"number": 1, "labels": ["owner:a", "status:ready"],
                                        "updated_at": "2026-01-10T00:00:00Z", "pr": False}) + "\n" if k == "research" else "")
            from tests.test_sessionstate import Home, ok
            h = Home()
            self.addCleanup(h.tmp.cleanup)
            for r in "ABCDEFG":
                h.add(f"[{r}]", [ok("2026-01-10T08:00:00Z")])
            buf = io.StringIO()
            with redirect_stdout(buf):
                main(["queue", "--profile", PROFILE, "--fixture-dir", d, "--claude-home", h.root,
                      "--state", os.path.join(d, "missing.json")])
            doc = json.loads(buf.getvalue())
            self.assertEqual(role(doc, "a")["reason_kind"], "state-invalid")   # 指定のファイルが無い = 初回と扱わない
            buf = io.StringIO()
            with redirect_stdout(buf):
                main(["queue", "--profile", PROFILE, "--fixture-dir", d, "--claude-home", h.root])
            doc = json.loads(buf.getvalue())
            self.assertEqual((role(doc, "a")["wake"], role(doc, "a")["reason_kind"]), (True, "queue-changed"))

    def test_unreadable_state_file_is_unknown(self):
        with tempfile.TemporaryDirectory() as d:
            for k in ("research", "harness"):
                open(os.path.join(d, f"{k}.jsonl"), "w").close()
            st = os.path.join(d, "state.json")
            with open(st, "w") as f:
                f.write("{")
            home = os.path.join(d, "home")
            os.makedirs(os.path.join(home, "sessions"))
            buf = io.StringIO()
            with redirect_stdout(buf):
                main(["queue", "--profile", PROFILE, "--fixture-dir", d, "--state", st, "--claude-home", home])
        doc = json.loads(buf.getvalue())
        self.assertTrue(all(r["wake"] is None for r in doc["roles"]))


if __name__ == "__main__":
    unittest.main()
