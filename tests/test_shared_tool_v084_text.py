"""docs/shared-tool-v084-user-text.md（用意の文・戻す文）の試験。偽の置き場と偽の道具だけを使い、本物の /opt と HOME に触れない。

見る物：ホストの確かめが前の版の文と 1 字も違わない／確かめが外れれば何も替えない／途中の形からそろう／もう 1 度貼れる／戻せる。
ホストの確かめの行は、偽の環境では真か偽の 1 語に替えて流す。"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def blocks(name):
    with open(os.path.join(ROOT, "docs", name), encoding="utf-8") as f:
        return re.findall(r"^```\n(bash <<.*?)^```$", f.read(), re.S | re.M)


SETUP, BACK = blocks("shared-tool-v084-user-text.md")


def guard(text):
    (line,) = [x for x in text.splitlines() if x.startswith("[ -f /opt/arh-tool-local/leak-local.toml ]")]
    return line


# 偽の team.py：check は CHECK=ng で落ちる。line は写しの版と pin から 1 行を作る。
TEAM = """import os, re, sys
tool = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
log = os.environ['LOG']
open(log, 'a').write(sys.argv[1] + '\\n')
if sys.argv[1] == 'check':
    sys.exit(1 if os.environ.get('CHECK') == 'ng' else 0)
v = re.search(r'"([^"]+)"', open(os.path.join(tool, 'arh', '__init__.py')).read()).group(1)
print(f'【版】規則と道具 v{v}（0000000）。ずれ：{os.environ.get("DRIFT", "無い")}。')
"""
# 偽の arh_env.py：update は NEW の commit へ替える。FAIL=1 なら何も替えずに落ちる。
ENVPY = """import os, subprocess, sys
tool = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
open(os.environ['LOG'], 'a').write('update ' + sys.argv[-1] + '\\n')
if os.environ.get('FAIL'):
    sys.exit(1)
subprocess.run(['git', '-C', tool, 'checkout', '-q', os.environ['NEW']], check=True)
open(os.environ['PINF'], 'w').write(os.environ['NEW'] + '\\n')
"""


class V084TextTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="arh-v084-text-")
        self.addCleanup(shutil.rmtree, self.d, True)
        self.log = os.path.join(self.d, "log")
        self.tool = os.path.join(self.d, "tool")
        self.pin = os.path.join(self.d, "pin")
        self.env = {"PATH": os.environ["PATH"], "HOME": self.d, "LOG": self.log, "PINF": self.pin,
                    "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"}
        for n, text in (("tools/ops/team.py", TEAM), ("tools/ops/arh_env.py", ENVPY), ("arh/hooks/pre-push", "exit 0\n")):
            self.write(n, text)
        self.git("init", "-q")
        self.old = self.commit("0.8.3")
        self.new = self.commit("0.8.4")
        self.other = self.commit("0.9.9")
        self.env["NEW"] = self.new
        self.put(self.old, self.old)

    def write(self, rel, text):
        p = os.path.join(self.tool, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)

    def git(self, *a):
        return subprocess.run(["git", "-C", self.tool, "-c", "user.name=t", "-c", "user.email=t@invalid", *a],
                              check=True, capture_output=True, text=True, env=self.env).stdout.strip()

    def commit(self, version):
        self.write("arh/__init__.py", f'__version__ = "{version}"\n')
        self.git("add", "-A")
        self.git("commit", "-qm", version)
        return self.git("rev-parse", "HEAD")

    def put(self, head, pin):
        self.git("checkout", "-q", head)
        with open(self.pin, "w") as f:
            f.write(pin + "\n")

    def now(self):
        with open(self.pin) as f:
            return self.git("rev-parse", "HEAD"), f.read().strip()

    def paste(self, text, ok=True, **env):
        t = text.replace(guard(text), ("true" if ok else "false") + ' || stop "研究のホストと確かめられない（何も替えていない）"', 1)
        t = t.replace("A=/opt/arh-tool;", f"A={self.tool};", 1).replace("P=/opt/arh-tool-local/pin", f"P={self.pin}", 1)
        t = t.replace("V=375d1fab3bc82cbd201e77c09e68fed9d0e7f0c2", f"V={self.old}", 1)
        self.assertNotIn("/opt/", t)
        if os.path.exists(self.log):
            os.remove(self.log)
        p = subprocess.run(["bash", "-c", t], capture_output=True, text=True, timeout=60, env={**self.env, **env})
        calls = open(self.log).read().splitlines() if os.path.exists(self.log) else []
        return p.stdout.strip().splitlines()[-1], calls

    def test_guard_is_the_same_as_before(self):
        before = guard(blocks("shared-tool-v083-user-text.md")[0])
        self.assertEqual(guard(SETUP), before)
        self.assertEqual(guard(BACK), before)

    def test_nothing_happens_when_a_check_fails(self):
        for text in (SETUP, BACK):
            last, calls = self.paste(text, ok=False)
            self.assertEqual((calls, self.now()), ([], (self.old, self.old)))
            self.assertIn("研究のホストと確かめられない", last)
        self.write("arh/__init__.py", "dirty\n")
        for text in (SETUP, BACK):
            last, calls = self.paste(text)
            self.assertEqual(calls, [])
            self.assertIn("手の変更", last)
        self.git("checkout", "-q", "--", "arh/__init__.py")
        for head, pin in ((self.other, self.other), (self.old, self.other)):
            self.put(head, pin)
            for text in (SETUP, BACK):
                last, calls = self.paste(text)
                self.assertEqual((calls, self.now()), ([], (head, pin)))
                self.assertIn("でもない", last)
        self.put(self.old, self.old)
        last, calls = self.paste(SETUP, CHECK="ng")
        self.assertEqual((calls, self.now()), (["check"], (self.old, self.old)))
        self.assertIn("版と同じでない", last)

    def test_update_then_paste_again(self):
        for _ in range(2):
            last, calls = self.paste(SETUP)
            self.assertIn("== 用意できた", last)
            self.assertEqual(calls, ["check", "update v0.8.4", "line"])
            self.assertEqual(self.now(), (self.new, self.new))

    def test_half_done_state_is_aligned(self):
        for head, pin in ((self.new, self.old), (self.old, self.new)):
            self.put(head, pin)
            last, _ = self.paste(SETUP)
            self.assertIn("== 用意できた", last)
            self.assertEqual(self.now(), (self.new, self.new))

    def test_failed_update_and_drift_stop(self):
        last, calls = self.paste(SETUP, FAIL="1")
        self.assertIn("版の更新が通らない", last)
        self.assertEqual((calls, self.now()), (["check", "update v0.8.4"], (self.old, self.old)))
        last, _ = self.paste(SETUP, DRIFT="pin")
        self.assertIn("版の行にずれ", last)

    def test_back_from_every_state(self):
        for head, pin in ((self.new, self.new), (self.new, self.old), (self.old, self.new), (self.old, self.old)):
            self.put(head, pin)
            last, _ = self.paste(BACK)
            self.assertIn("== v0.8.3 に戻した", last, (head, pin))
            self.assertEqual(self.now(), (self.old, self.old))

    def test_no_forbidden_words(self):
        for t in (SETUP, BACK):
            for bad in ("systemctl", "reboot", "settings.json", "rm ", "sudo", "team.py off"):
                self.assertNotIn(bad, t)


if __name__ == "__main__":
    unittest.main()
