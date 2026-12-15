"""docs/claude-md-rename-user-text.md（共通の指示の文書の研究のリポジトリの名を新しい名に替える貼る文と、戻す文。名称の変更の段 2）の試験。

見る物：文は 2 つで、1 行目の SHA-256 の向きと、替える語の向きだけが違う／守りの行は v0.6.0 の文と 1 字も違わない／使う前に
決めていない変数が無い（#262 の教訓）／守りの行だけを true に替え、HOME を一時の場所にして、本物の文書の写しで流す：替える →
SHA-256 が替えた後の値・違う行は 2 つだけ → もう 1 度は「既に」→ 戻す文で元の SHA-256 → 思っていない中身では止まり、替えない／
守りが外れれば何も替えない。本物の文書（~/work/CLAUDE.md）が無い所では、写しを使う試験を飛ばす。
"""
import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOC = os.path.join(ROOT, "docs", "claude-md-rename-user-text.md")
REAL = os.path.expanduser("~/work/CLAUDE.md")


def blocks(path=DOC):
    with open(path, encoding="utf-8") as f:
        return re.findall(r"^```\n(.*?)^```$", f.read(), re.S | re.M)


def guard():
    return blocks(os.path.join(ROOT, "docs", "shared-tool-v060-user-text.md"))[0].splitlines()[1]


def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


B = blocks()
OS_, NS_ = re.search(r"OS=([0-9a-f]{64}); NS=([0-9a-f]{64})", B[0]).groups()


class ClaudeMdRenameTextTests(unittest.TestCase):
    def test_two_blocks_mirror_each_other(self):
        self.assertEqual(len(B), 2)
        self.assertIn(f"OS={NS_}; NS={OS_}", B[1].splitlines()[0])
        self.assertEqual(B[0].splitlines()[1], guard())
        self.assertEqual(B[1].splitlines()[1], guard())

    def test_every_variable_is_defined_before_it_is_used(self):
        for b in B:
            defined = {"HOME"}
            for line in b.strip().splitlines():
                shell = re.sub(r"python3 -I -c '[^']*'", "", line)
                used = set(re.findall(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)", shell))
                assigned = set(re.findall(r"(?:^|;\s*|\$\(|&&\s*|\s)([A-Za-z_][A-Za-z0-9_]*)=", shell))
                self.assertEqual(used - defined - assigned, set(), line[:100])
                defined |= assigned

    def run_block(self, which, home, guard_true=True):
        b = B[which].replace(guard()[len("if "):-len("; then")], "true" if guard_true else "false", 1)
        p = subprocess.run(["bash", "-c", b], capture_output=True, text=True, timeout=60,
                           env={"PATH": os.environ["PATH"], "HOME": home})
        return p.stdout + p.stderr

    @unittest.skipUnless(os.path.isfile(REAL) and sha(REAL) in (OS_, NS_), "本物の文書が無いか、文の前提の中身でない")
    def test_forward_again_back_and_stops(self):
        home = tempfile.mkdtemp(prefix="arh-claudemd-")
        self.addCleanup(shutil.rmtree, home, True)
        os.makedirs(os.path.join(home, "work"))
        c = os.path.join(home, "work", "CLAUDE.md")
        shutil.copyfile(REAL, c)
        if sha(c) == NS_:
            self.assertIn("== 替えた", self.run_block(1, home))
        self.assertEqual(sha(c), OS_)
        with open(c, encoding="utf-8") as f:
            before = f.read().splitlines()
        self.assertIn("== 替えた", self.run_block(0, home))
        self.assertEqual(sha(c), NS_)
        self.assertEqual(os.stat(c).st_mode & 0o777, 0o644)
        with open(c, encoding="utf-8") as f:
            after = f.read().splitlines()
        self.assertEqual(len(before), len(after))
        diff = [(a, b) for a, b in zip(before, after) if a != b]
        self.assertEqual(len(diff), 2)
        self.assertTrue(all("basilisk-cupy" in a and "ccd-two-phase" in b and "basilisk-cupy" not in b for a, b in diff))
        self.assertIn("== 既に", self.run_block(0, home))
        self.assertEqual([n for n in os.listdir(os.path.join(home, "work")) if n.startswith(".CLAUDE.md.")], [])
        self.assertIn("== 替えた", self.run_block(1, home))
        self.assertEqual(sha(c), OS_)
        with open(c, "a", encoding="utf-8") as f:
            f.write("手の直し\n")
        s = sha(c)
        self.assertIn("=== 止めた：共通の指示の文書が思っていない中身", self.run_block(0, home))
        self.assertEqual(sha(c), s)
        out = self.run_block(0, home, guard_true=False)
        self.assertIn("=== 止めた：このホストは今の研究のホストでない", out)
        self.assertEqual(sha(c), s)


if __name__ == "__main__":
    unittest.main()
