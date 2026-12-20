"""#272 の P0-4（B の優先：完了済みの待ち・判断の未処理・期限の超え）の再生の試験。

判断者の判断は、相手の Issue・PR に、済んだ時刻より後に判断者の役割の頭（【X）で書かれたコメント（書き手の限りは今まで通り）。
既読の印・ほかの役割の中継（「B の判断として」）は判断でない。期限は F の (−1b)(iv) の 2 時間（check --deadline-hours、既定 2）。
"""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_ops_waits_p0 as P  # noqa: E402

R, K, ci, T1220 = P.R, P.K, P.ci, P.T1220


def at(h, m=0):
    return T1220 + dt.timedelta(hours=h, minutes=m)


class P04Tests(P.Base):
    def lines(self, *extra, at_=None):
        code, out = self.main("check", "--lines", "--record", *extra, at=at_)
        return code, [x for x in out.splitlines() if x.strip() and "キューが空" not in x]

    def rows_at(self, at_):
        import json
        code, out = self.main("check", "--json", at=at_)
        return code, {r["role"]: r for r in json.loads(out)}

    def b_waits_d(self):
        self.issues[K] = {"state": "open"}
        self.comments[K] = [ci(100, "B 総監督", "D への頼み", "2026-12-20T02:00:00Z"),
                            ci(101, "D 設計", "B 100 への結果", "2026-12-20T03:18:12Z")]
        self.main("set", "b", "ask", R, "--by", "d", "--after", "100", at=T1220)

    def test_1220_undecided_result_is_raised_once_after_the_deadline(self):
        """12-20 の再生：D の結果の後、B が判断しない。済んだ時に 1 回・期限（2 時間）を超えた時に 1 回だけ、判断者 b に出す。"""
        self.b_waits_d()
        _, ls = self.lines(at_=at(0, 5))
        self.assertEqual(ls, ["b\tGitHub のキューを確認：ccd-two-phase#482（待っていたほかの役割への頼みが済んだ。waits.py clear b の後に続きを）"])
        _, ls = self.lines(at_=at(1))
        self.assertEqual(ls, [])                                                       # 同じ状態は出さない
        self.comments[K].append(ci(102, "F 研究執行", "B の判断として受けた（中継）", "2026-12-20T04:00:00Z"))
        _, ls = self.lines(at_=at(2, 30))                                              # 済んでから 2.5 時間：判断者の判断がまだ
        self.assertEqual(ls, ["b\tGitHub のキューを確認：ccd-two-phase#482（結果が来てから 2.5 時間、判断者 b の判断がまだ。"
                              "判断したら waits.py clear b）"])
        _, r = self.rows_at(at(2, 30))
        self.assertEqual((r["b"]["phase"], r["b"]["overdue"]), ("判断がまだ", True))
        _, ls = self.lines(at_=at(3))
        self.assertEqual(ls, [])                                                       # 期限の超えも 1 回だけ

    def test_decision_then_forgotten_clear(self):
        self.b_waits_d()
        self.lines(at_=at(0, 5))
        self.comments[K].append(ci(103, "B 総監督", "判断：受ける", "2026-12-20T03:40:00Z"))
        _, r = self.rows_at(at(1))
        self.assertEqual((r["b"]["phase"], r["b"]["overdue"]), ("判断済み", False))
        _, ls = self.lines(at_=at(1))
        self.assertEqual(ls, [])                                                       # 判断済みで期限の内：出さない
        _, ls = self.lines(at_=at(2, 50))                                              # 判断から 2.5 時間、記録が残る
        self.assertEqual(ls, ["b\tGitHub のキューを確認：ccd-two-phase#482（判断済みから 2.5 時間、待ちの記録が残る。"
                              "waits.py clear b）"])
        self.main("clear", "b", at=at(3))
        _, ls = self.lines(at_=at(3, 10))
        self.assertEqual(ls, [])

    def test_decider_other_than_the_role(self):
        """d は結果を出し、b の判断を待つ（判断者 b）。b の答えが判断。期限の超えは判断者 b に。"""
        self.issues[K] = {"state": "open"}
        self.comments[K] = [ci(101, "D 設計", "結果。B の判断を頼む", "2026-12-20T03:18:12Z"),
                            ci(105, "F 研究執行", "D 101 を受けた", "2026-12-20T03:30:00Z")]
        self.main("set", "d", "ask", R, "--by", "f", "--after", "101", "--decider", "b", at=T1220)
        _, ls = self.lines(at_=at(0, 5))
        self.assertEqual(len(ls), 1)
        self.assertTrue(ls[0].startswith("b\t"))
        _, ls = self.lines(at_=at(2, 30))
        self.assertEqual(ls, ["b\tGitHub のキューを確認：ccd-two-phase#482（d の待っていた結果が来てから 2.3 時間、判断者 b の判断がまだ。"
                              "d は判断の後に waits.py clear d）"])

    def test_user_decider_and_job_are_normal(self):
        """正常なユーザーの判断待ち・正常な長い計算は、期限で知らせない（誤検出の対照）。"""
        self.issues[K] = {"state": "open"}
        self.comments[K] = [ci(100, "B 総監督", "ユーザーに上げた", "2026-12-20T02:00:00Z"),
                            ci(101, "F 研究執行", "B 100 への答え", "2026-12-20T03:00:00Z")]
        self.main("set", "b", "ask", R, "--by", "f", "--after", "100", "--decider", "user", at=T1220)
        mark = os.path.join(self.work, "run.done")
        self.main("set", "a", "job", "file:" + mark, at=T1220)
        self.lines(at_=at(0, 5))
        _, ls = self.lines(at_=at(10))
        self.assertEqual(ls, [])
        _, r = self.rows_at(at(10))
        self.assertEqual(r["b"]["phase"], "ユーザーの判断待ち")
        self.assertFalse(r["b"]["overdue"])
        self.assertEqual(r["a"]["state"], "待っている")
        self.assertFalse(r["a"]["overdue"])

    def test_finished_job_left_waiting(self):
        """完了済みを待ち続けている物：終わりの印が在るのに、期限を超えて待ちが残る（判断は機械で読めない）。"""
        mark = os.path.join(self.work, "run.done")
        self.main("set", "a", "job", "file:" + mark, at=T1220)
        with open(mark, "w") as f:
            f.write("done\n")
        os.utime(mark, (at(0, 1).timestamp(), at(0, 1).timestamp()))
        _, ls = self.lines(at_=at(0, 5))
        self.assertEqual(len(ls), 1)
        _, ls = self.lines(at_=at(2, 30))
        self.assertEqual(ls, [f"a\tGitHub のキューを確認：file:{mark}（済んでから 2.5 時間、待ちの記録が残る。waits.py clear a）"])

    def test_due_hours_on_a_pending_wait(self):
        self.pr("ai-research-harness#300")
        self.main("set", "g", "verdict", "ai-research-harness#300", "--by", "e", "--due-hours", "4", at=T1220)
        _, ls = self.lines(at_=at(3))
        self.assertEqual(ls, [])
        _, ls = self.lines(at_=at(5))
        self.assertEqual(ls, ["e\tGitHub のキューを確認：ai-research-harness#300（g の待ち〔C・E の判定〕が期限 4 時間を超えた：5.0 時間）"])
        _, ls = self.lines(at_=at(6))
        self.assertEqual(ls, [])
        for bad in ("0", "-1", "x", "721"):
            code, _ = self.main("set", "g", "verdict", "ai-research-harness#300", "--due-hours", bad)
            self.assertEqual(code, 1, bad)

    def test_deadline_is_one_number_and_settable(self):
        self.b_waits_d()
        self.lines(at_=at(0, 5))
        _, ls = self.lines("--deadline-hours", "3", at_=at(2, 30))
        self.assertEqual(ls, [])
        _, ls = self.lines("--deadline-hours", "3", at_=at(3, 30))
        self.assertEqual(len(ls), 1)
        code, out = self.main("check", "--deadline-hours", "0")
        self.assertEqual(code, 1)

    def test_unreadable_decision_is_not_undecided(self):
        """判断の読みが失敗した時は「判断がまだ」と言わない（不明）。"""
        self.b_waits_d()
        self.lines(at_=at(0, 5))
        calls = {"n": 0}
        real = self.run_

        def flaky(argv, **kw):
            if argv[-1].endswith("comments?per_page=100"):
                calls["n"] += 1
                if calls["n"] == 2:                                                   # 判断の読み（2 回目のコメントの読み）だけ失敗
                    raise OSError("偽の失敗")
            return real(argv, **kw)
        self.run_ = flaky
        code, r = self.rows_at(at(2, 30))
        self.assertEqual(code, 1)
        self.assertEqual(r["b"]["phase"], "判断は読めない")
        self.assertFalse(r["b"]["overdue"])


if __name__ == "__main__":
    unittest.main()
