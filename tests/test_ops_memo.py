"""tools/ops/memo.py（v0.5 の作業の紙の雛形と確かめ）・role.py start の添え・preserve の許す一覧の 1 行の試験。"""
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
        self.assertIn("a〜g", self.main("check", "x")[2])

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
