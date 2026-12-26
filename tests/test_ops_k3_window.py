"""tools/ops/k3_window.py（K3 の区間の和の比べ）の試験。gh は偽の run で受ける（本物の GitHub に触れない）。"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import old_team  # noqa: E402,F401  前の役の文字の試験
import importlib.util
import io
import json
import os
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("k3_window", os.path.join(HERE, "..", "tools", "ops", "k3_window.py"))
KW = importlib.util.module_from_spec(spec)
spec.loader.exec_module(KW)
PROFILE = os.path.join(HERE, "fixtures", "project_former.toml")


def ev(event, t, label=None):
    return {"event": event, "created_at": t, "label": label}


class FakeGH:
    """path の前方一致 → 返す行（dict の一覧）。呼び出しを記録する。fail に当たる path は終了 1。"""

    def __init__(self, research_issues, research_open, events, harness_issues=(), harness_open=(), fail=()):
        self.routes = {
            "repos/t0m0h1r0/ccd-two-phase/issues?state=open": research_open,
            "repos/t0m0h1r0/ccd-two-phase/issues?state=all": research_issues,
            "repos/t0m0h1r0/ai-research-harness/issues?state=open": harness_open,
            "repos/t0m0h1r0/ai-research-harness/issues?state=all": harness_issues,
        }
        self.events, self.fail, self.calls = events, fail, []

    def __call__(self, argv, capture_output=True, text=True, timeout=None):
        self.calls.append(argv)
        assert argv[:3] == ["gh", "api", "--paginate"] and "-X" not in argv and argv[4] == "--jq"   # 読み取りだけ
        path = argv[3]
        if any(path.startswith(f) for f in self.fail):
            return subprocess.CompletedProcess(argv, 1, "", "HTTP 502")
        if "/events" in path:
            rows = self.events.get(path.split("/issues/")[1].split("/")[0], [])
        else:
            rows = next(v for k, v in self.routes.items() if path.startswith(k))
        return subprocess.CompletedProcess(argv, 0, "".join(json.dumps(r) + "\n" for r in rows), "")


def issue(n, created, labels=(), pr=True):
    return {"number": n, "created_at": created, "pr": pr, "labels": list(labels)}


class ReplayTests(unittest.TestCase):
    def test_labels_open_close_in_time_order(self):
        evs = [ev("unlabeled", "2026-12-06T03:00:00Z", "needs:c"), ev("labeled", "2026-12-06T02:00:00Z", "needs:c"),
               ev("closed", "2026-12-06T04:00:00Z"), ev("reopened", "2026-12-06T05:00:00Z")]
        self.assertIsNone(KW.replay("2026-12-06T02:00:00Z", evs, "2026-12-06T01:59:59Z"))       # まだ作られていない
        self.assertEqual(KW.replay("2026-12-06T02:00:00Z", evs, "2026-12-06T02:30:00Z")[:2], (True, frozenset({"needs:c"})))
        self.assertEqual(KW.replay("2026-12-06T02:00:00Z", evs, "2026-12-06T03:30:00Z")[:2], (True, frozenset()))
        self.assertFalse(KW.replay("2026-12-06T02:00:00Z", evs, "2026-12-06T04:30:00Z")[0])
        self.assertTrue(KW.replay("2026-12-06T02:00:00Z", evs, "2026-12-06T05:00:00Z")[0])     # 同じ時刻は含む
        self.assertFalse(KW.replay("2026-12-06T02:00:00Z", [ev("merged", "2026-12-06T02:10:00Z")], "2026-12-06T03:00:00Z")[0])


def data_one_short_pr():
    """r#10 は 02:10〜02:20 だけ needs:c、02:25 にマージ。r#11 は owner:c status:review のまま開いている。"""
    research = [issue(10, "2026-12-06T02:05:00Z"), issue(11, "2026-12-06T01:00:00Z", ["owner:c", "status:review"])]
    events = {"10": [ev("labeled", "2026-12-06T02:10:00Z", "needs:c"), ev("unlabeled", "2026-12-06T02:20:00Z", "needs:c"),
                     ev("merged", "2026-12-06T02:25:00Z"), ev("closed", "2026-12-06T02:25:00Z")],
              "11": [ev("labeled", "2026-12-06T01:00:00Z", "owner:c"), ev("labeled", "2026-12-06T01:00:00Z", "status:review")]}
    return FakeGH(research, [research[1]], events)


