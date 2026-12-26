"""tools/ops/ghview.py（出力を絞る）と tools/ops/queue_status.py（F の定型の確かめ）の試験。偽の API（GitHub に届かない）。"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import old_team  # noqa: E402,F401  前の役の文字の試験
import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
OPS = os.path.join(HERE, "..", "tools", "ops")
sys.path.insert(0, OPS)


def load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(OPS, f"{name}.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


gv = load("ghview")
qs = load("queue_status")
HEAD = "635dcff" + "a" * 33


def com(i, body, t="2026-12-02T10:00:00Z", assoc="OWNER", updated=None):
    return {"id": i, "body": body, "created_at": t, "updated_at": updated or t, "author_association": assoc}


class GhViewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.seen = os.path.join(self.tmp.name, "seen.json")
        long_body = ("【E 品質保証】head x：判定：要修正\n本文の頭の印。" + ("説明の文。" * 300) + "\n=== K1 ABORT step=token-file ===\n"
                     + "重要 2 は要修正のまま\n" + "後の文。" * 50)
        self.comments = [com(1, "【C 監修】最初"), com(2, long_body), com(3, "【G 基盤開発】直した", updated="2026-12-02T11:00:00Z")]

    def api(self, path):
        if path.endswith("/comments?per_page=100"):
            return self.comments
        if "/pulls/" in path:
            return {"head": {"sha": HEAD}, "base": {"ref": "main"}, "merged_at": None, "mergeable_state": "clean"}
        return {"title": "題", "state": "open", "labels": [{"name": "owner:c"}], "pull_request": {}}

    def run_gv(self, *extra):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = gv.main(["7", "--repo", "o/r", "--seen", self.seen, "--out", self.tmp.name, *extra], api=self.api)
        return rc, out.getvalue()

    def test_first_read_truncates_and_keeps_failure_lines(self):
        rc, out = self.run_gv("--max", "200")
        self.assertEqual(rc, 0)
        self.assertIn(f"PR：head={HEAD} base=main", out)
        self.assertIn("コメント：3 件", out)
        self.assertIn("（切り詰めた：全文", out)
        self.assertIn("！=== K1 ABORT step=token-file ===", out)          # 切り詰めの外の失敗の行も落とさない
        self.assertIn("！重要 2 は要修正のまま", out)                        # 要修正の語の行も（E の #141）
        self.assertIn("本文の頭の印。", out)                                # 1 行目の後の本文の頭を出す（E の #141）
        self.assertNotIn("後の文。後の文。", out)
        self.assertIn("編集あり", out)
        self.assertLess(len(out), 1500)

    def test_each_failure_word_beyond_the_cut_is_kept(self):
        # 失敗の語のそれぞれを、切り詰めの外に 1 行ずつ置き、全て出ることを確かめる（E の #141：語ごとの試験）
        words = ["要修正", "不成立", "NG", "ABORT", "FAIL", "Error", "Traceback", "差し戻し"]
        for w in words:
            with self.subTest(word=w):
                self.comments = [com(1, "【C 監修】頭\n" + "埋め。" * 400 + f"\n行の {w} の印\n" + "後。" * 50)]
                os.path.exists(self.seen) and os.unlink(self.seen)
                _, out = self.run_gv("--max", "100")
                self.assertIn(f"！行の {w} の印", out)
        self.comments = [com(1, "【C 監修】頭\n" + "埋め。" * 400 + "\n普通の行\n")]
        os.unlink(self.seen)
        _, out = self.run_gv("--max", "100")
        self.assertNotIn("！普通の行", out)                                  # 失敗の語の無い行は出さない

    def test_second_read_shows_only_new_comments(self):
        self.run_gv()
        self.comments.append(com(4, "【F 研究執行】新しい"))
        _, out = self.run_gv()
        self.assertIn("前回の後のコメント：1 件（全 4 件）", out)
        self.assertIn("新しい", out)
        self.assertNotIn("最初", out)
        _, out = self.run_gv("--all")
        self.assertIn("最初", out)

    def test_edit_of_an_older_comment_is_shown_again(self):
        # 前回より前のコメントが、その後に編集された時も出す（E の #141 の軽微）
        self.run_gv()
        self.comments[0] = com(1, "【C 監修】最初（判定を直した）", updated="2026-12-02T12:00:00Z")
        _, out = self.run_gv()
        self.assertIn("前回の後のコメント：1 件（全 3 件）", out)
        self.assertIn("判定を直した", out)
        _, out = self.run_gv()
        self.assertIn("前回の後のコメント：0 件", out)

    def test_old_seen_format_is_read(self):
        with open(self.seen, "w") as f:
            json.dump({"o/r#7": 2}, f)
        _, out = self.run_gv()
        self.assertIn("前回の後のコメント：1 件（全 3 件）", out)

    def test_full_writes_everything_and_file_has_all(self):
        _, out = self.run_gv("--full")
        self.assertIn("後の文。後の文。", out)
        self.assertNotIn("切り詰めた", out)
        with open(os.path.join(self.tmp.name, "o_r_7.json")) as f:
            self.assertEqual(len(json.load(f)["comments"]), 3)

    def test_api_failure_does_not_update_seen(self):
        def broken(path):
            raise RuntimeError("down")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(gv.main(["7", "--seen", self.seen, "--out", self.tmp.name], api=broken), 1)
        self.assertFalse(os.path.exists(self.seen))


class QueueStatusTests(unittest.TestCase):
    NOW = 1764680400.0          # 2025-12-02T13:00:00Z の頃の固定の時刻

    def item(self, n, labels, pr=False, updated="2025-12-02T12:00:00Z"):
        it = {"number": n, "title": f"題 {n}", "labels": [{"name": l} for l in labels], "updated_at": updated}
        if pr:
            it["pull_request"] = {}
        return it

    def run_qs(self, items, prs=None, comments=None):
        prs, comments = prs or {}, comments or {}

        def api(path):
            if "/issues?state=open" in path:
                return items
            n = int(path.split("/")[-1].split("?")[0]) if "/pulls/" in path else int(path.split("/")[-2])
            return prs[n] if "/pulls/" in path else comments.get(n, [])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            qs.main(["--repo", "o/r"], api=api, now=self.NOW)
        return out.getvalue().splitlines()

    def pr(self, base="main"):
        return {"state": "open", "head": {"sha": HEAD}, "base": {"ref": base}, "labels": []}

    def test_merge_ready_and_stale_needs_labels(self):
        ok = [com(1, f"【C 監修】`{HEAD}`：判定：OK", "2025-12-02T11:00:00Z"),
              com(2, f"【E 品質保証】`{HEAD}`：判定：OK", "2025-12-02T11:01:00Z")]
        items = [self.item(5, ["owner:c", "status:review", "needs:e"], pr=True), self.item(6, ["owner:f"], pr=True)]
        pr5, pr6 = self.pr(), self.pr()
        pr5["labels"] = [{"name": "needs:e"}]
        lines = self.run_qs(items, {5: pr5, 6: pr6}, {5: ok, 6: ok})
        self.assertIn("ラベル：needs:e が残るが E は OK", lines[0])
        self.assertNotIn("マージ可", lines[0])
        self.assertIn("マージ可", lines[1])

    def test_label_shape_and_stale(self):
        items = [self.item(7, ["status:review"], pr=False, updated="2025-12-01T20:00:00Z"),
                 self.item(8, ["owner:a", "owner:f"])]
        lines = self.run_qs(items)
        self.assertIn("ラベル：owner が 0", lines[0])
        self.assertIn("status:review なのに needs が無い", lines[0])
        self.assertIn("止まっている（17 時間）", lines[0])
        self.assertIn("ラベル：owner が 2", lines[1])

    def test_prs_first_and_reviewer_ng_not_ready(self):
        items = [self.item(1, ["owner:f"]), self.item(9, ["owner:c"], pr=True)]
        ng = [com(1, f"【C 監修】`{HEAD}`：判定：要修正"), com(2, f"【E 品質保証】`{HEAD}`：判定：OK")]
        lines = self.run_qs(items, {9: self.pr()}, {9: ng})
        self.assertTrue(lines[0].startswith("PR #9"))
        self.assertNotIn("マージ可", lines[0])

    def test_both_ok_but_base_not_main_is_flagged(self):
        ok = [com(1, f"【C 監修】`{HEAD}`：判定：OK"), com(2, f"【E 品質保証】`{HEAD}`：判定：OK")]
        lines = self.run_qs([self.item(3, ["owner:f"], pr=True)], {3: self.pr(base="other")}, {3: ok})
        self.assertIn("C・E は OK だがマージ可でない", lines[0])

    def test_both_ok_but_not_handed_to_f_is_flagged(self):
        """#232・#233（12-08）：C・E とも今の head で OK なのに owner:c・status:review のまま（#1 G 7527691127 の 2）。"""
        ok = [com(1, f"【C 監修】`{HEAD}`：判定：OK"), com(2, f"【E 品質保証】`{HEAD}`：判定：OK")]
        old = [com(1, "【C 監修】`6e7e234`：判定：OK"), com(2, f"【E 品質保証】`{HEAD}`：判定：OK")]
        items = [self.item(3, ["owner:c", "status:review"], pr=True), self.item(4, ["owner:f", "status:decision"], pr=True),
                 self.item(5, ["owner:c", "status:review"], pr=True), self.item(6, ["owner:f"], pr=True)]
        lines = self.run_qs(items, {n: self.pr() for n in (3, 4, 5, 6)}, {3: ok, 4: ok, 5: old, 6: ok})
        self.assertIn(qs.HANDOVER, lines[0])
        self.assertNotIn(qs.HANDOVER, lines[1])                                  # 付け替え済み
        self.assertNotIn(qs.HANDOVER, lines[2])                                  # C の OK が古い head：まだ渡さない
        self.assertIn(qs.HANDOVER, lines[3])                                     # status:decision が無い
        lines = self.run_qs([self.item(7, ["status:decision"], pr=True)], {7: self.pr()}, {7: ok})
        self.assertIn(qs.HANDOVER, lines[0])                                     # owner:f が無い（実物の #217 の形）


if __name__ == "__main__":
    unittest.main()
