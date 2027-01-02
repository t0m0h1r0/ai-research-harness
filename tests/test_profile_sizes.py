"""体制の文書の字数の上限（#303 の 5 節：今の字数、problem.md は 600 字）。**上限を上げるのは、ユーザーの承認だけ。** 減らした時は下げてよい。"""
import os
import unittest

D = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "profiles", "basilisk-cupy")
LIMITS = {"CLAUDE.md": 1928, "rules.md": 4209, "task.md": 559, "problem.md": 600,
          "roles/K.md": 1713, "roles/N.md": 1185, "roles/P.md": 1313, "roles/T.md": 915, "roles/V.md": 2320}
DETAIL = os.path.join(D, "..", "..", "docs", "rules-detail.md")    # rules.md の続き。ここへ移して増やさない（#402）
DETAIL_LIMIT = 2904


class SizeTests(unittest.TestCase):
    def test_no_text_grows(self):
        for name, limit in LIMITS.items():
            with open(os.path.join(D, name), encoding="utf-8") as f:
                self.assertLessEqual(len(f.read()), limit, name)

    def test_the_detail_text_does_not_grow(self):
        with open(DETAIL, encoding="utf-8") as f:
            self.assertLessEqual(len(f.read()), DETAIL_LIMIT)

    def test_every_text_has_a_limit(self):
        have = {n for n in os.listdir(D) if n.endswith(".md")} | {"roles/" + n for n in os.listdir(os.path.join(D, "roles"))}
        self.assertEqual(have, set(LIMITS))


if __name__ == "__main__":
    unittest.main()
