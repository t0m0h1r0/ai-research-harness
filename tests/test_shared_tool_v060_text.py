"""docs/shared-tool-v060-user-text.md（共有の写しと pin を一緒に v0.6.0 の版 ed5e2b0 に替える貼る文と、戻す文。#1 F 7529327296）の試験。

文の本体を文書から取り出し、写し・pin の場所を一時の場所に差し替え、最初のホストの確かめ（研究のホストの印。#223・#228 と同じ
9 つ）を true に替えて流す。本物の /opt には触れない（差し替えの後に /opt が残らない事を確かめてから流す）。
見る物：文の後に、push の前の門の本体（写しの中の arh/hooks/pre-push）が終了 0 で通る事。通らない時は、替える前の写しと pin に
戻して止まる事。戻す文は、替える文と向きだけが違う事。
"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOC = os.path.join(ROOT, "docs", "shared-tool-v060-user-text.md")
T = "ed5e2b0b91182febdc70884dbcc9ffc41ad0f712"                    # v0.6.0 のタグ（#1 F 7529327296）
O = "65ab54028ac652b9cf4dfffbe5bbfd0e2f8f42ef"                    # 今の写しと pin（#231 の文の後）
GUARD_END = '= https://github.com/t0m0h1r0/ai-research-harness.git ]'


def blocks() -> list[str]:
    with open(DOC, encoding="utf-8") as f:
        return re.findall(r"^```\n(.*?)^```$", f.read(), re.S | re.M)


def have(sha: str) -> bool:
    return subprocess.run(["git", "-C", ROOT, "cat-file", "-e", sha + "^{commit}"], capture_output=True).returncode == 0


def guard(b: str) -> str:
    return b[b.index("[ ! -e /var/tmp/arh-bootstrap.sh ]"):b.index(GUARD_END) + len(GUARD_END)]


@unittest.skipUnless(have(T) and have(O), "版 ed5e2b0・65ab540 が手元の履歴に無い（浅い取得）")
class V060TextTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="arh-v060-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.A = os.path.join(self.tmp, "opt", "arh-tool")
        self.L = os.path.join(self.tmp, "opt", "arh-tool-local")
        os.makedirs(self.L)
        with open(os.path.join(self.L, "leak-local.toml"), "w") as f:
            f.write('forbidden = ["FAKE-FORBIDDEN-' + "VALUE-FOR-TESTS" + '"]\n')    # 偽の禁止の値（本物の一覧は読まない）
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "ARH_"))}
        self.env["HOME"] = self.tmp
        subprocess.run(["git", "clone", "-q", "--no-checkout", ROOT, self.A], check=True, env=self.env)

    def state(self, copy: str, pin: str) -> None:
        subprocess.run(["git", "-C", self.A, "checkout", "-q", "--detach", copy], check=True, env=self.env)
        with open(os.path.join(self.L, "pin"), "w") as f:
            f.write(pin + "\n")

    def text(self, which: int, mutate=None) -> str:
        b = blocks()[which]
        i = b.index("if [ ! -e /var/tmp/arh-bootstrap.sh ]")
        j = b.index(GUARD_END, i) + len(GUARD_END)
        b = b[:i] + "if true" + b[j:]                                         # 最初のホストの確かめだけを替える
        b = b.replace("A=/opt/arh-tool;", f"A={self.A};", 1).replace("L=/opt/arh-tool-local;", f"L={self.L};", 1)
        assert "/opt/" not in b.replace(self.L, "").replace(self.A, ""), "本物の /opt が残っている"
        return mutate(b) if mutate else b

    def run_text(self, which: int = 0, mutate=None) -> str:
        p = subprocess.run(["bash", "-c", self.text(which, mutate)], capture_output=True, text=True, env=self.env,
                           timeout=120)
        return p.stdout + p.stderr

    def gate(self) -> int:
        """push の前の門（写しの中のひな形。各クローンの門と同じ中身）を、偽の場所で流す。"""
        env = dict(self.env, ARH_TOOL=self.A, ARH_TOOL_LOCAL=self.L)
        return subprocess.run(["sh", os.path.join(self.A, "arh", "hooks", "pre-push"), "origin", "none"], cwd=self.A,
                              env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=120).returncode

    def now(self):
        head = subprocess.run(["git", "-C", self.A, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        with open(os.path.join(self.L, "pin")) as f:
            return head, f.read().strip()

    def test_two_blocks_differ_only_in_direction(self):
        """替える文と戻す文の 2 つ。違いは 1 行目の T と O の入れ替えだけ。最初の確かめは #228 の文と同じ（文字のまま）。"""
        b = blocks()
        self.assertEqual(len(b), 2)
        self.assertIn(f"T={T}; O={O}", b[0].splitlines()[0])
        self.assertEqual(b[1].splitlines()[0], b[0].splitlines()[0].replace(f"T={T}; O={O}", f"T={O}; O={T}"))
        self.assertEqual(b[0].splitlines()[1:], b[1].splitlines()[1:])
        with open(os.path.join(ROOT, "docs", "shared-tool-v040-user-text.md"), encoding="utf-8") as f:
            redo = re.findall(r"^```\n(.*?)^```$", f.read(), re.S | re.M)[0]
        self.assertEqual(guard(b[0]), guard(redo))

    def test_same_body_as_the_v040_text_except_the_versions(self):
        """v0.4.0 の文（#231。ユーザーが流して通った）と、1 行目の版だけが違う（守りの行は 1 字も替えない）。"""
        with open(os.path.join(ROOT, "docs", "shared-tool-v040-user-text.md"), encoding="utf-8") as f:
            old = re.findall(r"^```\n(.*?)^```$", f.read(), re.S | re.M)
        for new_b, old_b in zip(blocks(), old):
            self.assertEqual(new_b.splitlines()[1:], old_b.splitlines()[1:])

    def test_forward_then_back_and_the_gate_passes_each_time(self):
        self.state(O, O)
        self.assertEqual(self.gate(), 0)
        out = self.run_text(0)
        self.assertIn("== 替えた：写しも pin も " + T, out)
        self.assertEqual(self.now(), (T, T))
        self.assertEqual(self.gate(), 0)
        self.assertEqual(os.stat(os.path.join(self.L, "pin")).st_mode & 0o777, 0o644)
        self.assertEqual([n for n in os.listdir(self.L) if n.startswith(".pin.")], [])
        out = self.run_text(1)                                                # 戻す文
        self.assertIn("== 替えた：写しも pin も " + O, out)
        self.assertEqual(self.now(), (O, O))
        self.assertEqual(self.gate(), 0)

    def test_already_done_changes_nothing(self):
        self.state(T, T)
        self.assertIn("== 既に写しも pin も " + T, self.run_text(0))
        self.state(O, O)
        self.assertIn("== 既に写しも pin も " + O, self.run_text(1))
        self.assertEqual(self.now(), (O, O))

    def test_unexpected_versions_change_nothing(self):
        for which, copy, pin in ((0, T, O), (0, O, T), (0, O, "0" * 40), (1, T, O), (1, O, T)):
            with self.subTest(which=which, copy=copy[:7], pin=pin[:7]):
                self.state(copy, pin)
                self.assertIn("=== 止めた：思っていない状態", self.run_text(which))
                self.assertEqual(self.now(), (copy, pin))

    def test_hand_changes_in_the_copy_change_nothing(self):
        self.state(O, O)
        with open(os.path.join(self.A, "stray.txt"), "w") as f:
            f.write("手の変更\n")
        self.assertIn("=== 止めた：写しに手の変更が在る", self.run_text(0))
        self.assertEqual(self.now(), (O, O))

    def test_a_failing_gate_rolls_back(self):
        """替えた後に門が通らない（禁止の値の一覧が読めない）時は、替える前の写しと pin に戻して止まる。両方の向きで。"""
        for which, start in ((0, (O, O)), (1, (T, T))):
            with self.subTest(which=which):
                self.state(*start)
                with open(os.path.join(self.L, "leak-local.toml"), "w") as f:
                    f.write("unknown = 1\n")                                   # 門の中の漏えいの検査が止まる形
                out = self.run_text(which)
                self.assertIn("=== 止めた：替えた後の確かめが通らないので、替える前", out)
                self.assertEqual(self.now(), start)

    def test_a_text_without_the_pin_step_fails_the_gate(self):
        """変異：pin を替える段の無い文（#223 の形）は、門が通らず、戻して止まる。"""
        self.state(O, O)
        out = self.run_text(0, lambda b: b.replace('mv -f "$N" "$L/pin"', 'rm -f "$N"'))
        self.assertNotIn("== 替えた", out)
        self.assertEqual(self.now(), (O, O))
        self.assertEqual(self.gate(), 0)


if __name__ == "__main__":
    unittest.main()
