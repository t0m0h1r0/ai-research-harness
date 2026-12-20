"""#272 の P0（依頼の単位の待ち・全ての待ちの確かめ・相互待ち・同じ行を二度出さない）の再生の試験。

偽の gh の形は test_ops_waits の物（gh api の実物の鍵）に、comments の `id`（gh api の実物のコメントの鍵。数）を足した物。
再生する型（#272 の 4 節）：12-20 の D と B（D の結果 03:18:12Z、B の待ちの記録 03:18:50Z）・相互待ち・--add の待ち・
同じ行の再送・取得の失敗・正常な長い計算・正常なユーザーの判断待ち。
"""
import datetime as dt
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_ops_waits as W  # noqa: E402  （クラスを名で取り込まない：同じ試験を二度数えない）

R = "ccd-two-phase#482"            # 相手の形（研究のリポジトリの新しい名）
K = "basilisk-cupy#482"            # 偽の資料の鍵（test_ops_waits は旧い名の鍵で持つ）
T1220 = dt.datetime(2026, 12, 20, 3, 18, 50, tzinfo=dt.timezone.utc)


def ci(i, who, body, at, assoc="OWNER"):
    d = W.c(who, body, at, assoc)
    d["id"] = i
    return d


class Base(W.WaitsTests):
    """test_ops_waits の偽の世界だけを借りる（そこの試験は、ここでは流さない）。"""


for _n in dir(W.WaitsTests):
    if _n.startswith("test_"):
        setattr(Base, _n, None)


