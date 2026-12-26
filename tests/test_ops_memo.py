"""tools/ops/memo.py（v0.5 の作業の紙の雛形と確かめ）・role.py start の添え・preserve の許す一覧の 1 行の試験。"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import old_team  # noqa: E402,F401  前の役の文字の試験
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools", "ops"))
spec = importlib.util.spec_from_file_location("memo", os.path.join(HERE, "..", "tools", "ops", "memo.py"))
MM = importlib.util.module_from_spec(spec)
spec.loader.exec_module(MM)
import preserve  # noqa: E402
import role  # noqa: E402


class MemoTests(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="arh-memo-test-")
        self.addCleanup(shutil.rmtree, self.work, True)
        self.p = os.path.join(self.work, "session-g", "handover", "now.md")
        os.makedirs(os.path.dirname(self.p))

    def main(self, *args):
        out = io.StringIO()
        code = MM.main(["--work", self.work, *args], out=out)
        rows = {x.split(" | ")[0][2:]: x.split(" | ")[1].rstrip(" |") for x in out.getvalue().splitlines()
                if x.startswith("| ") and not x.startswith(("| 項目", "| ---"))}
        return code, rows, out.getvalue()

    def test_template_has_the_four_headings(self):
        code, _, out = self.main("template")
        self.assertEqual(code, 0)
        for h in MM.HEADINGS:
            self.assertIn(h + "\n", out)

    def test_check(self):
        code, r, _ = self.main("check", "g")
        self.assertEqual((code, r["作業の紙"]), (0, "無い（memo.py template の雛形で、役割が書く）"))
        with open(self.p, "w") as f:
            f.write(MM.TEMPLATE)
        code, r, _ = self.main("check", "g")
        self.assertEqual(code, 0)
        self.assertEqual(r["作業の紙"], f"在る（{len(MM.TEMPLATE.splitlines())} 行）")
        self.assertEqual((r["4 つの見出し（在る無しだけ。中身の質は役割が見る）"], r["認証の形の門"], r["今の待ちの記録の始め"], r["止めた印の時刻"]),
                         ("在る", "当たらない", "無い", "無い"))
        with open(self.p, "w") as f:                                            # 見出しが欠け、40 行を超える：知らせるだけ
            f.write("# 今の仕事\n" + "x\n" * 45)
        code, r, _ = self.main("check", "g")
        self.assertEqual(code, 0)
        self.assertEqual(r["作業の紙"], "在る（46 行）。40 行を超えている")
        self.assertEqual(r["4 つの見出し（在る無しだけ。中身の質は役割が見る）"], "無い物：次の具体の 1 手・実験の状態・途中の考え")
        d = os.path.join(self.work, ".arh-waits")
        os.makedirs(d)
        with open(os.path.join(d, "g.json"), "w") as f:
            json.dump({"kind": "user", "since": "2026-12-07T10:00:00Z", "on": []}, f)
        os.makedirs(os.path.join(self.work, ".arh-roles"))
        open(os.path.join(self.work, ".arh-roles", "g.stopped.json"), "w").close()
        code, r, _ = self.main("check", "g")
        self.assertEqual(r["今の待ちの記録の始め"], "2026-12-07T10:00:00Z")
        self.assertNotEqual(r["止めた印の時刻"], "無い")

    def test_credential_shape_stops_and_link_is_not_read(self):
        with open(self.p, "w") as f:
            f.write(MM.TEMPLATE + "token=ghp_" + "a" * 36 + "\n")
        code, r, out = self.main("check", "g")
        self.assertEqual(code, 1)                                               # 保全の全体が止まるので、先に知らせる
        self.assertTrue(r["認証の形の門"].startswith("当たる："))
        self.assertNotIn("a" * 36, out)                                         # 値は出さない
        os.remove(self.p)
        other = os.path.join(self.work, "other.md")
        with open(other, "w") as f:
            f.write(MM.TEMPLATE)
        os.symlink(other, self.p)
        code, r, _ = self.main("check", "g")
        self.assertEqual((code, r["作業の紙"]), (1, "読めない（リンクか）"))
        self.assertIn("の 1 文字", self.main("check", "x")[2])

    def test_too_big_is_not_read(self):
        with open(self.p, "wb") as f:
            f.truncate(MM.MAX_FILE + 1)                                        # 保全の上限を 1 バイト超える
        code, r, _ = self.main("check", "g")
        self.assertEqual((code, r["作業の紙"]), (1, f"大きい（{MM.MAX_FILE + 1} バイト。保全は {MM.MAX_FILE} バイトを超える物を写さない）"))
        with open(self.p, "wb") as f:
            f.truncate(MM.MAX_FILE)                                            # ちょうど上限は読む
        code, r, _ = self.main("check", "g")
        self.assertTrue(r["作業の紙"].startswith("在る"), r)

    def test_preserve_takes_only_now_md(self):
        with open(self.p, "w") as f:
            f.write(MM.TEMPLATE)
        with open(os.path.join(os.path.dirname(self.p), "20261207T100000Z-screen.log"), "w") as f:
            f.write("画面\n")                                                    # 画面の記録は写さない
        files, _ = preserve.extra(self.work)
        names = [rel for _, rel in files]
        self.assertIn("extra/session-g/handover/now.md", names)
        self.assertFalse([n for n in names if n.endswith("screen.log")])


if __name__ == "__main__":
    unittest.main()


class WaitLineTests(MemoTests):
    """#1 B 7529187349：待ち・判定・承認・マージの行は、確かめ先（#番号）を持つ。無い行が在れば check が止まる（終了 1）。"""
    def test_wait_lines_need_a_reference(self):
        with open(self.p, "w") as f:
            f.write(MM.TEMPLATE.replace("（どの Issue・PR で、何をするか。1〜3 行）",
                                        "1. #243 の F の承認待ち\n2. C・E の判定を待つ\n3. 稽古を流す"))
        code, r, _ = self.main("check", "g")
        self.assertEqual(code, 1)
        self.assertIn("無い行：", r["待ち・判定・承認・マージの行の確かめ先（Issue・PR の番号）"])
        n = MM.TEMPLATE.splitlines().index("（どの Issue・PR で、何をするか。1〜3 行）") + 2   # 「2. C・E の判定を待つ」の行
        self.assertIn(f"無い行：{n}（", r["待ち・判定・承認・マージの行の確かめ先（Issue・PR の番号）"])
        self.assertEqual(r["頭の注（待ちの行は書いた時の物）"], "在る")

    def put_waits(self, *targets):
        d = os.path.join(self.work, ".arh-waits")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "g.json"), "w") as f:
            json.dump({"role": "g", "kind": "merge", "on": list(targets), "since": "2026-12-08T10:00:00Z", "note": ""}, f)

    def test_all_wait_lines_with_references_pass_and_headings_are_not_lines(self):
        self.put_waits("ai-research-harness#243", "ai-research-harness#245")
        with open(self.p, "w") as f:
            f.write("# 今の仕事（判定待ちの物）\n- #243 の承認待ち\n- ai-research-harness#245 のマージ待ち\n> 引用の判定\n"
                    "# 次の具体の 1 手\n- 稽古\n# 実験の状態\n無い\n# 途中の考え\n無い\n")
        code, r, _ = self.main("check", "g")
        self.assertEqual(code, 0, r)
        self.assertEqual(r["待ち・判定・承認・マージの行の確かめ先（Issue・PR の番号）"], "全ての行に在る")
        self.assertEqual(r["頭の注（待ちの行は書いた時の物）"], "無い（memo.py template の 1 行目を足す）")   # 知らせるだけ

    def test_each_word_alone_needs_a_reference_and_the_list_is_cut_at_20(self):
        """#246 E 7529515347：語ごとに単独で効く事と、無い行の表示を 20 件で切る事。"""
        for word_line in ("C の承認を受ける", "マージする", "待ちのまま", "判定を見る"):
            with self.subTest(word_line):
                with open(self.p, "w") as f:
                    f.write("# 今の仕事\n" + word_line + "\n")
                code, r, _ = self.main("check", "g")
                self.assertEqual(code, 1)
                self.assertIn("無い行：2（", r["待ち・判定・承認・マージの行の確かめ先（Issue・PR の番号）"])
        with open(self.p, "w") as f:
            f.write("# 今の仕事\n" + "".join(f"待ち {i}\n" for i in range(25)))
        code, r, _ = self.main("check", "g")
        cell = r["待ち・判定・承認・マージの行の確かめ先（Issue・PR の番号）"]
        self.assertIn("無い行：" + "・".join(str(n) for n in range(2, 22)) + "（", cell)    # 先頭の 20 件
        self.assertNotIn("・22", cell)

    def test_paper_only_waits_stop(self):
        """その 96 の (c)：「待ち」の行の #番号 が待ちの記録に無ければ止める（足した待ちも数える）。"""
        body = "# 今の仕事\n- #243 の承認待ち\n- #248 の判定待ち\n- #230 はマージ済み（記録）\n"
        with open(self.p, "w") as f:
            f.write(body)
        self.put_waits("ai-research-harness#243")
        code, r, _ = self.main("check", "g")
        self.assertEqual(code, 1)
        self.assertEqual(r["紙だけに在る待ち（待ちの記録に無い #番号 の「待ち」の行）"],
                         "在る行：3（waits.py set … --add で記録に置き、紙は指しだけに）")       # 「待ち」の無い行は数えない
        with open(os.path.join(self.work, ".arh-waits", "g.more.json"), "w") as f:
            json.dump([{"role": "g", "kind": "verdict", "on": ["ai-research-harness#248"], "since": "2026-12-08T10:00:00Z",
                        "note": "", "by": "ce"}], f)
        code, r, _ = self.main("check", "g")
        self.assertEqual(code, 0, r)
        self.assertEqual(r["紙だけに在る待ち（待ちの記録に無い #番号 の「待ち」の行）"], "無い")

    def test_paper_only_waits_reading_rules(self):
        """#252 E の Minor：読みの規則を固定する。"""
        K = "紙だけに在る待ち（待ちの記録に無い #番号 の「待ち」の行）"
        self.put_waits("ai-research-harness#243")
        cases = {
            "番号が 2 つで 1 つが記録に在る（1 つでも在れば通す）": ("# 今の仕事\n- #243・#999 の判定待ち\n", "無い"),
            "見出しの行は数えない": ("# #999 の待ち\n", "無い"),
            "引用の行は数えない": ("> #999 の待ち\n", "無い"),
            "「待ち」の語の無い行は数えない": ("# 今の仕事\n- #999 の判定が来た\n", "無い"),
            "番号の無い「待ち」の行は、紙だけの待ちには数えない（確かめ先の無い行で止める）": ("# 今の仕事\n- 判定待ち\n", "無い"),
        }
        for name, (body, want) in cases.items():
            with self.subTest(name):
                with open(self.p, "w") as f:
                    f.write(body)
                code, r, _ = self.main("check", "g")
                self.assertEqual(r[K], want, r)
        with open(self.p, "w") as f:
            f.write("# 今の仕事\n" + "".join(f"- #{900 + i} の待ち\n" for i in range(25)))
        code, r, _ = self.main("check", "g")
        self.assertEqual(code, 1)
        self.assertIn("在る行：" + "・".join(str(n) for n in range(2, 22)) + "（", r[K])                 # 先頭の 20 件
        self.assertNotIn("・22", r[K])

    def test_template_starts_with_the_head_note(self):
        self.assertTrue(MM.TEMPLATE.startswith(MM.HEAD_NOTE + "\n"))


