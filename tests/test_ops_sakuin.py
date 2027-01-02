"""tools/ops/sakuin.py の試験（作った小さい Markdown）。"""
import contextlib
import io
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import old_team  # noqa: E402,F401
import sakuin as SK  # noqa: E402

TEXT = """# 題
前置きの行。
## 1. 仮定
| 番号 | 文 |
| --- | --- |
| 【仮 1】 | `a \\| b` が成る |
| 【仮 2】 | 二つめ |

**補題 Z（ずれ）**〔紙〕
> 言明。
**(a) 段**。【仮 1】を使う。
*証明*。∎

**関係の式**。ここは補題でない。
## 2. 次
```
# 見出しでない
```
- **定理 P の形**：【仮 2】。
"""
LINES = TEXT.splitlines(keepends=True)


def by_start(start):
    return next(i for i in SK.index(LINES) if i.start == start)


class SakuinTests(unittest.TestCase):
    def test_items_and_ranges(self):
        self.assertEqual([i.start for i in SK.index(LINES)], [1, 3, 6, 7, 9, 11, 14, 15, 19])
        self.assertEqual((by_start(3).level, by_start(3).end), (2, 13 + 1))  # 節は次の同じ段の手前
        self.assertEqual((by_start(6).end, by_start(6).level), (6, SK.ROW))
        self.assertEqual(by_start(6).name, "| 【仮 1】 | `a \\| b` が成る")
        # 補題は下の段（(a)・関係の式）を含み、次の見出しの手前まで
        self.assertEqual((by_start(9).level, by_start(9).end), (SK.NAMED, 14))
        self.assertEqual((by_start(11).level, by_start(11).end), (SK.BOLD, 12))
        self.assertEqual(by_start(14).level, SK.BOLD)
        self.assertEqual(by_start(19).level, SK.BOLD)  # 箇条の太字は段を上げない

    def test_toc_has_headings_and_named_only(self):
        toc = SK.report(LINES)
        for s in ("題", "1. 仮定", "補題 Z", "2. 次"):
            self.assertIn(s, toc)
        for s in ("仮 1", "(a) 段", "見出しでない"):
            self.assertNotIn(s, toc)
        size = sum(map(len, LINES[8:14]))
        self.assertIn(f"9-14\t{size}字\t補題 Z（ずれ）", toc)

    def test_search_names_and_body(self):
        out = SK.report(LINES, "仮 1")
        names, body = out.split("本文に当たる行")
        self.assertIn("6-6\t", names)
        self.assertNotIn("6-6\t", body)  # 名で出た行は繰り返さない
        self.assertIn("11-12\t", body)
        self.assertIn("当たる行 11", body)
        self.assertIn("当たる行 2", SK.report(LINES, "前置き"))
        self.assertEqual(SK.report(LINES, "どこにも無い"), "当たる項は無い")

    def test_grouped_references(self):
        lines = ["## 節\n", "a【仮 1・6；量 2】\n", "## 次\n", "b【仮 9〜16】\n", "## 三\n", "c【仮 16】\n"]
        for word, want in (("仮 6", ["当たる行 2"]), ("【仮 12】", ["当たる行 4"]), ("仮 16", ["当たる行 4", "当たる行 6"]),
                           ("量 2", ["当たる行 2"])):
            out = SK.report(lines, word)
            self.assertEqual([s.split("\t")[-1] for s in out.splitlines()[1:]], want, word)
        self.assertEqual(SK.report(lines, "仮 2"), "当たる項は無い")

    def test_main_reads_only(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "n.md")
            with open(path, "w", encoding="utf-8") as f:
                f.write("# 題\n行\u2028の中\n## 節\n")
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                self.assertEqual(SK.main([path, "節"]), 0)
                self.assertEqual(SK.main([os.path.join(d, "無い")]), 1)
                self.assertEqual(SK.main([]), 2)
            self.assertIn("3-3\t", out.getvalue())  # U+2028 で行を切らない
            self.assertEqual(os.listdir(d), ["n.md"])


if __name__ == "__main__":
    unittest.main()
