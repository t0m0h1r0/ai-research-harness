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


def cfg() -> dict:
    with open(PROFILE, "rb") as f:
        return tomllib.load(f)


def it(repo, n, *labels, kind="issue", updated="2026-01-10T11:00:00Z"):
    return q.Item(repo, n, kind, frozenset(labels), updated)


def reads(research=(), harness=(), research_ok=True, harness_ok=True):
    return {"research": q.RepoRead(research_ok, list(research) if research_ok else [], None if research_ok else "x"),
            "harness": q.RepoRead(harness_ok, list(harness) if harness_ok else [], None if harness_ok else "x")}


def role(doc, r):
    return next(x for x in doc["roles"] if x["role"] == r)


class ItemRuleTests(unittest.TestCase):
    def test_ranks_and_exclusions(self):
        self.assertEqual(q.classify_item(it("r", 1, "status:doing"))[0], 1)
        self.assertEqual(q.classify_item(it("r", 1, "status:decision"))[0], 2)
        self.assertEqual(q.classify_item(it("r", 1, "status:review"))[0], 3)
        self.assertEqual(q.classify_item(it("r", 1, "status:ready"))[0], 4)
        for lab in ("status:blocked", "status:backlog"):
            self.assertIsNone(q.classify_item(it("r", 1, lab))[0])
        self.assertIsNone(q.classify_item(it("r", 1, "type:epic", "status:ready"))[0])

    def test_wait_beats_work_when_both(self):
        rank, _, anomaly = q.classify_item(it("r", 1, "status:ready", "status:blocked"))
        self.assertIsNone(rank)
        self.assertIn("複数", anomaly)

    def test_two_work_states_take_higher_and_report(self):
        rank, why, anomaly = q.classify_item(it("r", 1, "status:ready", "status:doing"))
        self.assertEqual((rank, why), (1, "status:doing"))
        self.assertIn("複数", anomaly)

    def test_no_or_unknown_status(self):
        self.assertEqual(q.classify_item(it("r", 1))[0:1], (None,))
        self.assertIn("無い", q.classify_item(it("r", 1))[2])
        self.assertIn("未知", q.classify_item(it("r", 1, "status:weird"))[2])


