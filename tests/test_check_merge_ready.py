"""tools/ops/check_merge_ready.py の試験（偽の PR と コメント。gh に届かない）。"""
import importlib.util
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("cmr", os.path.join(HERE, "..", "tools", "ops", "check_merge_ready.py"))
cmr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cmr)
HEAD = "635dcff" + "a" * 33
OLD = "6e7e234" + "b" * 33


def pr(labels=(), state="open", base="main", head=HEAD):
    return {"state": state, "base": {"ref": base}, "head": {"sha": head}, "labels": [{"name": n} for n in labels]}


def c(who, body, t, assoc="OWNER"):
    return {"body": f"【{who} 品質保証】{body}", "created_at": t, "author_association": assoc}


GOOD = [c("C", "harness #136 head `635dcff`：**判定：OK**（重要 0）", "2026-12-02T10:00:00Z"),
        c("E", "PR の再確認（635dcff）：判定：OK", "2026-12-02T10:01:00Z")]


class CheckMergeReadyTests(unittest.TestCase):
    def test_both_name_current_head(self):
        ok, lines = cmr.judge(pr(), GOOD)
        self.assertTrue(ok, lines)

    def test_full_hash_also_names_the_head(self):
        ok, _ = cmr.judge(pr(), [c("C", f"{HEAD}：判定：OK", "t1"), c("E", f"{HEAD[:12]} 判定：**OK**", "t2")])
        self.assertTrue(ok)

    def test_old_head_is_refused(self):
        ok, lines = cmr.judge(pr(), [c("C", "`6e7e234`：判定：OK", "t1"), GOOD[1]])
        self.assertFalse(ok)
        self.assertIn("C：最新の OK の 1 行目が今の head（635dcff）を名指していない", lines)

    def test_latest_verdict_decides(self):
        later_fix = c("E", "（635dcff）：**判定：要修正**", "2026-12-02T11:00:00Z")
        ok, lines = cmr.judge(pr(), [later_fix] + GOOD)                  # 並びの順でなく時刻で最新を選ぶ
        self.assertFalse(ok)
        self.assertIn("E：最新の判定が OK でない（NG）", lines)

    def test_ok_after_new_push_needs_retake(self):
        # 新しい push の後：前の head への OK は、今の head の OK にならない
        ok, _ = cmr.judge(pr(head="9f00aa1" + "c" * 33), GOOD)
        self.assertFalse(ok)

    def test_needs_label_base_state_and_missing_reviewer_are_refused(self):
        for p, cm in ((pr(labels=["needs:e"]), GOOD), (pr(base="other"), GOOD), (pr(state="closed"), GOOD),
                      (pr(), GOOD[:1])):
            with self.subTest(p=p, n=len(cm)):
                self.assertFalse(cmr.judge(p, cm)[0])

    def test_short_fragment_does_not_count(self):
        ok, _ = cmr.judge(pr(), [c("C", "635dcf：判定：OK", "t1"), GOOD[1]])     # 6 字は名指しに数えない
        self.assertFalse(ok)

    def test_c_examples_from_review(self):
        # C の #137 7347985845 の表：1・2 行目は拒み、3・4 行目は表のとおり
        t = "2026-12-02T12:00:00Z"
        rows = [("harness #137 head `635dcff` の確認\n\n**判定：要修正**（重要 1）。ほかは OK です。", False),
                ("head `635dcff`：まだ OK ではありません（再確認中）", False),         # ハッシュあり＝判定のコメント、読めない
                ("head `635dcff`（候補 (ii) は不成立の確認）：**判定：OK**", True),
                ("head `635dcff`：**判定：要修正**", False)]
        for body, want in rows:
            with self.subTest(body=body):
                ok, lines = cmr.judge(pr(), [c("C", body, t), GOOD[1]])
                self.assertEqual(ok, bool(want), (body, lines))

    def test_not_ok_words_after_verdict_are_refused(self):
        for body in ("635dcff 判定：保留", "635dcff 判定：不成立", "635dcff 判定：NG", "635dcff 判定：差し戻し",
                     "635dcff 判定：OK ではない", "635dcff 判定：OK になる前",
                     "635dcff 判定：OKです", "635dcff 判定：取り下げ（前の 判定：OK は撤回）", "判定：要修正\n635dcff 判定：OK",
                     "635dcff 判定：OK ただし条件つき"):
            with self.subTest(body=body):
                self.assertFalse(cmr.judge(pr(), [c("C", body, "2026-12-02T12:00:00Z")] + GOOD)[0])

    def test_head_on_another_line_does_not_count(self):
        ok, _ = cmr.judge(pr(), [c("C", "**判定：OK**\n\nhead は 635dcff", "t1"), GOOD[1]])
        self.assertFalse(ok)

    def test_ok_word_without_verdict_marker_does_not_count(self):
        for body in ("635dcff：**OK**", "635dcff の経過：試験は OK だった", "635dcff は OK（ほか無し）"):
            with self.subTest(body=body):
                self.assertFalse(cmr.judge(pr(), [c("C", body, "t1"), GOOD[1]])[0])

    def test_progress_comment_after_ok_does_not_hide_it(self):
        # 「判定」の語もハッシュも無い引き継ぎの連絡は、判定に数えない（#501 と同じ）
        ok, lines = cmr.judge(pr(), GOOD + [c("C", "追いの確かめを始めた（OK になったら書く）", "2026-12-02T13:00:00Z")])
        self.assertTrue(ok, lines)

    def test_later_comment_with_hash_but_no_first_line_verdict_blocks(self):
        # E の #137 7348160262 の重要 1：1 行目に判定の語が無く、2 行目以降に引用の「判定：OK <head>」→ 読めない＝拒む
        body = "`635dcff` 要修正（重要 1）\n前回の 判定：OK `635dcff` は取り下げ"
        ok, lines = cmr.judge(pr(), GOOD + [c("E", body, "2026-12-02T13:00:00Z")])
        self.assertFalse(ok)
        self.assertIn("E：最新の判定が OK でない（読めない）", lines)
        body2 = "`635dcff` の再確認\n前回の **判定：OK**（`635dcff`）は取り下げ"        # 2 行目が OK の形でも読まない
        self.assertEqual(cmr.word(c("E", body2, "t")["body"]), "unread")
        self.assertFalse(cmr.judge(pr(), GOOD + [c("E", body2, "2026-12-02T13:00:00Z")])[0])
        ok, _ = cmr.judge(pr(), GOOD + [c("C", "経過\n\n**判定：要修正**", "2026-12-02T13:00:00Z")])   # 2 行目の要修正
        self.assertFalse(ok)

    def test_common_rule_reads_ok_before_listed_marks(self):
        # 研究側（#501）と同じ規則：OK の直後が「（ ( 。 、 * `」なら OK と読む。下の 2 つは規則の上で OK になる
        # （両方の道具で同じ。変えるなら規則を両方で変える：#137 の答えに記録）
        for body in ("635dcff 判定：**OK**ではありません", "635dcff 判定：OK、ただし要修正 1 件"):
            with self.subTest(body=body):
                self.assertEqual(cmr.word(c("C", body, "t")["body"]), "ok")

    def test_middle_of_head_does_not_name_it(self):
        # E の試験の穴 1：head の頭でない 7 字は名指しに数えない
        mid = HEAD[10:17]
        ok, _ = cmr.judge(pr(), [c("C", f"`{mid}`：判定：OK", "t1"), GOOD[1]])
        self.assertFalse(ok)

    def test_only_owner_member_collaborator_count(self):
        # E の重要 2：公開のリポジトリでは誰でも【C…と書ける。書き手の立場を見る
        for a in ("NONE", "CONTRIBUTOR", "FIRST_TIME_CONTRIBUTOR", None):
            with self.subTest(assoc=a):
                self.assertFalse(cmr.judge(pr(), [c("C", "635dcff：**判定：OK**", "t1", assoc=a), GOOD[1]])[0])
        late = c("E", "635dcff：判定：要修正", "2026-12-02T14:00:00Z", assoc="NONE")   # 部外者の要修正も数えない
        self.assertTrue(cmr.judge(pr(), GOOD + [late])[0])
        for a in ("MEMBER", "COLLABORATOR"):
            self.assertTrue(cmr.judge(pr(), [c("C", "635dcff：**判定：OK**", "t1", assoc=a), GOOD[1]])[0])


if __name__ == "__main__":
    unittest.main()
