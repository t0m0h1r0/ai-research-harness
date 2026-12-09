"""tools/ops/measure_hook_v062.sh（v0.6.2 の条件 6 の試験用のホストの側の測り）の、流さずに見られる守りの試験。"""
import os
import re
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BODY = os.path.join(ROOT, "tools", "ops", "measure_hook_v062.sh")


def text():
    with open(BODY, encoding="utf-8") as f:
        return f.read()


class MeasureHookTests(unittest.TestCase):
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
        self.assertIn("TIMEOUT = 20", hook)
        self.assertIn("確かめられなかった（{TIMEOUT} 秒で打ち切った）", hook)
        self.assertIn("確かめられなかった（20 秒で打ち切った）", text())


if __name__ == "__main__":
    unittest.main()
