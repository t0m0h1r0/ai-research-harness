"""tools/ops/measure_hook_v062.sh（v0.6.2 の条件 6 の試験用のホストの側の測り）の、流さずに見られる守りの試験。"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import old_team  # noqa: E402,F401  前の役の文字の試験
import os
import re
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BODY = os.path.join(ROOT, "tools", "ops", "measure_hook_v062.sh")
SECS = 20                                          # この本文の REV の hook の TIMEOUT


def text():
    with open(BODY, encoding="utf-8") as f:
        return f.read()


class MeasureHookTests(unittest.TestCase):
    def setUp(self):
        global BODY, SECS
        BODY, SECS = self.BODY, self.SECS

    BODY, SECS = BODY, SECS
    def test_syntax(self):
        self.assertEqual(subprocess.run(["bash", "-n", BODY]).returncode, 0)

    def test_host_guard_comes_first(self):
        lines = [l for l in text().splitlines() if l.strip() and not l.lstrip().startswith("#")]
        first = next(i for i, l in enumerate(lines) if l.startswith("[ -e /etc/arh-test-host ]"))
        before = "\n".join(lines[:first])
        for verb in ("mkdir", "git ", "python3", "rm ", "gh ", ">"):
            self.assertNotIn(verb, before.replace("stop() {", ""), verb)
        self.assertIn("[ ! -e /opt/arh-tool-local ]", lines[first])

    def test_removals_and_writes_stay_in_its_place(self):
        rms = [l.split("#")[0].strip() for l in text().splitlines() if re.search(r"\brm\b", l.split("#")[0])]
        self.assertEqual(rms, ['rm -rf "$SRC"'])
        self.assertIn("SRC=/var/tmp/arh-meas-src-$RUN", text())
        self.assertNotIn("/opt/", text().replace("/opt/arh-tool-local ]", ""))   # 置き場（/opt）に書かない
        self.assertIn('--work "$W"', text())                                     # 待ちの記録は偽の作業の場所だけ

    def test_rev_has_the_hook_with_the_table_and_the_timeout_text(self):
        rev = re.search(r"^REV=([0-9a-f]{40})$", text(), re.M).group(1)
        hook = subprocess.run(["git", "-C", ROOT, "show", f"{rev}:tools/ops/hooks/session_start.py"], capture_output=True,
                              text=True).stdout
        if not hook:
            self.skipTest("REV が手元の履歴に無い")
        self.assertIn('"table", role]', hook)
        self.assertIn(f"TIMEOUT = {SECS} ", hook)
        self.assertIn("確かめられなかった（{TIMEOUT} 秒で打ち切った）", hook)
        self.assertIn(f"確かめられなかった（{SECS} 秒で打ち切った）", text())


class MeasureHookV063Tests(MeasureHookTests):
    """v0.6.3 の測り（v0.6.2 の本文の時間の値と REV・RUN だけを替えた物。#1 F の v0.6.3 の条件）。"""
    BODY, SECS = os.path.join(ROOT, "tools", "ops", "measure_hook_v063.sh"), 7

    def test_only_the_time_rev_and_run_differ_from_v062(self):
        with open(os.path.join(ROOT, "tools", "ops", "measure_hook_v062.sh"), encoding="utf-8") as f:
            old = f.read().splitlines()
        new = text().splitlines()
        self.assertEqual(len(old), len(new))
        changed = [i + 1 for i, (a, b) in enumerate(zip(old, new)) if a != b]
        self.assertEqual(changed, [2, 7, 10, 11, 54, 55])
        self.assertIn("RUN=r2", new[10])


if __name__ == "__main__":
    unittest.main()
