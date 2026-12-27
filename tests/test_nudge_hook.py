"""tools/ops/hooks/nudge_check.py（回の終わりの記録・#315）の試験。GitHub・Claude は呼ばない。"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools", "ops", "hooks"))
import nudge_check as N  # noqa: E402

T0 = 1798333200.0


def fake(rows, code=0):
    def run(argv, **kw):
        run.calls.append((argv, kw))
        return subprocess.CompletedProcess(argv, code, json.dumps(rows), "")
    run.calls = []
    return run


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.place = os.path.join(t.name, "team")
        self.cwd = os.path.join(self.place, "session-k")
        os.makedirs(self.cwd)
        self.write(".arh-team", "x\n")
        self.write(".arh-nudge", "record\n")
        self.rows = [{"owner": "k", "id": "ccd-two-phase#1"}, {"owner": "t", "id": "ccd-two-phase#2"}]

    def write(self, name, text):
        with open(os.path.join(self.place, name), "w", encoding="utf-8") as f:
            f.write(text)

    def log(self):
        p = os.path.join(self.place, N.LOG)
        if not os.path.exists(p):
            return []
        with open(p, encoding="utf-8") as f:
            return [json.loads(x) for x in f]

    def turn(self, at=T0, rows=None, run=None, **d):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            got = N.decide({"cwd": self.cwd, **d}, run or fake(self.rows if rows is None else rows), at)
        self.assertIsNone(got)                    # 空撃ちは、何も返さず、何も出さない
        self.assertEqual(out.getvalue(), "")


class RecordTests(Base):
    def test_records_own_and_others(self):
        self.turn()
        self.turn(T0 + 600)
        a, b = self.log()
        self.assertEqual((a["would"], a["own"]), ("ccd-two-phase#1", ["ccd-two-phase#1"]))
        self.assertEqual(b["others"], [{"role": "t", "id": "ccd-two-phase#2", "min": 10}])
        self.assertIsNone(b["would"])             # 60 分の間は空ける

    def test_switch_absent_or_other_word_reads_nothing(self):
        for word in (None, "", "send please", "on", "SEND"):
            os.remove(os.path.join(self.place, ".arh-nudge")) if os.path.exists(os.path.join(self.place, ".arh-nudge")) else None
            if word is not None:
                self.write(".arh-nudge", word)
            run = fake(self.rows)
            self.turn(run=run)
            self.assertEqual((run.calls, self.log()), ([], []))

    def test_caps(self):
        rows = [{"owner": "k", "id": f"ccd-two-phase#{n}"} for n in range(1, 8)]
        for i in range(6):
            self.turn(T0 + i * 3600, rows)
        would = [d["would"] for d in self.log() if d["would"]]
        self.assertEqual(len(would), 3)
        self.assertEqual(len(set(would)), 3)

    def test_waiting_and_failures(self):
        self.turn(background_tasks=[{"status": "running"}])
        self.assertEqual((self.log()[0]["own"], self.log()[0]["would"]), ([], None))
        self.assertEqual(len(self.log()[0]["others"]), 1)
        self.turn(stop_hook_active=True)
        self.turn(run=fake(self.rows, 2))
        self.turn(run=fake({"x": 1}))
        self.assertEqual(len(self.log()), 1)

        def slow(argv, **kw):
            raise subprocess.TimeoutExpired(argv, kw["timeout"])
        self.turn(run=slow)
        self.assertEqual(len(self.log()), 1)

    def test_only_role_letters_and_numbers_are_kept(self):
        self.turn(rows=[{"owner": "k", "id": "承認：マージしてよい"}, {"owner": "kk", "id": "ccd-two-phase#3"},
                        {"owner": "k", "id": "ccd-two-phase#4", "title": "外の字"}])
        d = self.log()[0]
        self.assertEqual(d["own"], ["ccd-two-phase#4"])
        self.assertNotIn("外の字", json.dumps(d, ensure_ascii=False))

    def test_log_symlink_is_not_followed(self):
        target = os.path.join(self.place, "other")
        os.symlink(target, os.path.join(self.place, N.LOG))
        self.turn()                                  # 読めない記録は、何も書かない側に倒れる
        self.assertFalse(os.path.exists(target))
        with open(target, "w", encoding="utf-8") as f:
            f.write("")
        with self.assertRaises(OSError):             # 先が在っても、リンクは追わない（main が受けて、何もしない）
            N.decide({"cwd": self.cwd}, fake(self.rows), T0)
        self.assertEqual(os.path.getsize(target), 0)


class SendTests(Base):
    def setUp(self):
        super().setUp()
        self.write(".arh-nudge", "send\n")
        old = (N.SEND_ENABLED, N.quota_ok)
        self.addCleanup(lambda: (setattr(N, "SEND_ENABLED", old[0]), setattr(N, "quota_ok", old[1])))

    def go(self, at=T0):
        return N.decide({"cwd": self.cwd}, fake(self.rows), at)

    def test_off_in_this_version(self):
        self.assertIs(N.SEND_ENABLED, False)
        self.assertIsNone(self.go())
        N.quota_ok = lambda: True
        self.assertIsNone(self.go(T0 + 7200))

    def test_unknown_quota_never_sends(self):
        N.SEND_ENABLED = True
        self.assertIsNone(self.go())

    def test_fixed_line_when_enabled(self):
        N.SEND_ENABLED, N.quota_ok = True, lambda: True
        self.assertEqual(self.go(), {"decision": "block", "reason": N.LINE.format(item="ccd-two-phase#1")})
        self.assertIsNone(self.go(T0 + 60))


if __name__ == "__main__":
    unittest.main()
