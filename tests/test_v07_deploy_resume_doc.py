"""docs/v0.7-deploy-resume.md（v0.7.0 の (a)(c) の手順の文書）が、コードと食い違わない事の試験（#1 F 7670364757）。

見る物：文書が名指す基盤のファイルが在る事（研究のリポジトリの物は除く）・再開の段の印（`mark <段>`）が arh_env.py の
RESUME_STEPS と同じ並び・`resume` の `--old` の値が arh_env.py の選びと同じ・`claim` の引数が envmark.py に在る事。
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import old_team  # noqa: E402,F401  前の役の文字の試験
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOC = os.path.join(ROOT, "docs", "v0.7-deploy-resume.md")
sys.path.insert(0, os.path.join(ROOT, "tools", "ops"))
import arh_env as AE  # noqa: E402


def text() -> str:
    with open(DOC, encoding="utf-8") as f:
        return f.read()


class V07DocTests(unittest.TestCase):
    def test_named_files_exist(self):
        t = text().replace("研究のリポジトリの `tools/ops/job_state.py`", "")
        names = sorted(set(re.findall(r"(?:tools|docs)/[A-Za-z0-9_./-]+\.(?:py|sh|md)", t)))
        self.assertTrue(names)
        self.assertEqual([n for n in names if not os.path.exists(os.path.join(ROOT, n))], [])

    def test_resume_marks_follow_the_code(self):
        marks = re.findall(r"`(?:arh_env\.py )?mark ([a-z-]+)`", text())
        self.assertEqual(tuple(marks), AE.RESUME_STEPS)

    def test_old_choices_and_claim_flags_follow_the_code(self):
        self.assertIn("--old stopped|vanished|unreachable", text())
        with open(os.path.join(ROOT, "tools", "ops", "arh_env.py"), encoding="utf-8") as f:
            self.assertIn('choices=("stopped", "vanished", "unreachable")', f.read())
        with open(os.path.join(ROOT, "tools", "ops", "envmark.py"), encoding="utf-8") as f:
            env = f.read()
        self.assertIn('"claim"', env)
        self.assertIn('"--from"', env)
        self.assertIn("--old-stopped", env)


if __name__ == "__main__":
    unittest.main()
