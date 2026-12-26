"""docs/shared-tool-v075-user-text.md（共有の写しと pin を v0.7.5 に替える貼る文と、戻す文。#266 の E の判断 ②③④ を含む）の試験。

見る物：文は 2 つ（替える・戻す）で、違いは版の名だけ／最初のホストの確かめは v0.6.0 の文と 1 字も違わない／確かめが通った時だけ
`arh_env.py update --tag <版>` を 1 回呼び、確かめが外れた時は何も呼ばない（偽の arh_env.py で、呼ばれた引数を読む。本物の /opt に
触れない）／v0.7.4 から v0.7.5 で、門（arh/）と、研究のホストに置く hook の本体（session_start.py・no_wait.py）が変わらない（文の「替えないもの」の根拠）。
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import old_team  # noqa: E402,F401  前の役の文字の試験
import os
import re
import subprocess
import tempfile
import shutil
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOC = os.path.join(ROOT, "docs", "shared-tool-v075-user-text.md")
OLD = "e571b54275e515f830913d65d1b875c39848f728"                     # v0.7.4
NEW = "ef150c66dc79b58d5573f64fc522e8f2569bb043"                     # v0.7.5（の候補）
AE = '"$A/tools/ops/arh_env.py"'


def blocks(path=DOC):
    with open(path, encoding="utf-8") as f:
        return re.findall(r"^```\n(.*?)^```$", f.read(), re.S | re.M)


def guard_line():
    return blocks(os.path.join(ROOT, "docs", "shared-tool-v060-user-text.md"))[0].splitlines()[1]


def have(sha):
    return subprocess.run(["git", "-C", ROOT, "cat-file", "-e", sha + "^{commit}"], capture_output=True).returncode == 0


class V075TextTests(unittest.TestCase):
    def test_two_blocks_differ_only_in_the_tag(self):
        b = blocks()
        self.assertEqual(len(b), 2)
        self.assertEqual(b[0].count("update --tag v0.7.5"), 1)
        self.assertEqual(b[1], b[0].replace("update --tag v0.7.5", "update --tag v0.7.4"))

    def test_guard_is_the_v060_guard_letter_for_letter(self):
        g = guard_line()
        self.assertTrue(g.endswith("; then"))
        lines = blocks()[0].strip().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0], 'W="$HOME/work"; A=/opt/arh-tool')                    # v0.6.0 の文の 1 行目と同じ値
        self.assertTrue(lines[1].startswith(g[:-len("; then")] + " && python3 -I " + AE), lines[1][:200])

    def test_every_variable_is_defined_before_it_is_used(self):
        """#262 の C の要修正：守りの行は W・A を使う。文の中で、使う前に決めていない変数が無い事（HOME だけは端末の物）。"""
        for b in blocks():
            defined = {"HOME"}
            for line in b.strip().splitlines():
                used = set(re.findall(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)", line))
                self.assertEqual(used - defined - set(re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)=", line.split(";")[0])), set(),
                                 line[:120])
                defined |= set(re.findall(r"(?:^|;\s*)([A-Za-z_][A-Za-z0-9_]*)=", line))

    def run_text(self, which, guard_true):
        tmp = tempfile.mkdtemp(prefix="arh-v075-text-")
        self.addCleanup(shutil.rmtree, tmp, True)
        fake = os.path.join(tmp, "arh_env.py")
        log = os.path.join(tmp, "log")
        with open(fake, "w") as f:
            f.write(f"import sys\nopen({log!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\nprint('== 替えた：偽')\n")
        b = blocks()[which].strip()
        g = guard_line()[len("if "):-len("; then")]
        self.assertIn(g, b)
        b = b.replace(g, "true" if guard_true else "false", 1).replace(AE, fake, 1)
        self.assertNotIn("/opt/", b.replace("A=/opt/arh-tool", ""))
        p = subprocess.run(["bash", "-c", b], capture_output=True, text=True, timeout=60, env={"PATH": os.environ["PATH"], "HOME": tmp})
        calls = open(log).read().splitlines() if os.path.exists(log) else []
        return p.stdout, calls

    def test_update_is_called_once_with_the_tag_only_when_the_guard_passes(self):
        out, calls = self.run_text(0, True)
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0].endswith("update --tag v0.7.5"), calls)
        self.assertIn("--work", calls[0])
        out, calls = self.run_text(1, True)
        self.assertTrue(calls[0].endswith("update --tag v0.7.4"), calls)
        out, calls = self.run_text(0, False)
        self.assertEqual(calls, [])
        self.assertIn("=== 止めた", out)

    @unittest.skipUnless(have(OLD) and have(NEW), "版が手元の履歴に無い（浅い取得）")
    def test_gate_and_hooks_do_not_change_between_the_versions(self):
        d = subprocess.run(["git", "-C", ROOT, "diff", "--stat", OLD, NEW, "--", "arh", "tools/ops/hooks/session_start.py", "tools/ops/hooks/no_wait.py"],
                           capture_output=True, text=True).stdout
        self.assertEqual(d.strip(), "")


if __name__ == "__main__":
    unittest.main()