class P0Tests(Base):
    def lines(self, *extra, at=T1220 + dt.timedelta(minutes=5)):
        code, out = self.main("check", "--lines", *extra, at=at)
        return code, [x for x in out.splitlines() if x.strip()]

    def rows_at(self, at=T1220 + dt.timedelta(minutes=5)):
        code, out = self.main("check", "--json", at=at)
        return code, {r["role"]: r for r in json.loads(out)}

    # P0-1：依頼のコメントの ID の後の答えを読む
    def test_1220_result_before_the_wait_is_seen_with_after(self):
        """12-20 の再生：B の頼み（id 100）→ D の結果（id 101、03:18:12Z）→ B の待ちの記録（03:18:50Z）。"""
        self.issues[K] = {"state": "open"}
        self.comments[K] = [ci(100, "B 総監督", "D への頼み：定理の確かめ", "2026-12-20T02:00:00Z"),
                            ci(101, "D 設計", "B 100 への結果：成る", "2026-12-20T03:18:12Z")]
        # 今までの読み（待ちの始まりの時刻の後だけ）：見落とす。既知の失敗の型の再現（対照）
        self.main("set", "b", "ask", R, "--by", "d", at=T1220)
        _, r = self.rows_at()
        self.assertEqual(r["b"]["state"], "待っている")
        # 依頼の ID の後を読む：結果が待ちの記録より前に出ていても、済み
        code, out = self.main("set", "b", "ask", R, "--by", "d", "--after", "100", at=T1220)
        self.assertEqual(code, 0, out)
        _, r = self.rows_at()
        self.assertEqual(r["b"]["state"], "済んでいる（動かす）")
        self.assertEqual(r["b"]["done_at"], "2026-12-20T03:18:12Z")        # 実際に済んだ時刻は D の結果の時刻

    def test_after_counts_only_comments_after_the_request(self):
        self.issues[K] = {"state": "open"}
        self.comments[K] = [ci(90, "D 設計", "前の別の結果", "2026-12-20T01:00:00Z"),
                            ci(100, "B 総監督", "D への頼み", "2026-12-20T02:00:00Z")]
        self.main("set", "b", "ask", R, "--by", "d", "--after", "100", at=T1220)
        _, r = self.rows_at()
        self.assertEqual(r["b"]["state"], "待っている")                    # 頼みの前の D の物は答えでない
        self.comments[K].append(ci(130, "D 設計", "B 100 への答え", "2026-12-20T03:30:00Z"))
        _, r = self.rows_at(T1220 + dt.timedelta(hours=1))
        self.assertEqual(r["b"]["state"], "済んでいる（動かす）")

    def test_ask_with_after_counts_only_answers_naming_the_request(self):
        """#273 E の所見 2（実の #482 の型）：流す前の線・別の頼みへの投稿では済みにしない。済んだ時刻は最初の答え。"""
        self.issues[K] = {"state": "open"}
        self.comments[K] = [ci(100, "B 総監督", "E への頼み", "2026-12-20T03:00:00Z"),
                            ci(101, "E 品質保証", "#482 B 100（測り直し）：**「流す前の線」**", "2026-12-20T03:48:22Z"),
                            ci(102, "E 品質保証", "B 1000 の別の頼みへの線", "2026-12-20T03:50:00Z")]
        self.main("set", "b", "ask", R, "--by", "e", "--after", "100", at=T1220)
        _, r = self.rows_at(T1220 + dt.timedelta(hours=1))
        self.assertEqual(r["b"]["state"], "待っている")                    # 線は数えない・1000 は別の数
        self.comments[K] += [ci(103, "E 品質保証", "B 100 への結果", "2026-12-20T04:10:42Z"),
                             ci(104, "E 品質保証", "別の頼みへの線", "2026-12-20T04:18:17Z"),
                             ci(105, "E 品質保証", "B 100 の足し", "2026-12-20T04:30:00Z")]
        _, r = self.rows_at(T1220 + dt.timedelta(hours=2))
        self.assertEqual(r["b"]["state"], "済んでいる（動かす）")
        self.assertEqual(r["b"]["done_at"], "2026-12-20T04:10:42Z")        # 最初の答えの時刻

    def test_interim_line_is_not_an_answer_without_after(self):
        self.issues[K] = {"state": "open"}
        self.main("set", "b", "ask", R, "--by", "e", at=T1220)
        self.comments[K] = [ci(101, "E 品質保証", "頼みの「流す前の線」", "2026-12-20T03:30:00Z")]
        _, r = self.rows_at(T1220 + dt.timedelta(hours=1))
        self.assertEqual(r["b"]["state"], "待っている")

    def test_ask_without_after_done_time_is_the_first_answer(self):
        self.issues[K] = {"state": "open"}
        self.main("set", "b", "ask", R, "--by", "e", at=T1220)
        self.comments[K] = [ci(101, "E 品質保証", "答え", "2026-12-20T03:30:00Z"),
                            ci(102, "E 品質保証", "後の投稿", "2026-12-20T04:30:00Z")]
        _, r = self.rows_at(T1220 + dt.timedelta(hours=2))
        self.assertEqual(r["b"]["done_at"], "2026-12-20T03:30:00Z")

    def test_user_decider_line_starts_with_b(self):
        """#273 E の所見 4：行の頭は役割の 1 文字。ユーザーの判断は B が上げる。"""
        self.issues[K] = {"state": "open"}
        self.comments[K] = [ci(100, "C 監修", "頼み", "2026-12-20T02:00:00Z"),
                            ci(101, "F 研究執行", "C 100 への答え", "2026-12-20T02:30:00Z")]
        self.main("set", "c", "ask", R, "--by", "f", "--after", "100", "--decider", "user", at=T1220)
        _, ls = self.lines()
        self.assertIn("b\tGitHub のキューを確認：ccd-two-phase#482（c の待っていたほかの役割への頼みが済んだ。判断者はユーザー（B が上げる）。"
                      "c は判断の後に waits.py clear c）", ls)
        self.assertFalse([x for x in ls if x.startswith("user")])

    def test_after_must_exist_and_name_one_target(self):
        self.issues[K] = {"state": "open"}
        self.issues["ai-research-harness#1"] = {"state": "open"}
        self.comments[K] = [ci(100, "B 総監督", "頼み", "2026-12-20T02:00:00Z")]
        code, out = self.main("set", "b", "ask", R, "ai-research-harness#1", "--by", "d", "--after", "100")
        self.assertEqual(code, 1)
        self.assertIn("--after", out)
        for bad in ("x1", "-3", "0"):
            code, out = self.main("set", "b", "ask", R, "--by", "d", "--after", bad)
            self.assertEqual(code, 1, bad)
        code, out = self.main("set", "a", "job", "file:/nonexistent/mark", "--after", "100")
        self.assertEqual(code, 1)                                            # 計算の終わりには依頼のコメントが無い
        # 依頼のコメントが相手の Issue に無い：済みにも「待っている」にもせず、読めない（打ち間違いを黙って通さない）
        self.main("set", "b", "ask", R, "--by", "d", "--after", "999", at=T1220)
        code, r = self.rows_at()
        self.assertEqual(code, 1)
        self.assertEqual(r["b"]["state"], "読めない（GitHub か相手の形）")

    def test_after_on_verdict_approval_assign(self):
        self.issues[K] = {"state": "open"}
        self.comments[K] = [ci(100, "F 研究執行", "割り当て：D は順 9", "2026-12-20T01:00:00Z"),
                            ci(110, "G 基盤開発", "確かめの頼み", "2026-12-20T02:00:00Z"),
                            ci(111, "C 監修", "判定：OK", "2026-12-20T02:10:00Z"),
                            ci(112, "E 品質保証", "判定：OK", "2026-12-20T02:20:00Z")]
        self.main("set", "g", "verdict", R, "--after", "110", at=T1220)
        self.main("set", "d", "assign", R, "--after", "110", at=T1220)
        _, r = self.rows_at()
        self.assertEqual(r["g"]["state"], "済んでいる（動かす）")             # 依頼の後の C・E の判定
        self.assertEqual(r["d"]["state"], "待っている")                    # 依頼の前の割り当ては数えない

    # 判断者（B 7880017471）
    def test_decider_default_is_the_role_and_explicit_decider_gets_the_line(self):
        self.issues[K] = {"state": "open"}
        self.comments[K] = [ci(100, "D 設計", "結果を出した。B の判断を頼む", "2026-12-20T02:00:00Z"),
                            ci(101, "F 研究執行", "D 100 を受けた", "2026-12-20T02:30:00Z")]
        self.main("set", "d", "ask", R, "--by", "f", "--after", "100", "--decider", "b", at=T1220)
        with open(os.path.join(self.work, ".arh-waits", "d.json")) as f:
            rec = json.load(f)
        self.assertEqual((rec["after"], rec["decider"]), (100, "b"))
        _, ls = self.lines()
        self.assertIn("b\tGitHub のキューを確認：ccd-two-phase#482（d の待っていたほかの役割への頼みが済んだ。判断者は b。"
                      "d は判断の後に waits.py clear d）", ls)
        self.main("set", "c", "ask", R, "--by", "f", at=T1220 - dt.timedelta(hours=2))
        with open(os.path.join(self.work, ".arh-waits", "c.json")) as f:
            self.assertNotIn("decider", json.load(f))                          # 省いた時は記録の形を替えない（今までの記録と同じ）
        _, r = self.rows_at()
        self.assertEqual(r["c"]["decider"], "c")                               # 省いた時の判断者は、待ちを置いた役割
        for bad in ("x", "bc", "B"):
            code, _ = self.main("set", "c", "ask", R, "--by", "f", "--decider", bad)
            self.assertEqual(code, 1, bad)
        code, _ = self.main("set", "c", "ask", R, "--by", "f", "--decider", "user")
        self.assertEqual(code, 0)                                              # ユーザーの判断

    # P0-2：--add の待ちも読む
    def test_check_reads_added_waits(self):
        self.pr("ai-research-harness#243")
        self.pr("ai-research-harness#245", merged=True)
        self.main("set", "g", "verdict", "ai-research-harness#243", at=T1220)
        self.main("set", "g", "merge", "ai-research-harness#245", "--add", at=T1220)
        _, r = self.rows_at()
        self.assertEqual(r["g"]["state"], "待っている")                    # 最初の待ち（今まで通り）
        self.assertEqual([(m["on"], m["state"]) for m in r["g"]["more"]],
                         [(["ai-research-harness#245"], "済んでいる（動かす）")])
        _, ls = self.lines()
        self.assertIn("g\tGitHub のキューを確認：ai-research-harness#245（待っていたマージが済んだ。waits.py clear g --on "
                      "ai-research-harness#245 の後に続きを）", ls)
        self.assertFalse([x for x in ls if "#243" in x])

    # P0-3：相互待ち・循環待ち
    def test_1220_mutual_wait_without_after_is_detected(self):
        """12-20 の型を今までの読みで置いた時：d は b の判断を、b は d の結果を、同じ #482 で待つ。"""
        self.issues[K] = {"state": "open"}
        self.comments[K] = [ci(101, "D 設計", "結果", "2026-12-20T03:18:12Z")]
        self.main("set", "d", "ask", R, "--by", "b", at=T1220 - dt.timedelta(seconds=30))
        self.main("set", "b", "ask", R, "--by", "d", at=T1220)
        code, ls = self.lines()
        self.assertIn("*\t相互待ち（同じ相手）：b→d→b（ccd-two-phase#482）。判断者 b・d に知らせる", ls)
        _, r = self.rows_at()
        self.assertEqual(r["b"]["cycle"], ["b→d→b（ccd-two-phase#482）"])
        self.assertEqual(r["d"]["cycle"], ["b→d→b（ccd-two-phase#482）"])
        code, out = self.main("check", at=T1220 + dt.timedelta(minutes=5))
        self.assertIn("- 相互待ち（同じ相手）：b→d→b（ccd-two-phase#482）", out)

    def test_1220_with_after_is_not_a_mutual_wait(self):
        """依頼の ID で置けば、b の待ちは済み（b が動く番）で、相互待ちではない。"""
        self.issues[K] = {"state": "open"}
        self.comments[K] = [ci(100, "B 総監督", "頼み", "2026-12-20T02:00:00Z"),
                            ci(101, "D 設計", "B 100 への結果", "2026-12-20T03:18:12Z")]
        self.main("set", "d", "ask", R, "--by", "b", "--after", "101", at=T1220 - dt.timedelta(seconds=30))
        self.main("set", "b", "ask", R, "--by", "d", "--after", "100", at=T1220)
        _, ls = self.lines()
        self.assertFalse([x for x in ls if "相互待ち" in x])
        self.assertIn("b\tGitHub のキューを確認：ccd-two-phase#482（待っていたほかの役割への頼みが済んだ。waits.py clear b の後に続きを）", ls)

    def test_three_role_cycle_across_kinds_and_targets(self):
        self.pr("ai-research-harness#300")
        self.issues[K] = {"state": "open"}
        self.issues["ai-research-harness#1"] = {"state": "open"}
        self.main("set", "a", "verdict", "ai-research-harness#300", "--by", "c", at=T1220)      # a → c
        self.main("set", "c", "ask", R, "--by", "f", at=T1220)                                  # c → f
        self.main("set", "f", "ask", "ai-research-harness#1", "--by", "a", at=T1220)            # f → a
        _, ls = self.lines()
        self.assertIn("*\t相互待ち（別の相手：疑い）：a→c→f→a（ai-research-harness#300・ccd-two-phase#482・"
                      "ai-research-harness#1）。判断者 a・c・f に知らせる", ls)

    def test_normal_waits_are_not_cycles(self):
        """正常な長い計算・正常なユーザーの判断待ち・片道の待ちは、相互待ちにしない（誤検出の対照）。"""
        mark = os.path.join(self.work, "running.done")
        self.issues[K] = {"state": "open"}
        self.pr("ai-research-harness#300")
        self.main("set", "a", "job", "file:" + mark, at=T1220)
        self.main("set", "b", "user", R, at=T1220)
        self.main("set", "g", "verdict", "ai-research-harness#300", at=T1220)
        self.main("set", "c", "ask", R, "--by", "a", at=T1220)                                  # c → a、a は計算を待つだけ
        _, ls = self.lines()
        self.assertFalse([x for x in ls if "相互待ち" in x])
        _, r = self.rows_at()
        self.assertFalse(any(r[x].get("cycle") for x in "abcdefg"))

    def test_unreadable_waits_make_the_cycle_check_incomplete(self):
        self.issues[K] = {"state": "open"}
        self.main("set", "d", "ask", R, "--by", "b", at=T1220)
        self.main("set", "b", "ask", R, "--by", "d", at=T1220)
        self.raise_on = "issues/482"
        code, ls = self.lines()
        self.assertEqual(code, 1)
        self.assertFalse([x for x in ls if x.startswith("*\t相互待ち（")])        # 読めた待ちが無ければ、閉路は無い
        self.assertIn("*\t相互待ちの確かめは不完全（読めない待ち：b・d）", ls)    # 「無い」とは言わない

    def test_readable_cycle_is_kept_when_another_wait_is_unreadable(self):
        """読めた待ちだけの閉路は、ほかの役割の待ちが読めなくても出す。読めない分は不完全の行で残す。"""
        self.issues[K] = {"state": "open"}
        self.issues["ai-research-harness#9"] = {"state": "open"}
        self.main("set", "d", "ask", R, "--by", "b", at=T1220)
        self.main("set", "b", "ask", R, "--by", "d", at=T1220)
        self.main("set", "e", "ask", "ai-research-harness#9", "--by", "g", at=T1220)
        self.raise_on = "issues/9"
        code, ls = self.lines()
        self.assertEqual(code, 1)
        self.assertIn("*\t相互待ち（同じ相手）：b→d→b（ccd-two-phase#482）。判断者 b・d に知らせる", ls)
        self.assertIn("*\t相互待ちの確かめは不完全（読めない待ち：e）", ls)

    def test_answered_reviewer_is_not_an_edge(self):
        """#273 E の V4：C が今の head に判定を出し、E がまだ。C が b に頼み中でも、b→c→b の閉路にしない（辺は E だけ）。"""
        head = "551a9f8" + "0" * 33
        self.pr("ai-research-harness#300", head=head)
        self.issues[K] = {"state": "open"}
        self.comments["ai-research-harness#300"] = [ci(5, "C 監修", "判定：OK 551a9f8", "2026-12-20T03:00:00Z")]
        self.main("set", "b", "verdict", "ai-research-harness#300", at=T1220)
        self.main("set", "c", "ask", R, "--by", "b", at=T1220)
        _, ls = self.lines()
        self.assertFalse([x for x in ls if "相互待ち（" in x])
        self.main("set", "e", "ask", R, "--by", "b", at=T1220)                   # まだ答えていない E への辺は残る
        _, ls = self.lines()
        self.assertIn("*\t相互待ち（別の相手：疑い）：b→e→b（ai-research-harness#300・ccd-two-phase#482）。判断者 b・e に知らせる", ls)
        self.issues["ai-research-harness#9"] = {"state": "open"}                  # ask の --by の複数も、答えた役割は外す
        self.comments["ai-research-harness#9"] = [ci(7, "D 設計", "答え", "2026-12-20T03:30:00Z")]
        self.main("set", "a", "ask", "ai-research-harness#9", "--by", "d,f", at=T1220)
        self.main("set", "d", "ask", R, "--by", "a", at=T1220)
        _, ls = self.lines()
        self.assertFalse([x for x in ls if "a→d" in x])

    def test_first_wait_line_does_not_clear_added_waits(self):
        """#273 E の V9：最初の待ちが済んだ行の命令は、足した（まだの）待ちを消さない形。待ちが 1 つの時は今まで通り。"""
        self.pr("ai-research-harness#245", merged=True)
        self.pr("ai-research-harness#246")
        self.pr("ai-research-harness#247", merged=True)
        self.main("set", "g", "merge", "ai-research-harness#245", "ai-research-harness#247", at=T1220)
        self.main("set", "g", "merge", "ai-research-harness#246", "--add", at=T1220)
        _, ls = self.lines()
        g = [x for x in ls if x.startswith("g\t")]
        self.assertEqual(g, ["g\tGitHub のキューを確認：ai-research-harness#245・ai-research-harness#247（待っていたマージが済んだ。"
                             "waits.py clear g --on ai-research-harness#245・waits.py clear g --on ai-research-harness#247 の後に続きを）"])
        self.main("clear", "g", "--on", "ai-research-harness#246")
        _, ls = self.lines()
        self.assertIn("g\tGitHub のキューを確認：ai-research-harness#245・ai-research-harness#247（待っていたマージが済んだ。"
                      "waits.py clear g の後に続きを）", ls)

    # 同じ行を二度出さない（F 7880018544 の 2・3）
    def test_record_does_not_repeat_the_same_line(self):
        self.pr("ai-research-harness#245", merged=True)
        self.pr("ai-research-harness#246")
        self.main("set", "g", "merge", "ai-research-harness#245", at=T1220)
        self.main("set", "c", "merge", "ai-research-harness#246", at=T1220)
        _, ls1 = self.lines("--record")
        self.assertTrue([x for x in ls1 if x.startswith("g\t")])
        _, ls2 = self.lines("--record", at=T1220 + dt.timedelta(minutes=30))
        self.assertFalse([x for x in ls2 if x.startswith("g\t")])                 # 同じ待ちの同じ状態は出さない
        self.pulls["ai-research-harness#246"]["merged"] = True                     # 状態が替わった物は出す
        self.pulls["ai-research-harness#246"]["merged_at"] = "2026-12-20T03:40:00Z"
        _, ls3 = self.lines("--record", at=T1220 + dt.timedelta(minutes=60))
        self.assertTrue([x for x in ls3 if x.startswith("c\t")])
        self.assertFalse([x for x in ls3 if x.startswith("g\t")])
        _, ls4 = self.lines(at=T1220 + dt.timedelta(minutes=90))                   # 記録しない読み：今まで通り全てを出す
        self.assertTrue([x for x in ls4 if x.startswith("g\t")])
        self.main("set", "g", "merge", "ai-research-harness#245", at=T1220 + dt.timedelta(minutes=100))   # 新しい待ち
        _, ls5 = self.lines("--record", at=T1220 + dt.timedelta(minutes=110))
        self.assertTrue([x for x in ls5 if x.startswith("g\t")])                   # 新しい待ちは別の物


if __name__ == "__main__":
    unittest.main()
