"""tools/ops/check_merge_ready.py の試験（偽の PR と コメント。gh に届かない）。"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import old_team  # noqa: E402,F401  前の役の文字の試験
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


def checks(path, runs=None, **swap):
    """head の検査の偽の応答。runs が無ければ success の unit が 1 つ。"""
    sha = path.split("/commits/")[1].split("/")[0]
    one = {"name": "unit", "status": "completed", "conclusion": "success", "head_sha": sha, "app": {"slug": "github-actions"}, **swap}
    runs = [one] if runs is None else runs
    return {"total_count": len(runs), "check_runs": runs}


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

    def test_common_rule_with_research_side(self):
        # 研究側 #501（8a0f943）と同じ規則：OK の後は閉じの ** と空白だけ許し、続くのは行末・（・(・。だけ
        for body in ("635dcff 判定：**OK**ではありません", "635dcff 判定：OK、ただし要修正 1 件",
                     "635dcff 判定：OK `635dcff`", "635dcff 判定：OK*", "635dcff 判定：OK 635dcff"):
            with self.subTest(body=body):
                self.assertEqual(cmr.word(c("C", body, "t")["body"]), "unread")
        for body in ("635dcff 判定：OK", "635dcff **判定：OK**", "635dcff 判定：**OK** （重要 0）", "635dcff 判定：OK。",
                     "635dcff 判定：OK(軽微 1)", "635dcff：**判定：OK**（重要 0）"):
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



class MainMergeTests(unittest.TestCase):
    """--merge：確かめた完全な SHA を取り直さずに --match-head-commit に渡す（F 7348321067 の (a)）。gh は偽物。"""

    def gh(self, heads):
        it = iter(heads)

        def fake(path):
            self.reads.append(path)
            if "/check-runs" in path:
                return self.checks(path)
            if path.endswith("/files?per_page=100"):
                return [{"filename": "arh/x.py"}]              # 当たらない場所＝C・E の両方
            if "/pulls/" in path:
                return pr(head=next(it))
            return GOOD
        return fake

    def run_main(self, argv, heads=(HEAD,), rc=0):
        import contextlib
        import io
        import subprocess
        self.reads, self.calls = [], []
        self.checks = getattr(self, "checks", checks)

        def run(a, **kw):
            self.calls.append(a)
            return subprocess.CompletedProcess(a, rc, "", "head changed" if rc else "")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cmr.main(argv, gh=self.gh(list(heads)), run=run)
        return code, out.getvalue()

    def test_merge_passes_the_checked_full_sha_once(self):
        code, out = self.run_main(["136", "--merge"], heads=(HEAD, OLD))   # 2 回目の読みがあれば OLD を返す
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.calls), 1)
        a = self.calls[0]
        self.assertEqual(a[a.index("--match-head-commit") + 1], HEAD)        # 40 字のまま（7 字に縮めない）
        self.assertEqual(len([r for r in self.reads if "/pulls/" in r and not r.endswith("/files?per_page=100")]), 1)  # head を取り直さない
        self.assertIn(HEAD, out)

    def test_unit_not_success_refuses(self):
        def broken(path):
            raise RuntimeError("gh api の失敗")
        other = {"name": "unit", "status": "completed", "conclusion": "success", "app": {"slug": "x"}}
        cases = {
            "失敗": lambda p: checks(p, conclusion="failure"),
            "skipped": lambda p: checks(p, conclusion="skipped"),
            "走行中": lambda p: checks(p, status="in_progress", conclusion=None),
            "読めない": broken,
            "形が違う": lambda p: {"message": "x"},
            "一覧が欠けている": lambda p: {**checks(p), "total_count": 2},
            "検査が無い": lambda p: checks(p, runs=[]),
            "ほかの app の unit だけ": lambda p: checks(p, runs=[{**other, "head_sha": HEAD}]),
            "ほかの head の unit だけ": lambda p: checks(p, head_sha=OLD),
            "1 つは success で 1 つは失敗": lambda p: checks(p, runs=checks(p)["check_runs"] + checks(p, conclusion="failure")["check_runs"]),
        }
        for name, fake in cases.items():
            with self.subTest(name):
                self.checks = fake
                code, out = self.run_main(["136", "--merge"])
                self.assertEqual((code, self.calls), (1, []), out)
                self.assertIn("unit", out)

    def test_unit_is_read_for_the_checked_head(self):
        code, out = self.run_main(["136"])
        self.assertEqual(code, 0, out)
        self.assertEqual([r.split("/commits/")[1].split("/")[0] for r in self.reads if "/check-runs" in r], [HEAD])

    def test_no_merge_without_flag_or_when_refused(self):
        code, out = self.run_main(["136"])
        self.assertEqual((code, self.calls), (0, []))
        self.assertIn(f"確かめた head（完全な SHA）：{HEAD}", out)
        code, _ = self.run_main(["136", "--merge"], heads=("9f00aa1" + "c" * 33,))   # OK が古い head
        self.assertEqual((code, self.calls), (1, []))

    def test_rejected_merge_is_failure(self):
        code, out = self.run_main(["136", "--merge"], rc=1)                    # 確かめの後の push（GitHub が拒む）
        self.assertEqual(code, 1)
        self.assertIn("merge が拒まれた", out)

    def test_short_or_missing_sha_refuses(self):
        for h in ("635dcff", ""):
            with self.subTest(head=h):
                code, _ = self.run_main(["136", "--merge"], heads=(h,))
                self.assertEqual((code, self.calls), (1, []))


if __name__ == "__main__":
    unittest.main()


# 利用者に渡す文の承認の一致（#1 G 7527691127 の 1、F の決め）
import base64  # noqa: E402
import contextlib  # noqa: E402
import hashlib  # noqa: E402
import io  # noqa: E402

TEXT = "貼る文（偽）\n".encode()
FSHA = hashlib.sha256(TEXT).hexdigest()
OTHER = hashlib.sha256(b"x").hexdigest()


def f_ok(body, t="2026-12-02T11:00:00Z", assoc="OWNER", edited_at=None):
    d = {"body": f"【F 研究執行】{body}", "created_at": t, "author_association": assoc}
    if edited_at:
        d["updated_at"] = edited_at
    return d


APPROVED = [c("C", f"{HEAD[:7]} 判定：OK。文書 SHA-256 `{FSHA}`", "2026-12-02T10:00:00Z"),
            c("E", f"{HEAD} 判定：OK（SHA-256 {FSHA}）", "2026-12-02T10:01:00Z"),
            f_ok(f"**承認します**：head `{HEAD}` の文、SHA-256 `{FSHA}`")]


class ApprovalsTests(unittest.TestCase):
    def run_main(self, comments, text=TEXT, head=HEAD):
        def gh(path):
            if "/contents/" in path:
                self.assertIn(f"?ref={head}", path)                             # 今の head のファイルを読む
                return {"content": base64.b64encode(text).decode()}
            if path.endswith("/comments?per_page=100"):
                return comments
            if "/files" in path:
                return [{"filename": "docs/x.md", "status": "modified"}]
            return pr(head=head)

        def run(*a, **k):
            raise AssertionError("merge を流さない")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cmr.main(["235", "--approvals", "docs/x.md"], gh=gh, run=run)
        return code, out.getvalue()

    def test_all_three_name_the_full_sha(self):
        code, out = self.run_main(APPROVED)
        self.assertEqual(code, 0, out)
        self.assertIn("C・E・F が同じ本文（SHA-256 の全桁）を名指す", out)
        self.assertIn("F：最新の承認。SHA-256 の全桁：一致。head：名指す", out)

    def test_short_sha_or_other_value_or_changed_file_is_refused(self):
        cases = {
            "C が頭の 8 字だけ": [c("C", f"{HEAD[:7]} 判定：OK。SHA-256 `{FSHA[:8]}…`", "2026-12-02T10:00:00Z")] + APPROVED[1:],
            "E が違う値": [APPROVED[0], c("E", f"{HEAD} 判定：OK（SHA-256 {OTHER}）", "2026-12-02T10:01:00Z"), APPROVED[2]],
            "F の承認が無い": APPROVED[:2] + [f_ok(f"了解。SHA-256 {FSHA}")],
            "F の承認が編集された": APPROVED[:2] + [f_ok(f"**承認します**：{FSHA}", edited_at="2026-12-02T12:00:00Z")],
            "F の書き手が持ち主でない": APPROVED[:2] + [f_ok(f"**承認します**：{FSHA}", assoc="NONE")],
            "C の OK が古い head": [c("C", f"6e7e234 判定：OK。{FSHA}", "2026-12-02T10:00:00Z")] + APPROVED[1:],
            "F の 1 行目に承認の語が無い": APPROVED[:2] + [f_ok(f"問い：この文でよいか\n承認します、と書く前に聞く。{FSHA}")],
            "SHA-256 がより長い 16 進の一部": [c("C", f"{HEAD[:7]} 判定：OK。`{FSHA}0`", "2026-12-02T10:00:00Z")] + APPROVED[1:],
        }
        for name, comments in cases.items():
            with self.subTest(name):
                code, out = self.run_main(comments)
                self.assertEqual(code, 1, out)
                self.assertIn("そろっていない（流さない・渡さない）", out)
        code, out = self.run_main(APPROVED, text="承認の後に替えた文\n".encode())   # head のファイルが承認の値と違う
        self.assertEqual(code, 1, out)
        self.assertIn("SHA-256 の全桁：無い", out.replace("違う値だけ", "無い"))

    def test_latest_f_approval_decides(self):
        old = f_ok(f"**承認します**：{OTHER}", t="2026-12-02T09:00:00Z")
        code, _ = self.run_main(APPROVED + [old])
        self.assertEqual(code, 0)                                               # 新しい承認が正しい値
        new_wrong = f_ok(f"**承認します**：{OTHER}", t="2026-12-02T12:00:00Z")
        code, _ = self.run_main(APPROVED + [new_wrong])
        self.assertEqual(code, 1)


import contextlib  # noqa: E402
import io  # noqa: E402


class HandoverLineTests(unittest.TestCase):
    """C・E とも OK の後の付け替え漏れを、判定を書いた役割が check_merge_ready で見る（#1 G 7527691127 の 2）。"""
    def run_main(self, labels, comments=None):
        p = pr(labels=labels)

        def gh(path):
            if "/check-runs" in path:
                return checks(path)
            if path.endswith("/comments?per_page=100"):
                return GOOD if comments is None else comments
            if "/files" in path:
                return [{"filename": "docs/x.md", "status": "modified"}]
            return p
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cmr.main(["232"], gh=gh, run=lambda *a, **k: None)
        return out.getvalue()

    def test_line_only_when_not_handed_over(self):
        self.assertIn("owner:f・status:decision でない", self.run_main(["owner:c", "status:review"]))
        self.assertNotIn("owner:f・status:decision でない", self.run_main(["owner:f", "status:decision"]))
        self.assertIn("owner:f・status:decision でない", self.run_main(["owner:f", "status:review"]))      # status だけ違う
        self.assertIn("owner:f・status:decision でない", self.run_main(["owner:c", "status:decision"]))    # owner だけ違う
        one = [c("C", "`6e7e234`：判定：OK", "2026-12-02T10:00:00Z"), GOOD[1]]                      # 片方の OK が古い head
        self.assertNotIn("owner:f・status:decision でない", self.run_main(["owner:c", "status:review"], comments=one))
