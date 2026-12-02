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


def c(who, body, t):
    return {"body": f"【{who} 品質保証】{body}", "created_at": t}


GOOD = [c("C", "`635dcff` の確認：**判定：OK**", "2026-12-02T10:00:00Z"),
        c("E", "PR の再確認（635dcff）：**OK**", "2026-12-02T10:01:00Z")]


class CheckMergeReadyTests(unittest.TestCase):
    def test_both_name_current_head(self):
        ok, lines = cmr.judge(pr(), GOOD)
        self.assertTrue(ok, lines)

    def test_full_hash_also_names_the_head(self):
        ok, _ = cmr.judge(pr(), [c("C", f"{HEAD}：OK", "t1"), c("E", f"{HEAD[:12]}：OK", "t2")])
        self.assertTrue(ok)

    def test_old_head_is_refused(self):
        ok, lines = cmr.judge(pr(), [c("C", "`6e7e234`：OK", "t1"), GOOD[1]])
        self.assertFalse(ok)
        self.assertIn("C：最新の OK が今の head（635dcff）を名指していない", lines)

    def test_latest_comment_decides(self):
        later_fix = c("E", "（635dcff）：**要修正**", "2026-12-02T11:00:00Z")
        ok, lines = cmr.judge(pr(), [later_fix] + GOOD)                  # 並びの順でなく時刻で最新を選ぶ
        self.assertFalse(ok)
        self.assertIn("E：最新のコメントが OK でない", lines)

    def test_needs_label_base_state_and_missing_reviewer_are_refused(self):
        for p, cm in ((pr(labels=["needs:e"]), GOOD), (pr(base="other"), GOOD), (pr(state="closed"), GOOD),
                      (pr(), GOOD[:1])):
            with self.subTest(p=p, n=len(cm)):
                self.assertFalse(cmr.judge(p, cm)[0])

    def test_short_fragment_does_not_count(self):
        ok, _ = cmr.judge(pr(), [c("C", "635dcf：OK", "t1"), GOOD[1]])     # 6 字は名指しに数えない
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