class WindowTests(unittest.TestCase):
    def test_short_lived_pr_is_in_the_union_not_in_the_end_point(self):
        """第 6 回の型：区間の中で開いて閉じた PR は、終わりの時刻 1 点では見えず、区間の和には入る。"""
        out = io.StringIO()
        with redirect_stdout(out):
            code = KW.main(["--profile", PROFILE, "2026-12-06T02:00:00Z..2026-12-06T03:00:00Z"], run=data_one_short_pr())
        self.assertEqual(code, 0)
        doc = json.loads(out.getvalue())
        self.assertEqual(doc["和"]["c"], ["r10", "r11"])
        self.assertEqual(doc["終わりの時刻の仕事"]["c"], ["r11"])
        self.assertEqual(doc["回"], 13)                     # 5 分（設定の dispatch.interval）ごと、両端を含む
        self.assertEqual(doc["和"]["a"], [])

    def test_step_larger_than_the_window_still_reads_both_ends(self):
        out = io.StringIO()
        with redirect_stdout(out):
            KW.main(["--profile", PROFILE, "--step", "2h", "2026-12-06T02:15:00Z..2026-12-06T03:00:00Z"], run=data_one_short_pr())
        doc = json.loads(out.getvalue())
        self.assertEqual(doc["回"], 2)
        self.assertEqual(doc["和"]["c"], ["r10", "r11"])    # 02:15 に needs:c、03:00 は r11 だけ

    def test_since_defaults_to_the_day_and_later_since_is_refused(self):
        fake = data_one_short_pr()
        with redirect_stdout(io.StringIO()):
            KW.main(["--profile", PROFILE, "2026-12-06T02:00:00Z..2026-12-06T03:00:00Z"], run=fake)
        self.assertTrue(any("since=2026-12-06T00:00:00Z" in c[3] for c in fake.calls))
        err = io.StringIO()
        with redirect_stderr(err):
            code = KW.main(["--profile", PROFILE, "--since", "2026-12-06T02:30:00Z", "2026-12-06T02:00:00Z..2026-12-06T03:00:00Z"],
                           run=data_one_short_pr())
        self.assertEqual(code, 1)
        self.assertIn("--since", err.getvalue())

    def test_open_item_not_updated_since_is_still_replayed(self):
        """E 7453506395 の穴 1：--since より前から更新の無い、開いたままの項目（保留の PR など）も、いま開いている一覧から候補に入る。"""
        old = issue(5, "2026-12-01T00:00:00Z", ["needs:c"])
        research_all = [issue(11, "2026-12-06T01:00:00Z", ["owner:c", "status:review"])]   # since の後の一覧に r#5 は無い
        events = {"5": [ev("labeled", "2026-12-01T00:00:00Z", "needs:c")],
                  "11": [ev("labeled", "2026-12-06T01:00:00Z", "owner:c"), ev("labeled", "2026-12-06T01:00:00Z", "status:review")]}
        fake = FakeGH(research_all, [old, research_all[0]], events)
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(KW.main(["--profile", PROFILE, "2026-12-06T02:00:00Z..2026-12-06T02:10:00Z"], run=fake), 0)
        doc = json.loads(out.getvalue())
        self.assertEqual(doc["和"]["c"], ["r5", "r11"])
        self.assertEqual(doc["終わりの時刻の仕事"]["c"], ["r5", "r11"])

    def test_default_since_is_the_first_start_day_across_days(self):
        """E 7453506395 の穴 2：日をまたぐ区間でも、既定の --since は最初の区間の始めの日の 0 時。"""
        fake = data_one_short_pr()
        with redirect_stdout(io.StringIO()):
            KW.main(["--profile", PROFILE, "2026-12-07T01:00:00Z..2026-12-07T01:05:00Z",          # 最も早い区間を真ん中に
                     "2026-12-05T23:50:00Z..2026-12-06T00:10:00Z", "2026-12-06T05:00:00Z..2026-12-06T05:05:00Z"], run=fake)
        sinces = {c[3].split("since=")[1].split("&")[0] for c in fake.calls if "since=" in c[3]}
        self.assertEqual(sinces, {"2026-12-05T00:00:00Z"})

    def test_read_failure_stops_without_partial_output(self):
        fake = data_one_short_pr()
        fake.fail = ("repos/t0m0h1r0/ccd-two-phase/issues/10/events",)
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = KW.main(["--profile", PROFILE, "2026-12-06T02:00:00Z..2026-12-06T03:00:00Z"], run=fake)
        self.assertEqual((code, out.getvalue()), (1, ""))
        self.assertIn("読めない", err.getvalue())

    def test_bad_window_forms(self):
        for w in ("2026-12-06T02:00:00Z", "2026-12-06T03:00:00Z..2026-12-06T02:00:00Z", "x..y",
                  "2026-12-06T02:00:00Z..2026-12-06T03:00:00Z..2026-12-06T04:00:00Z"):
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(KW.main(["--profile", PROFILE, w], run=data_one_short_pr()), 1, w)


class SelfCheckTests(unittest.TestCase):
    NOW = staticmethod(lambda: datetime(2026, 12, 6, 6, 0, tzinfo=timezone.utc))

    def test_known_answer_matches_and_mismatch_fails(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(KW.main(["--profile", PROFILE, "--self-check"], run=data_one_short_pr(), now=self.NOW), 0)
        self.assertEqual(json.loads(out.getvalue())["既知の答え"], "一致")
        bad = data_one_short_pr()
        bad.routes["repos/t0m0h1r0/ccd-two-phase/issues?state=open"] = [issue(11, "2026-12-06T01:00:00Z", ["owner:c"])]
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(KW.main(["--profile", PROFILE, "--self-check"], run=bad, now=self.NOW), 1)
        self.assertIn("research#11", json.loads(out.getvalue())["違い"][0])

    def test_self_check_with_windows_is_refused(self):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(KW.main(["--profile", PROFILE, "--self-check", "2026-12-06T02:00:00Z..2026-12-06T03:00:00Z"],
                                     run=data_one_short_pr(), now=self.NOW), 1)


if __name__ == "__main__":
    unittest.main()
