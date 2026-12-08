"""docs/shared-tool-redo-user-text.md（研究のホストの共有の写しと pin を一緒に替える貼る文。#1 B 7505081018）の試験。

文の本体を文書から取り出し、写し・pin の場所を一時の場所に差し替え、最初のホストの確かめ（研究のホストの印。#223 と同じ 9 つ）
を true に替えて流す。本物の /opt には触れない（差し替えの後に /opt が残らない事を確かめてから流す）。
見る物：文の後に、push の前の門の本体（写しの中の arh/hooks/pre-push）が終了 0 で通る事（B の決め：試験にも「文の後に門が
通る」行）。通らない時は、替える前の写しと pin に戻って止まる事。
"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOC = os.path.join(ROOT, "docs", "shared-tool-redo-user-text.md")
T = "d2c88bb14459cfea40bc677d269e532a1b13ab0c"
O = "6373b66c81dfe06ddde0e65ff86a50cc02f8e61e"
V223 = "94a88e1f7e34111ff9b683d4666eb2ea7986ed45"                 # #223 の C・E の OK の head（文書 20516eb4…）
GUARD_END = '= https://github.com/t0m0h1r0/ai-research-harness.git ]'


def body() -> str:
    with open(DOC, encoding="utf-8") as f:
        blocks = re.findall(r"^```\n(.*?)^```$", f.read(), re.S | re.M)
    assert len(blocks) == 1, "貼る文は 1 つ"
    return blocks[0]


def have(sha: str) -> bool:
    return subprocess.run(["git", "-C", ROOT, "cat-file", "-e", sha + "^{commit}"], capture_output=True).returncode == 0


@unittest.skipUnless(have(T) and have(O) and have(V223), "版 d2c88bb・6373b66 が手元の履歴に無い（浅い取得）")
class RedoTextTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="arh-redo-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.A = os.path.join(self.tmp, "opt", "arh-tool")
        self.L = os.path.join(self.tmp, "opt", "arh-tool-local")
        os.makedirs(self.L)
        with open(os.path.join(self.L, "leak-local.toml"), "w") as f:
            f.write('forbidden = ["FAKE-FORBIDDEN-' + "VALUE-FOR-TESTS" + '"]\n')    # 偽の禁止の値（本物の一覧は読まない）
        subprocess.run(["git", "clone", "-q", "--no-checkout", ROOT, self.A], check=True)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "ARH_"))}
        self.env["HOME"] = self.tmp

    def state(self, copy: str, pin: str) -> None:
        subprocess.run(["git", "-C", self.A, "checkout", "-q", "--detach", copy], check=True)
        with open(os.path.join(self.L, "pin"), "w") as f:
            f.write(pin + "\n")

    def text(self, mutate=None) -> str:
        b = body()
        i = b.index("if [ ! -e /var/tmp/arh-bootstrap.sh ]")
        j = b.index(GUARD_END, i) + len(GUARD_END)
        b = b[:i] + "if true" + b[j:]                                         # 最初のホストの確かめだけを替える
        b = b.replace("A=/opt/arh-tool;", f"A={self.A};", 1).replace("L=/opt/arh-tool-local;", f"L={self.L};", 1)
        assert "/opt/" not in b.replace(self.L, "").replace(self.A, ""), "本物の /opt が残っている"
        return mutate(b) if mutate else b

    def run_text(self, mutate=None):
        p = subprocess.run(["bash", "-c", self.text(mutate)], capture_output=True, text=True, env=self.env, timeout=120)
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

    def test_from_the_current_state_the_gate_passes_after(self):
        """#223 の後のまま（写し d2c88bb・pin 6373b66）。門は止まる → 文の後に通る。"""
        self.state(T, O)
        self.assertNotEqual(self.gate(), 0)
        out = self.run_text()
        self.assertIn("== 替えた：写しも pin も " + T, out)
        self.assertEqual(self.now(), (T, T))
        self.assertEqual(self.gate(), 0)
        self.assertEqual(os.stat(os.path.join(self.L, "pin")).st_mode & 0o777, 0o644)
        self.assertEqual([n for n in os.listdir(self.L) if n.startswith(".pin.")], [])

    def test_from_the_reverted_state_the_gate_passes_after(self):
        """先に戻した後（写しも pin も 6373b66）。門は通る → 文の後も通る（版は d2c88bb）。"""
        self.state(O, O)
        self.assertEqual(self.gate(), 0)
        out = self.run_text()
        self.assertIn("== 替えた：写しも pin も " + T, out)
        self.assertEqual(self.now(), (T, T))
        self.assertEqual(self.gate(), 0)

    def test_already_done_changes_nothing(self):
        self.state(T, T)
        self.assertIn("== 既に写しも pin も " + T, self.run_text())
        self.assertEqual(self.now(), (T, T))

    def test_unexpected_versions_change_nothing(self):
        for copy, pin in ((T, "0" * 40), (O, T)):
            self.state(copy, pin)
            self.assertIn("=== 止めた：思っていない状態", self.run_text())
            self.assertEqual(self.now(), (copy, pin))

    def test_hand_changes_in_the_copy_change_nothing(self):
        self.state(O, O)
        with open(os.path.join(self.A, "stray.txt"), "w") as f:
            f.write("手の変更\n")
        self.assertIn("=== 止めた：写しに手の変更が在る", self.run_text())
        self.assertEqual(self.now(), (O, O))

    def test_a_failing_gate_rolls_back(self):
        """替えた後に門が通らない（禁止の値の一覧が読めない）時は、替える前の写しと pin に戻して止まる。"""
        for start in ((T, O), (O, O)):
            self.state(*start)
            with open(os.path.join(self.L, "leak-local.toml"), "w") as f:
                f.write("unknown = 1\n")                                       # 門の中の漏えいの検査が止まる形
            out = self.run_text()
            self.assertIn("=== 止めた：替えた後の確かめが通らないので、替える前", out)
            self.assertEqual(self.now(), start)

    def test_a_failing_fetch_rolls_back(self):
        self.state(O, O)
        subprocess.run(["git", "-C", self.A, "remote", "set-url", "origin", os.path.join(self.tmp, "nowhere")], check=True)
        subprocess.run(["git", "-C", self.A, "update-ref", "-d", "refs/remotes/origin/main"], capture_output=True)
        subprocess.run(["git", "-C", self.A, "reflog", "expire", "--expire=now", "--all"], check=True)
        out = self.run_text(lambda b: b.replace('git -C "$A" checkout -q "$T"', 'git -C "$A" checkout -q "$T" 2>/dev/null'))
        if "== 替えた" in out:
            self.skipTest("版が写しの中に既に在り、取得の失敗を作れない")
        self.assertIn("=== 止めた：替えた後の確かめが通らないので、替える前", out)
        self.assertEqual(self.now(), (O, O))

    def test_a_text_without_the_pin_step_fails_the_gate(self):
        """変異：pin を替える段の無い文（#223 の形）は、門が通らず、戻して止まる。"""
        self.state(O, O)
        out = self.run_text(lambda b: b.replace('mv -f "$N" "$L/pin"', 'rm -f "$N"'))
        self.assertNotIn("== 替えた", out)
        self.assertEqual(self.now(), (O, O))
        self.assertEqual(self.gate(), 0)

    def test_the_223_text_is_retired_without_a_paste_block(self):
        """#1 B 7518076002 の 7：#223 の文書は先頭で廃止と言い、貼る文の塊を残さない。"""
        with open(os.path.join(ROOT, "docs", "shared-tool-upgrade-user-text.md"), encoding="utf-8") as f:
            s = f.read()
        self.assertTrue(s.startswith("> **廃止。後継は #228 の文"))
        self.assertEqual(re.findall(r"^```", s, re.M), [])
        self.assertNotIn("git -C \"$A\" checkout", s)

    def test_the_guard_is_the_223_guard(self):
        """最初の確かめは #223 の文と同じ 9 つの条件（文字のまま）。"""
        doc = subprocess.run(["git", "-C", ROOT, "show", V223 + ":docs/shared-tool-upgrade-user-text.md"],
                             capture_output=True, text=True, check=True).stdout   # #223 の承認の時の版（今は廃止で塊が無い）
        old = re.findall(r"^```\n(.*?)^```$", doc, re.S | re.M)[0]
        g = lambda b: b[b.index("[ ! -e /var/tmp/arh-bootstrap.sh ]"):b.index(GUARD_END) + len(GUARD_END)]
        self.assertEqual(g(body()), g(old))


if __name__ == "__main__":
    unittest.main()
