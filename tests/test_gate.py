"""変化が無いときの巡回の省き（#81）の試験。GitHub は偽物だけ（試験の全体で本物の subprocess.run を「呼ばれたら失敗」）。"""

import contextlib
import io
import json
import os
import stat
import subprocess
import tempfile
import unittest
from unittest import mock

from arh import gate
from arh import __main__ as cli

H = 3600.0
NOW = 1_800_000_000.0
A, B = "o/research", "o/harness"


def _no_run(*a, **k):
    raise AssertionError("本物の subprocess.run が呼ばれた")


_net = mock.patch.object(gate.subprocess, "run", _no_run)


def setUpModule():
    _net.start()


def tearDownModule():
    _net.stop()


def iso(t):
    import datetime as dt
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def issue(n, labels, upd=NOW - 60, pr=False):
    return {"number": n, "labels": list(labels), "updated_at": iso(upd), "pr": pr}


class FakeGh:
    """repos/<slug>/issues と pulls の一覧を返す。fail に slug を入れると、その種類の失敗を返す。"""

    def __init__(self, data):
        self.data, self.fail, self.calls = data, {}, []

    def __call__(self, argv, capture_output, text, timeout):
        self.calls.append(argv)
        path = argv[3]
        slug = "/".join(path.split("/")[1:3])
        kind = "pulls" if "/pulls?" in path else "issues"
        mode = self.fail.get((slug, kind))
        if mode == "timeout":
            raise subprocess.TimeoutExpired(argv, timeout)
        if mode == "oserror":
            raise OSError("gh が無い")
        if mode == "exit":
            return subprocess.CompletedProcess(argv, 1, "", "x")
        if mode == "garbage":
            return subprocess.CompletedProcess(argv, 0, "{not json\n", "")
        if mode == "list":
            return subprocess.CompletedProcess(argv, 0, "[1]\n", "")
        rows = self.data[slug][kind]
        return subprocess.CompletedProcess(argv, 0, "".join(json.dumps(r) + "\n" for r in rows), "")


def base():
    return {A: {"issues": [issue(1, ["owner:f", "status:decision"]),
                           issue(2, ["owner:c", "status:review", "needs:c", "needs:e"], pr=True),
                           issue(3, ["owner:a", "status:ready", "priority:p1"])],
                "pulls": [{"number": 2, "sha": "a" * 40}]},
            B: {"issues": [issue(9, ["owner:g", "status:backlog"])], "pulls": []}}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = os.path.join(self.tmp.name, "gate-f.json")
        self.gh = FakeGh(base())

    def check(self, now=NOW, sessions=None, repos=(A, B), heartbeat=6 * H, **kw):
        self.last = gate.check(self.state, list(repos), "f", 12 * H, heartbeat, sessions, now=now, run=self.gh, **kw)
        return self.last

    def ack(self):
        return gate.ack(self.state, self.last["pending_id"])

    def read(self):
        with open(self.state, encoding="utf-8") as f:
            return f.read()

    def settled(self, now=NOW, sessions=None):
        """確認が済んだ状態にする（check → ack）。"""
        self.check(now, sessions)
        self.ack()