class JudgeTests(unittest.TestCase):
    def test_empty_queues_do_not_wake_anyone(self):
        doc = q.judge(cfg(), reads())
        self.assertTrue(all(r["wake"] is False for r in doc["roles"]))

    def test_fable_roles_not_woken_without_their_queue(self):
        # 他の役割の仕事だけがある → B・D は起こさない（AC-07）
        doc = q.judge(cfg(), reads([it("research", 1, "owner:a", "status:ready"),
                                    it("research", 2, "owner:b", "status:ready")]))
        self.assertIs(role(doc, "b")["wake"], False)   # B は owner:b かつ status:decision だけ
        self.assertIs(role(doc, "d")["wake"], False)
        self.assertIs(role(doc, "a")["wake"], True)

    def test_b_wakes_on_decision(self):
        doc = q.judge(cfg(), reads(harness=[it("harness", 9, "owner:b", "status:decision")]))
        self.assertIs(role(doc, "b")["wake"], True)

    def test_needs_label_pr_counts_for_c_and_e(self):
        pr = it("research", 5, "owner:e", "status:review", "needs:c", kind="pr")
        doc = q.judge(cfg(), reads([pr]))
        self.assertIs(role(doc, "c")["wake"], True)
        self.assertIs(role(doc, "e")["wake"], True)
        self.assertEqual(role(doc, "c")["work"][0]["kind"], "pr")

    def test_needs_only_pr_blocked_is_not_work(self):
        pr = it("research", 5, "owner:a", "status:blocked", "needs:c", kind="pr")
        self.assertIs(role(q.judge(cfg(), reads([pr])), "c")["wake"], False)

    def test_epic_is_not_work(self):
        doc = q.judge(cfg(), reads(harness=[it("harness", 1, "owner:f", "type:epic")]))
        self.assertIs(role(doc, "f")["wake"], False)
        self.assertEqual(role(doc, "f")["excluded"], 1)

    def test_work_sorted_by_rank(self):
        doc = q.judge(cfg(), reads([it("research", 3, "owner:a", "status:ready"),
                                    it("research", 4, "owner:a", "status:doing")]))
        self.assertEqual([w["number"] for w in role(doc, "a")["work"]], [4, 3])

    def test_unread_repo_unknown_unless_work_known(self):
        doc = q.judge(cfg(), reads(research_ok=False))
        self.assertIsNone(role(doc, "a")["wake"])           # 研究のリポジトリだけを見る役割
        self.assertIsNone(role(doc, "c")["wake"])           # 両方を見る役割で仕事が無い
        doc = q.judge(cfg(), reads(harness=[it("harness", 2, "owner:c", "status:review")], research_ok=False))
        self.assertIs(role(doc, "c")["wake"], True)         # 読めた側に仕事があれば起こす
        self.assertIs(role(doc, "g")["wake"], False)        # G は基盤だけ。読めている

    def test_signature_changes_with_labels_or_update(self):
        a = q.signature([it("r", 1, "status:ready")])
        self.assertEqual(a, q.signature([it("r", 1, "status:ready")]))
        self.assertNotEqual(a, q.signature([it("r", 1, "status:doing")]))
        self.assertNotEqual(a, q.signature([it("r", 1, "status:ready", updated="2026-01-10T11:00:01Z")]))

    def test_sessions_running_or_limited_suppress_wake(self):
        r = reads([it("research", 1, "owner:a", "status:ready")])
        doc = q.judge(cfg(), r, {"a": {"state": "running"}})
        self.assertIs(role(doc, "a")["wake"], False)
        doc = q.judge(cfg(), r, {"a": {"state": "rate_limited", "reset_passed": False}})
        self.assertIs(role(doc, "a")["wake"], False)
        doc = q.judge(cfg(), r, {"a": {"state": "rate_limited", "reset_passed": True}})
        self.assertIs(role(doc, "a")["wake"], True)
        doc = q.judge(cfg(), r, {"a": {"state": "unknown"}})
        self.assertIs(role(doc, "a")["wake"], True)
        self.assertIn("不明", role(doc, "a")["reason"])

    def test_label_anomalies_wake_anomaly_role(self):
        items = [it("research", 1, "status:review", kind="pr"),               # 担当なし
                 it("research", 2, "owner:a", "owner:c", "status:ready"),     # 担当が複数
                 it("research", 3, "owner:a"),                                # 状態なし
                 it("research", 4, "owner:a", "status:doing", updated="2026-01-07T00:00:00Z"),  # 長時間
                 it("harness", 1, "owner:f", "type:epic")]                    # 親タスク：不整合でない
        doc = q.judge(cfg(), reads(items[:4], items[4:]), now=NOW)
        probs = {(a["repo"], a["number"]): a["problem"] for a in doc["anomalies"]}
        self.assertEqual(set(probs), {("research", 1), ("research", 2), ("research", 3), ("research", 4)})
        self.assertIn("担当のラベルが無い", probs[("research", 1)])
        self.assertIn("担当のラベルが複数", probs[("research", 2)])
        self.assertIn("状態のラベルが無い", probs[("research", 3)])
        self.assertIn("時間更新が無い", probs[("research", 4)])
        self.assertIs(role(doc, "f")["wake"], True)
        self.assertIn("不整合が 4 件", role(doc, "f")["reason"])

    def test_interrupted_relabel_is_detected(self):
        # 付け替えの途中（owner を外した後、付ける前）で止まった Issue
        doc = q.judge(cfg(), reads([it("research", 7, "status:review")]), now=NOW)
        self.assertEqual(doc["anomalies"][0]["number"], 7)
        self.assertIs(role(doc, "f")["wake"], True)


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
    def test_fixture_run(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "research.jsonl"), "w") as f:
                f.write(json.dumps({"number": 1, "labels": ["owner:d", "status:ready"],
                                    "updated_at": "2026-01-10T00:00:00Z", "pr": False}) + "\n")
            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(main(["queue", "--profile", PROFILE, "--fixture-dir", d]), 0)
        doc = json.loads(buf.getvalue())
        self.assertTrue(doc["dry_run"])
        self.assertIs(role(doc, "d")["wake"], True)
        self.assertFalse(doc["repos"]["harness"]["ok"])       # 試験のデータが無い = 読めない
        self.assertIsNone(role(doc, "g")["wake"])


if __name__ == "__main__":
    unittest.main()
