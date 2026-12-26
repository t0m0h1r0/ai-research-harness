"""docs/shared-tool-v063-user-text.md（共有の写し・pin・始めの hook を一緒に v0.6.3 に替える貼る文と、戻す文。#1 F 7535810005）の試験。

v0.6.0 の文の試験と同じ作り：文の本体を文書から取り出し、写し・pin・hook の場所を一時の場所に差し替え、最初のホストの確かめ
（研究のホストの印。v0.6.0 の文と同じ 9 つ）を true に替えて流す。本物の /opt には触れない（差し替えの後に /opt が残らない事を
確かめてから流す）。見る物：文の後に push の前の門の本体が終了 0 で通る事・hook が照らした中身で、決まった文を出す事。通らない時は、
3 つとも替える前に戻して止まる事。戻す文は、替える文と 1 行目の向きだけが違う事。
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import old_team  # noqa: E402,F401  前の役の文字の試験
import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOC = os.path.join(ROOT, "docs", "shared-tool-v063-user-text.md")
F = "session_start.py"
GUARD_END = '= https://github.com/t0m0h1r0/ai-research-harness.git ]'


def blocks() -> list[str]:
    with open(DOC, encoding="utf-8") as f:
        return re.findall(r"^```\n(.*?)^```$", f.read(), re.S | re.M)


def first_line_vars() -> dict:
    return dict(re.findall(r"\b(T|O|HT|HO)=([0-9a-f]+);?", blocks()[0].splitlines()[0]))


V = first_line_vars()
T, O, HT, HO = V["T"], V["O"], V["HT"], V["HO"]


def have(sha: str) -> bool:
    return subprocess.run(["git", "-C", ROOT, "cat-file", "-e", sha + "^{commit}"], capture_output=True).returncode == 0


def blob(rev: str) -> bytes:
    return subprocess.run(["git", "-C", ROOT, "show", f"{rev}:tools/ops/hooks/{F}"], capture_output=True, check=True).stdout


def guard(b: str) -> str:
    return b[b.index("[ ! -e /var/tmp/arh-bootstrap.sh ]"):b.index(GUARD_END) + len(GUARD_END)]


@unittest.skipUnless(have(T) and have(O), "版 T・O が手元の履歴に無い（浅い取得）")
class V063TextTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="arh-v063-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.A = os.path.join(self.tmp, "opt", "arh-tool")
        self.L = os.path.join(self.tmp, "opt", "arh-tool-local")
        self.K = os.path.join(self.tmp, "opt", "arh-hooks")
        os.makedirs(self.L)
        os.makedirs(self.K)
        with open(os.path.join(self.L, "leak-local.toml"), "w") as f:
            f.write('forbidden = ["FAKE-FORBIDDEN-' + "VALUE-FOR-TESTS" + '"]\n')    # 偽の禁止の値（本物の一覧は読まない）
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "ARH_"))}
        self.env["HOME"] = self.tmp
        subprocess.run(["git", "clone", "-q", "--no-checkout", ROOT, self.A], check=True, env=self.env)

    def state(self, copy: str, pin: str, hook: bytes) -> None:
        subprocess.run(["git", "-C", self.A, "checkout", "-q", "--detach", copy], check=True, env=self.env)
        with open(os.path.join(self.L, "pin"), "w") as f:
            f.write(pin + "\n")
        with open(os.path.join(self.K, F), "wb") as f:
            f.write(hook)

    def text(self, which: int, mutate=None) -> str:
        b = blocks()[which]
        i = b.index("if [ ! -e /var/tmp/arh-bootstrap.sh ]")
        j = b.index(GUARD_END, i) + len(GUARD_END)
        b = b[:i] + "if true" + b[j:]                                         # 最初のホストの確かめだけを替える
        b = (b.replace("A=/opt/arh-tool;", f"A={self.A};", 1).replace("L=/opt/arh-tool-local;", f"L={self.L};", 1)
              .replace("K=/opt/arh-hooks;", f"K={self.K};", 1))
        assert "/opt/" not in b.replace(self.L, "").replace(self.A, "").replace(self.K, ""), "本物の /opt が残っている"
        return mutate(b) if mutate else b

    def run_text(self, which: int = 0, mutate=None) -> str:
        p = subprocess.run(["bash", "-c", self.text(which, mutate)], capture_output=True, text=True, env=self.env,
                           timeout=180)
        return p.stdout + p.stderr

    def gate(self) -> int:
        env = dict(self.env, ARH_TOOL=self.A, ARH_TOOL_LOCAL=self.L)
        return subprocess.run(["sh", os.path.join(self.A, "arh", "hooks", "pre-push"), "origin", "none"], cwd=self.A,
                              env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=120).returncode

    def now(self):
        head = subprocess.run(["git", "-C", self.A, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        with open(os.path.join(self.L, "pin")) as f:
            pin = f.read().strip()
        with open(os.path.join(self.K, F), "rb") as f:
            return head, pin, hashlib.sha256(f.read()).hexdigest()

    def leftovers(self):
        return [n for d in (self.L, self.K) for n in os.listdir(d) if n.startswith((".pin.", f".{F}."))]

    def test_hashes_name_the_files_of_the_versions(self):
        """HT・HO は、T・O の版の hook の SHA-256。T の hook は打ち切りが設定の上限より短い物（v0.6.3）。"""
        self.assertEqual(hashlib.sha256(blob(T)).hexdigest(), HT)
        self.assertEqual(hashlib.sha256(blob(O)).hexdigest(), HO)
        self.assertIn(b"TIMEOUT = 7 ", blob(T))
        self.assertIn(b'"table", role]', blob(T))

    def test_two_blocks_differ_only_in_direction_and_keep_the_v060_guard(self):
        b = blocks()
        self.assertEqual(len(b), 2)
        self.assertEqual(b[1].splitlines()[0],
                         b[0].splitlines()[0].replace(f"T={T}; O={O}; HT={HT}; HO={HO}", f"T={O}; O={T}; HT={HO}; HO={HT}"))
        self.assertNotEqual(b[0].splitlines()[0], b[1].splitlines()[0])
        self.assertEqual(b[0].splitlines()[1:], b[1].splitlines()[1:])
        with open(os.path.join(ROOT, "docs", "shared-tool-v060-user-text.md"), encoding="utf-8") as f:
            v060 = re.findall(r"^```\n(.*?)^```$", f.read(), re.S | re.M)[0]
        self.assertEqual(guard(b[0]), guard(v060))
        self.assertEqual(b[0].splitlines()[1], v060.splitlines()[1])          # 守りの行は 1 字も替えない

    def test_forward_then_back_and_the_gate_and_hook_pass_each_time(self):
        self.state(O, O, blob(O))
        out = self.run_text(0)
        self.assertIn(f"== 替えた：写しも pin も {T}、hook も {HT}", out)
        self.assertEqual(self.now(), (T, T, HT))
        self.assertEqual(self.gate(), 0)
        for p in (os.path.join(self.L, "pin"), os.path.join(self.K, F)):
            self.assertEqual(os.stat(p).st_mode & 0o777, 0o644)
        self.assertEqual(self.leftovers(), [])
        out = self.run_text(1)                                                # 戻す文
        self.assertIn(f"== 替えた：写しも pin も {O}、hook も {HO}", out)
        self.assertEqual(self.now(), (O, O, HO))
        self.assertEqual(self.gate(), 0)
        self.assertEqual(self.leftovers(), [])

    def test_already_done_changes_nothing(self):
        self.state(T, T, blob(T))
        self.assertIn(f"== 既に写しも pin も {T}", self.run_text(0))
        self.state(O, O, blob(O))
        self.assertIn(f"== 既に写しも pin も {O}", self.run_text(1))
        self.assertEqual(self.now(), (O, O, HO))

    def test_unexpected_states_change_nothing(self):
        cases = ((0, T, O, blob(O)), (0, O, T, blob(O)), (0, O, O, blob(T)), (0, O, O, b"# hand edit\n"),
                 (0, T, T, blob(O)), (1, T, T, blob(O)), (1, O, O, blob(T)))
        for which, copy, pin, hook in cases:
            with self.subTest(which=which, copy=copy[:7], pin=pin[:7], hook=hashlib.sha256(hook).hexdigest()[:8]):
                self.state(copy, pin, hook)
                self.assertIn("=== 止めた：思っていない状態", self.run_text(which))
                self.assertEqual(self.now(), (copy, pin, hashlib.sha256(hook).hexdigest()))

    def test_missing_hook_changes_nothing(self):
        self.state(O, O, blob(O))
        os.remove(os.path.join(self.K, F))
        self.assertIn("=== 止めた：思っていない状態", self.run_text(0))
        self.assertFalse(os.path.exists(os.path.join(self.K, F)))

    def test_hand_changes_in_the_copy_change_nothing(self):
        self.state(O, O, blob(O))
        with open(os.path.join(self.A, "stray.txt"), "w") as f:
            f.write("手の変更\n")
        self.assertIn("=== 止めた：写しに手の変更が在る", self.run_text(0))
        self.assertEqual(self.now(), (O, O, HO))

    def test_a_failing_gate_rolls_all_three_back(self):
        for which, start in ((0, (O, blob(O))), (1, (T, blob(T)))):
            with self.subTest(which=which):
                self.state(start[0], start[0], start[1])
                with open(os.path.join(self.L, "leak-local.toml"), "w") as f:
                    f.write("unknown = 1\n")                                   # 門の中の漏えいの検査が止まる形
                out = self.run_text(which)
                self.assertIn("=== 止めた：替えた後の確かめが通らないので、替える前", out)
                self.assertEqual(self.now(), (start[0], start[0], hashlib.sha256(start[1]).hexdigest()))
                self.assertEqual(self.leftovers(), [])

    def test_a_hook_that_does_not_print_the_text_rolls_back(self):
        """変異：hook の確かめが決まった文を見つけない（壊れた hook の形）時は、3 つとも戻して止まる。"""
        self.state(O, O, blob(O))
        out = self.run_text(0, lambda b: b.replace("grep -q '正本から立ち上がる'", "grep -q 'NO-SUCH-TEXT'"))
        self.assertIn("=== 止めた：替えた後の確かめが通らないので、替える前", out)
        self.assertEqual(self.now(), (O, O, HO))

    def test_a_wrong_hook_hash_rolls_back(self):
        """変異：HT が違う（取った hook が照らした中身でない）時は、hook を置かず、3 つとも戻して止まる。"""
        self.state(O, O, blob(O))
        out = self.run_text(0, lambda b: b.replace(f"HT={HT};", "HT=" + "0" * 64 + ";", 1))
        self.assertIn("=== 止めた：替えた後の確かめが通らないので、替える前", out)
        self.assertEqual(self.now(), (O, O, HO))
        self.assertEqual(self.leftovers(), [])

    def test_a_text_without_the_pin_step_fails_and_rolls_back(self):
        self.state(O, O, blob(O))
        out = self.run_text(0, lambda b: b.replace('mv -f "$N" "$L/pin"', 'rm -f "$N"'))
        self.assertNotIn("== 替えた", out)
        self.assertEqual(self.now(), (O, O, HO))
        self.assertEqual(self.gate(), 0)


if __name__ == "__main__":
    unittest.main()
