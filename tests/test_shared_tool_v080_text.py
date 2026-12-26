"""docs/shared-tool-v080-user-text.md（新しい体制の用意の文・直す文・戻す文）の試験。偽の道具だけを呼び、本物の /opt と HOME に触れない。

見る物：ホストの確かめが前の文と 1 字も違わない／確かめが外れれば何も呼ばない／段の順と、止まった段の後ろが流れない事／もう 1 度貼れる事／
文が呼ぶ team.py の命令が本物に在る事。"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
STEPS = ["update --tag v0.8.0", "hook", "build", "check"]


def blocks(name):
    with open(os.path.join(ROOT, "docs", name), encoding="utf-8") as f:
        return [b.strip() for b in re.findall(r"^```\n(.*?)^```$", f.read(), re.S | re.M)]


SETUP, FIX, OFF = blocks("shared-tool-v080-user-text.md")
GUARD = blocks("shared-tool-v060-user-text.md")[0].splitlines()[1][len("if "):-len("; then")]


class V080TextTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="arh-v080-text-")
        self.addCleanup(shutil.rmtree, self.d, True)
        self.log = os.path.join(self.d, "log")
        ops = os.path.join(self.d, "tool", "tools", "ops")
        os.makedirs(ops)
        for n in ("arh_env.py", "team.py"):
            with open(os.path.join(ops, n), "w") as f:
                f.write("import os, sys\na = sys.argv[1:]\n"
                        f"open({self.log!r}, 'a').write(' '.join(a) + '\\n')\n"
                        "if a[0] == 'build': os.mkdir(a[1])\n"
                        "sys.exit(1 if os.environ.get('FAIL') in a else 0)\n")

    def paste(self, guard=True, fail=""):
        t = SETUP.replace(GUARD, "true" if guard else "false", 1).replace("A=/opt/arh-tool", f"A={self.d}/tool", 1)
        self.assertNotIn("/opt/", t)
        p = subprocess.run(["bash", "-c", t], capture_output=True, text=True, timeout=60, env={"PATH": os.environ["PATH"], "HOME": self.d, "FAIL": fail})
        calls = open(self.log).read().splitlines() if os.path.exists(self.log) else []
        if calls:
            os.remove(self.log)
        return p.stdout.strip().splitlines()[-1], calls

    def test_guard_is_the_same_letter_for_letter(self):
        self.assertEqual(SETUP.count(GUARD), 1)
        self.assertTrue(SETUP.splitlines()[1].startswith("if " + GUARD + " && python3 -I "))

    def test_nothing_runs_on_another_host(self):
        last, calls = self.paste(guard=False)
        self.assertEqual(calls, [])
        self.assertIn("=== 止めた", last)

    def test_order_and_second_paste(self):
        last, calls = self.paste()
        self.assertIn("== 用意できた", last)
        self.assertEqual(calls, [f"--work {self.d}/work update --tag v0.8.0", "hook",
                                 f"build {self.d}/team --host-file {self.d}/work/.arh-host.md --clones", f"check {self.d}/team"])
        last, calls = self.paste()                                                      # もう 1 度：場所は作り直さない
        self.assertIn("== 用意できた", last)
        self.assertEqual([x.split()[0] for x in calls], ["--work", "hook", "check"])

    def test_a_stop_ends_the_chain(self):
        for i, word in enumerate(("update", "hook", "build", "check")):
            shutil.rmtree(os.path.join(self.d, "team"), True)
            last, calls = self.paste(fail=word)
            self.assertIn("=== 止めた", last)
            self.assertEqual(len(calls), i + 1, word)

    def test_the_commands_exist(self):
        p = subprocess.run(["python3", "-I", os.path.join(ROOT, "tools", "ops", "team.py"), "-h"], capture_output=True, text=True)
        for text, cmd in ((SETUP, "hook"), (SETUP, "build"), (SETUP, "check"), (FIX, "fix"), (OFF, "off")):
            self.assertRegex(text, rf'(team\.py|"\$T") {cmd}\b')
            self.assertIn(cmd, p.stdout)
        for t in (FIX, OFF):
            self.assertEqual(len(t.splitlines()), 1)
        for t in (SETUP, FIX, OFF):
            for bad in ("systemctl", "reboot", "settings.json", "rm ", "sudo"):
                self.assertNotIn(bad, t)


if __name__ == "__main__":
    unittest.main()
