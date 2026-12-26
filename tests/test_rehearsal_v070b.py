"""tools/ops/rehearsal_v070b.sh（v0.7.0 の (b)：resume の失敗の注入の稽古の本文）の試験。

本文は試験用のホストでだけ流す。ここでは、(1) 流さずに見られる守り（構文・ホストの確かめが最初・消すのは稽古の場所だけ・
偽の gh が本物の gh を呼ばない・REV が手元の履歴に在り resume を持つ）と、(2) 最初のホストの確かめと場所の名だけを一時の場所に
替え、取得の先を手元のリポジトリにして、本文を手元で端から端まで流す（GitHub に繋がない。偽の gh だけを通す）。
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import old_team  # noqa: E402,F401  前の役の文字の試験
import os
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BODY = os.path.join(ROOT, "tools", "ops", "rehearsal_v070b.sh")
GUARD = "[ -e /etc/arh-test-host ] && [ ! -e /opt/arh-tool-local ] && [ ! -e /etc/pve ] && [ -d /var/lib/arh/resume-test ] \\"


def text():
    with open(BODY, encoding="utf-8") as f:
        return f.read()


REV = re.search(r"^REV=([0-9a-f]{40})$", text(), re.M).group(1)


def have(sha):
    return subprocess.run(["git", "-C", ROOT, "cat-file", "-e", sha + "^{commit}"], capture_output=True).returncode == 0


class FaultRehearsalTests(unittest.TestCase):
    def test_syntax(self):
        self.assertEqual(subprocess.run(["bash", "-n", BODY]).returncode, 0)

    def test_host_guard_comes_before_anything_is_made(self):
        lines = [l for l in text().splitlines() if l.strip() and not l.lstrip().startswith("#")]
        first = next(i for i, l in enumerate(lines) if l.startswith("[ -e /etc/arh-test-host ]"))
        before = "\n".join(lines[:first])
        for verb in ("mkdir", "git ", "python3", "rm ", "cp ", "curl", ">"):
            self.assertNotIn(verb, before.replace("stop() {", ""), verb)
        self.assertEqual(lines[first], GUARD)

    def test_removals_name_only_the_rehearsal_place(self):
        code = [l.split("#")[0] for l in text().splitlines() if not l.lstrip().startswith("#")]
        rms = sorted({re.sub(r"\s+", " ", l.strip()) for l in code if re.search(r"\brm\b", l)})
        for r in rms:
            self.assertTrue('"$SRC"' in r or '"$W/.arh-resume"' in r, r)
        self.assertIn("SRC=/var/tmp/arh-fault-src-$RUN", text())
        self.assertNotIn("/opt/arh", text().replace("[ ! -e /opt/arh-tool-local ]", ""))

    def test_fake_gh_never_calls_the_real_gh_and_refuses_writes(self):
        fake = text().split("<<'PY'", 1)[1].split("\nPY\n", 1)[0]
        self.assertNotIn("subprocess", fake)
        self.assertNotIn("exec", fake.replace("sys.exit", ""))
        self.assertIn('if "PUT" in a or mode == "fail":\n    sys.exit(1)', fake)

    @unittest.skipUnless(have(REV), "REV が手元の履歴に無い（浅い取得）")
    def test_rev_has_the_resume_with_the_fixes(self):
        src = subprocess.run(["git", "-C", ROOT, "show", f"{REV}:tools/ops/arh_env.py"], capture_output=True,
                             text=True).stdout
        self.assertIn("def resume(", src)
        self.assertIn("if code not in (0, 2, 3, 4):", src)          # #255 E の 1
        self.assertIn("def marks_dir_ok(", src)                      # #255 E の 2

    @unittest.skipUnless(have(REV) and shutil.which("git"), "REV が手元の履歴に無い（浅い取得）")
    def test_runs_end_to_end_in_a_temp_place(self):
        tmp = tempfile.mkdtemp(prefix="arh-fault-test-")
        self.addCleanup(shutil.rmtree, tmp, True)
        src = os.path.join(tmp, "src")
        b = text()
        i = b.index(GUARD)
        j = b.index("\n", b.index("|| stop", i)) + 1
        b = b[:i] + b[j:]                                                  # 最初のホストの確かめだけを外す
        b = b.replace("SRC=/var/tmp/arh-fault-src-$RUN", f"SRC={src}", 1)
        b = b.replace("https://github.com/t0m0h1r0/ai-research-harness.git", ROOT, 1)
        self.assertNotIn("/var/tmp/arh-fault-src", b)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "ARH_", "GH_"))}
        env["HOME"] = tmp
        p = subprocess.run(["bash", "-c", b], capture_output=True, text=True, env=env, timeout=300)
        out = p.stdout + p.stderr
        self.assertEqual(p.returncode, 0, out)
        for step in ("s0", "s1", "f1", "f2", "f3", "f4", "f5", "f6", "f8", "f7"):
            self.assertRegex(out, rf"(?m)^== {step} ", step)
        # 終わりの行は標準出力の最後で照らす（#273 の V1：試す側が detached HEAD の時、git init の案内が標準エラーの最後に出て、
        # 標準出力と標準エラーを繋いだ物の終わりが外れていた。稽古の結果ではなく、照らし方の脆さ）
        self.assertTrue(p.stdout.rstrip().endswith("=== FAULT REHEARSAL END ==="), out[-300:])
        self.assertFalse(os.path.exists(src))                              # 後片付け
        self.assertIn("偽の gh への書き 0 回", out)


if __name__ == "__main__":
    unittest.main()
