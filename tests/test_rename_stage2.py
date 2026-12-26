"""名称の変更の段 2（ユーザーの判断その 131〜133、basilisk-cupy#145 F 7692740596 の 6）：道具が GitHub を読み書きする先に、研究の
リポジトリの旧い名（t0m0h1r0/basilisk-cupy）が残っていない事。転送に頼らず、新しい名を明示して使う。
旧い名を持ってよいのは、保全の置き先が公開でない事の照らし（preserve.py の PUBLIC：旧い名・新しい名の両方を公開の側に数える）だけ。
ローカルのディレクトリ名（basilisk-cupy）は段 3 まで替えないので、ここでは数えない（所有者の付いた形だけを数える）。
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
sys.path.insert(0, os.path.join(ROOT, "tools", "ops"))
OLD, NEW = "t0m0h1r0/basilisk-cupy", "t0m0h1r0/ccd-two-phase"


def code_files():
    for top in ("tools", "arh", "profiles"):
        for d, _, fs in os.walk(os.path.join(ROOT, top)):
            for f in fs:
                if f.endswith((".py", ".sh", ".toml")):
                    yield os.path.join(d, f)


class Stage2Tests(unittest.TestCase):
    def test_old_slug_only_in_the_public_check(self):
        hits = []
        for p in code_files():
            with open(p, encoding="utf-8", errors="replace") as f:
                for n, line in enumerate(f, 1):
                    code = line.split("#", 1)[0] if p.endswith((".py", ".sh", ".toml")) else line
                    if OLD in code:
                        hits.append(f"{os.path.relpath(p, ROOT)}:{n}")
        self.assertEqual(hits, ["tools/ops/preserve.py:76"])

    def test_read_write_targets_name_the_new_repository(self):
        import role, launch_approved, restore, waits, preserve          # noqa: E401
        self.assertIn(NEW, role.REPOS)
        self.assertEqual(launch_approved.REPO, NEW)
        self.assertEqual(restore.RESEARCH, f"https://github.com/{NEW}.git")
        self.assertEqual(waits.READ_AS["basilisk-cupy"], "ccd-two-phase")       # 旧い名の相手も、新しい名で読む
        self.assertEqual(waits.READ_AS["ccd-two-phase"], "ccd-two-phase")
        self.assertTrue({OLD, NEW} <= set(preserve.PUBLIC))                    # 置き先の照らしは両方の名を公開の側に
        with open(os.path.join(ROOT, "profiles", "basilisk-cupy", "project.toml"), encoding="utf-8") as f:
            self.assertRegex(f.read(), re.compile(r'^url = "https://github.com/t0m0h1r0/ccd-two-phase.git"', re.M))


if __name__ == "__main__":
    unittest.main()