class MovedTests(unittest.TestCase):
    """索引の削りの照らし（#1 G 7527691127 の 3、F の決め）。偽の記憶の場所だけを読む。"""
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="arh-memo-moved-")
        self.addCleanup(shutil.rmtree, self.d, True)
        self.mem = os.path.join(self.d, "memory")
        os.makedirs(self.mem)
        for n in ("a.md", "b.md", "c.md", "d.md", "e.md"):
            open(os.path.join(self.mem, n), "w").close()
        self.before = os.path.join(self.d, "before.md")
        self.write(self.before, "- [A](a.md) — 共通\n- [B](b.md) — G の行\n- [C](c.md) — A の行\n- [D](d.md) — 外した行\n"
                   "- [E](e.md) — 文を替えて移した\n本文の行（索引の行でない）\n")
        self.write(os.path.join(self.mem, "MEMORY.md"), "- [A](a.md) — 共通\n- [G の記憶の一覧](g-role-memory-list.md) — 指す 1 行\n")
        self.write(os.path.join(self.mem, "g-role-memory-list.md"), "---\nname: g\n---\n- [B](b.md) — G の行\n")
        self.write(os.path.join(self.mem, "a-role-memory-list.md"), "- [C](c.md) — A の行\n- [E](e.md) — 文を替えた\n")

    def write(self, p, t):
        with open(p, "w", encoding="utf-8") as f:
            f.write(t)

    def run_moved(self):
        out = io.StringIO()
        code = MM.main(["--work", self.d, "moved", self.before, "--memory", self.mem], out=out)
        return code, out.getvalue()

    def test_moved_lines_are_found_and_others_are_named(self):
        code, out = self.run_moved()
        self.assertEqual(code, 1)                                              # D・E は一覧に同じ文で無い
        self.assertIn("| b.md | 一覧に同じ文で在る（g-role-memory-list.md） |", out)
        self.assertIn("| c.md | 一覧に同じ文で在る（a-role-memory-list.md） |", out)
        self.assertIn("| d.md | どこにも同じ文で無い（まとめた・外した行なら、表で名指す） |", out)
        self.assertIn("| e.md | どこにも同じ文で無い", out)                       # 文を替えた移しは、同じ文でない
        self.assertNotIn("| a.md |", out)                                      # 索引に残る行は出さない
        self.assertIn("== 前の索引から外れた行：4", out)

    def test_reworded_in_index_and_moved_to_another_file(self):
        self.write(os.path.join(self.mem, "MEMORY.md"), "- [A](a.md) — 共通\n- [D](d.md) — 文を縮めた\n")
        self.write(os.path.join(self.mem, "e.md"), "本体\n- [E](e.md) — 文を替えて移した\n")   # 役割の本体へ移した
        code, out = self.run_moved()
        self.assertIn("| d.md | 索引に残る（同じリンク先。文を替えた） |", out)
        self.assertIn("| e.md | ほかの記憶のファイルに同じ文で在る（e.md） |", out)
        self.assertIn("| b.md | 一覧に同じ文で在る（g-role-memory-list.md） |", out)
        self.assertEqual(code, 0, out)                                           # どこにも無い行が無い

    def test_all_moved_verbatim_passes_and_a_lost_file_fails(self):
        self.write(self.before, "- [A](a.md) — 共通\n- [B](b.md) — G の行\n- [C](c.md) — A の行\n")
        code, out = self.run_moved()
        self.assertEqual(code, 0, out)
        os.remove(os.path.join(self.mem, "b.md"))                              # 移したが、リンク先のファイルが消えた
        code, out = self.run_moved()
        self.assertEqual(code, 1)
        self.assertIn("リンク先のファイルが無い", out)

    def test_unreadable_before_stops(self):
        out = io.StringIO()
        code = MM.main(["--work", self.d, "moved", os.path.join(self.d, "none.md"), "--memory", self.mem], out=out)
        self.assertEqual(code, 1)
        self.assertIn("MEMO STOP", out.getvalue())