class GateTests(Base):
    def test_first_run_wakes_then_no_change_does_not(self):
        r = self.check()
        self.assertEqual((r["wake"], r["reasons"]), (True, ["first-run"]))
        self.ack()
        r = self.check(NOW + 60)
        self.assertEqual((r["wake"], r["reasons"], r["changed"]), (False, [], {}))

    def test_reads_only_numbers_labels_times_and_heads(self):
        self.check()
        for argv in self.gh.calls:                                  # 本文・題名を求めない（R-SEC-6 と同じ）
            self.assertEqual(argv[:3], ["gh", "api", "--paginate"])
            self.assertNotIn("title", argv[-1])
            self.assertNotIn("body", argv[-1])
        self.assertEqual(len(self.gh.calls), 4)                     # リポジトリごとに 2 つの一覧

    def test_each_kind_of_change_wakes(self):
        cases = {
            "needs-label": (lambda d: d[A]["issues"][1]["labels"].remove("needs:c"), "items", f"{A}#2"),
            "owner-moved": (lambda d: d[A]["issues"][2]["labels"].__setitem__(0, "owner:f"), "items", f"{A}#3"),
            "new-issue": (lambda d: d[B]["issues"].append(issue(10, ["owner:f", "status:ready"])), "items", f"{B}#10"),
            "closed": (lambda d: d[A]["issues"].pop(2), "items", f"{A}#3"),
            "owner-f-comment": (lambda d: d[A]["issues"][0].__setitem__("updated_at", iso(NOW)), "watched", f"{A}#1"),
            "pr-push": (lambda d: d[A]["pulls"][0].__setitem__("sha", "b" * 40), "heads", f"{A}#2"),
        }
        for name, (mut, part, item) in cases.items():
            with self.subTest(name):
                if os.path.exists(self.state):
                    os.unlink(self.state)
                self.gh = FakeGh(base())
                self.settled()
                mut(self.gh.data)
                r = self.check(NOW + 60)
                self.assertTrue(r["wake"])
                self.assertIn(f"changed:{part}", r["reasons"])
                self.assertIn(item, r["changed"][part])

    def test_doing_comment_wakes_but_unrelated_comment_does_not(self):
        self.gh.data[A]["issues"][2]["labels"] = ["owner:a", "status:doing"]
        self.settled()
        self.gh.data[A]["issues"][1]["updated_at"] = iso(NOW)       # owner:c の review への書き込み（札は同じ）
        self.assertFalse(self.check(NOW + 60)["wake"])
        self.gh.data[A]["issues"][2]["updated_at"] = iso(NOW)       # status:doing の相談
        r = self.check(NOW + 60)
        self.assertEqual(r["changed"], {"watched": [f"{A}#3"]})

    def test_stale_crossing_wakes_once(self):
        hb = 48 * H                                                 # heartbeat と分けて見る
        self.check(heartbeat=hb)
        self.ack()
        self.assertFalse(self.check(NOW + 11.9 * H, heartbeat=hb)["wake"])        # まだ止まっていない
        r = self.check(NOW + 12.1 * H, heartbeat=hb)                             # 更新から 12 時間を超えた
        self.assertEqual(r["reasons"], ["changed:stale"])
        self.assertEqual(r["changed"]["stale"], [f"{A}#1", f"{A}#2", f"{A}#3"])  # backlog（B#9）は数えない
        self.ack()
        self.assertFalse(self.check(NOW + 13 * H, heartbeat=hb)["wake"])          # 止まったままは繰り返さない

    def test_unreadable_time_counts_as_stale(self):
        self.settled()
        self.gh.data[A]["issues"][0]["updated_at"] = "x"
        r = self.check(NOW + 60)
        self.assertIn(f"{A}#1", r["changed"]["stale"])

    def test_heartbeat(self):
        self.settled()
        self.assertFalse(self.check(NOW + 6 * H)["wake"])
        r = self.check(NOW + 6 * H + 1)
        self.assertEqual(r["reasons"], ["heartbeat"])

    def test_check_without_ack_keeps_waking(self):
        # 確認が途中で失敗して ack しなければ、次の check でもまた起こす
        self.settled()
        self.gh.data[A]["pulls"][0]["sha"] = "c" * 40
        self.assertTrue(self.check(NOW + 60)["wake"])
        self.assertTrue(self.check(NOW + 120)["wake"])

    def test_ack_takes_the_snapshot_of_check_not_of_now(self):
        # 確認の途中にほかの担当が変えた物を、確かめずに確認済みにしない
        self.settled()
        self.gh.data[A]["pulls"][0]["sha"] = "d" * 40
        self.check(NOW + 60)
        self.gh.data[A]["issues"][1]["labels"] = ["owner:f", "status:decision"]   # 確認の途中の変化
        self.ack()
        r = self.check(NOW + 120)
        self.assertTrue(r["wake"])
        self.assertEqual(r["changed"]["items"], [f"{A}#2"])
        self.assertNotIn("heads", r["changed"])                     # 確認した push は繰り返さない

    def test_old_pending_is_not_acked_after_an_unread_check(self):
        # 起こした回の確認が失敗 → 次の回は読めない → ack しても、前の保留を確認済みにしない（C の重要、PR #82）
        self.settled()
        self.gh.data[A]["issues"][2]["labels"][0] = "owner:f"
        first = self.check(NOW + 60)
        self.assertTrue(first["wake"])                              # 確認が失敗して ack しない
        self.gh.fail = {(A, "issues"): "exit"}
        self.assertFalse(self.check(NOW + 120)["pending"])
        with self.assertRaises(gate.GateError):
            gate.ack(self.state, first["pending_id"])               # 古い保留は消えている
        self.gh.fail = {}
        r = self.check(NOW + 180)
        self.assertTrue(r["wake"])                                  # 確認していない変化をまだ起こす
        self.assertIn(f"{A}#3", r["changed"]["items"])

    def test_old_pending_is_not_acked_after_a_check_that_failed(self):
        # セッションの表が読めず誤りで終わった check の後も、前の保留は残らない
        self.settled()
        self.gh.data[A]["pulls"][0]["sha"] = "e" * 40
        first = self.check(NOW + 60)
        with self.assertRaises((OSError, ValueError, gate.GateError)):
            self.check(NOW + 120, sessions_path=os.path.join(self.tmp.name, "missing.json"))
        with self.assertRaises(gate.GateError):
            gate.ack(self.state, first["pending_id"])
        self.assertTrue(self.check(NOW + 180)["wake"])

    def test_ack_needs_the_pending_id_of_the_check_it_confirms(self):
        # 確認の途中に別の check が流れたら、最初の check の番号の ack は誤り（C の軽微・E の Minor 1、PR #82）
        self.settled()
        self.gh.data[A]["pulls"][0]["sha"] = "f" * 40
        first = self.check(NOW + 60)
        self.gh.data[A]["issues"][1]["labels"] = ["owner:f", "status:decision"]   # 2 回目だけが見る変化
        second = self.check(NOW + 90)
        self.assertNotEqual(first["pending_id"], second["pending_id"])
        with self.assertRaises(gate.GateError) as cm:
            gate.ack(self.state, first["pending_id"])
        self.assertIn("番号が違う", str(cm.exception))
        r = self.check(NOW + 120)
        self.assertTrue(r["wake"])                                  # どちらも確認済みにならない
        self.assertIn(f"{A}#2", r["changed"]["heads"])

    def test_unread_wakes_and_writes_no_pending(self):
        self.settled()
        before = self.read()
        for mode in ("timeout", "oserror", "exit", "garbage", "list"):
            for kind in ("issues", "pulls"):
                with self.subTest(mode=mode, kind=kind):
                    self.gh.fail = {(A, kind): mode}
                    r = self.check(NOW + 60)
                    self.assertTrue(r["wake"])
                    self.assertIn("unread", r["reasons"])
                    self.assertEqual(r["unread"], [A])
                    self.assertFalse(r["pending"])
                    self.assertEqual(self.read(), before)                   # 保留を書かない
        self.gh.fail = {}

    def test_bad_rows_are_unread(self):
        self.settled()
        for bad in ({"number": "x", "labels": [], "updated_at": "", "pr": False}, {"labels": []}):
            with self.subTest(bad=bad):
                self.gh = FakeGh(base())
                self.gh.data[A]["issues"].append(bad)
                self.assertEqual(self.check(NOW + 60)["unread"], [A])
        self.gh = FakeGh(base())
        self.gh.data[A]["pulls"][0]["sha"] = "not-a-sha"
        self.assertEqual(self.check(NOW + 60)["unread"], [A])

    def test_ack_needs_pending(self):
        with self.assertRaises(gate.GateError):
            gate.ack(self.state, "0" * 16)                          # check の前
        self.settled()
        with self.assertRaises(gate.GateError):
            gate.ack(self.state, self.last["pending_id"])           # 2 回目（保留は使った）
        self.gh.fail = {(B, "issues"): "exit"}
        r = self.check(NOW + 60)
        self.assertIsNone(r["pending_id"])
        with self.assertRaises(gate.GateError):
            gate.ack(self.state, "0" * 16)                          # 読めなかった回

    def test_invalid_state_wakes(self):
        for text in ("{not json", json.dumps({"version": 99}), json.dumps([1]),
                     json.dumps({"version": 1, "acked": {"at": "x", "snap": {}}})):
            with self.subTest(text=text):
                with open(self.state, "w", encoding="utf-8") as f:
                    f.write(text)
                r = self.check()
                self.assertEqual(r["reasons"], ["state-invalid"])
                self.ack()                                # 壊れた物は、読めた状態で置き直す
                self.assertFalse(self.check(NOW + 60)["wake"])

    def test_repo_set_change_wakes(self):
        self.settled()
        r = self.check(NOW + 60, repos=(A,))
        self.assertTrue(r["wake"])
        self.assertTrue(any("リポジトリの増減" in x for x in r["changed"]["items"]))

    def test_sessions_newly_stopped_wake(self):
        self.settled(sessions=[])
        self.assertFalse(self.check(NOW + 60, sessions=[])["wake"])
        r = self.check(NOW + 60, sessions=["e"])
        self.assertEqual(r["changed"], {"sessions": ["e"]})
        self.ack()
        self.assertFalse(self.check(NOW + 120, sessions=["e"])["wake"])          # 止まったままは繰り返さない
        self.assertFalse(self.check(NOW + 120, sessions=None)["wake"])           # 表を渡さない回は比べない

    def test_state_file_is_private_and_replaced_whole(self):
        self.check()
        self.assertEqual(stat.S_IMODE(os.stat(self.state).st_mode), 0o600)
        self.assertEqual([x for x in os.listdir(self.tmp.name) if x.startswith(".gate-")], [])

    def test_bad_repo_names(self):
        for repos in ([], ["noslash"], ["a/b/c"]):
            with self.assertRaises(gate.GateError):
                gate.check(self.state, repos, "f", H, H, run=self.gh)

    def test_load_sessions(self):
        p = os.path.join(self.tmp.name, "s.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"c": "working", "e": "failed", "d": "blocked"}, f)
        self.assertEqual(gate.load_sessions(p, ("failed", "blocked")), ["d", "e"])
        with open(p, "w", encoding="utf-8") as f:
            json.dump(["e"], f)
        with self.assertRaises(gate.GateError):
            gate.load_sessions(p, ("failed",))


class CliTests(Base):
    def cli(self, *args):
        buf = io.StringIO()
        with mock.patch.object(gate.subprocess, "run", self.gh), contextlib.redirect_stdout(buf), \
                contextlib.redirect_stderr(io.StringIO()):
            rc = cli.main(["gate", *args])
        return rc, buf.getvalue()

    def test_exit_codes(self):
        args = ["check", "--state", self.state, "--repo", A, "--repo", B, "--role", "f"]
        rc, out = self.cli(*args)
        self.assertEqual(rc, 0)
        o = json.loads(out)
        self.assertEqual(o["reasons"], ["first-run"])
        self.assertEqual(self.cli("ack", "--state", self.state, "--pending", "0" * 16)[0], 2)   # 番号が違う
        self.assertEqual(self.cli("ack", "--state", self.state, "--pending", o["pending_id"])[0], 0)
        rc, out = self.cli(*args)
        self.assertEqual(rc, 3)                                    # 変化が無い：省いてよい
        pid = json.loads(out)["pending_id"]
        self.assertEqual(self.cli("ack", "--state", self.state, "--pending", pid)[0], 0)
        self.assertEqual(self.cli("ack", "--state", self.state, "--pending", pid)[0], 2)   # 保留が無い
        self.assertNotEqual(self.cli(*args, "--sessions", os.path.join(self.tmp.name, "none.json"))[0], 3)
        self.assertEqual(self.cli(*args, "--stale", "12x")[0], 2)
        self.assertEqual(self.cli("check", "--state", self.state, "--repo", "bad", "--role", "f")[0], 2)

    def test_sessions_file(self):
        p = os.path.join(self.tmp.name, "s.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"e": "failed"}, f)
        args = ["check", "--state", self.state, "--repo", A, "--role", "f", "--sessions", p]
        pid = json.loads(self.cli(*args)[1])["pending_id"]
        self.cli("ack", "--state", self.state, "--pending", pid)
        self.assertEqual(self.cli(*args)[0], 3)
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"e": "failed", "c": "blocked"}, f)
        rc, out = self.cli(*args)
        self.assertEqual((rc, json.loads(out)["changed"]), (0, {"sessions": ["c"]}))


class NetTests(unittest.TestCase):
    def test_default_run_is_the_net(self):
        with tempfile.TemporaryDirectory() as d, self.assertRaises(AssertionError):
            gate.check(os.path.join(d, "s.json"), [A], "f", H, H)


if __name__ == "__main__":
    unittest.main()
