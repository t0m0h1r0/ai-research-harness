"""tools/ops/role_start.py の試験。偽の claude と偽の tmux だけを使う（本物の道は渡さない。道具に既定の道は無い）。"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TOOL = os.path.join(ROOT, "tools", "ops", "role_start.py")
PROJECT = os.path.join(ROOT, "profiles", "basilisk-cupy", "project.toml")

# 偽の claude：agents --json は、置き場の list.json をそのまま出す。
CLAUDE = """#!%s
import os, sys
d = os.path.dirname(os.path.abspath(__file__))
if sys.argv[1:] != ['agents', '--json']:
    sys.exit(9)
sys.stdout.write(open(os.path.join(d, 'list.json')).read())
"""
# 偽の tmux：呼ばれた事を log に足し、ADD（役の頭の名の行の数）だけ一覧に足す。
TMUX = """#!%s
import json, os, sys
d = os.path.dirname(os.path.abspath(__file__))
open(os.path.join(d, 'tmux.log'), 'a').write(json.dumps(sys.argv[1:]) + '\\n')
if os.environ.get('TMUX_FAIL'):
    sys.exit(1)
p = os.path.join(d, 'list.json')
rows = json.load(open(p))
role = sys.argv[sys.argv.index('-s') + 1][-1]
for _ in range(int(os.environ.get('ADD', '1'))):
    rows.append(dict(cwd=sys.argv[sys.argv.index('-c') + 1], name='【' + role + ' 偽】', pid=os.getppid()))
json.dump(rows, open(p, 'w'))
"""


def dead_pid():
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


class RoleStartTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="arh-role-start-")
        self.addCleanup(shutil.rmtree, self.d, True)
        self.place, self.state = os.path.join(self.d, "team"), os.path.join(self.d, "state")
        os.makedirs(self.place)
        for name, text in (("claude", CLAUDE), ("tmux", TMUX)):
            path = os.path.join(self.d, name)
            with open(path, "w") as f:
                f.write(text % sys.executable)
            os.chmod(path, 0o755)
        self.listing([])
        self.decisions = os.path.join(self.d, "decisions.md")
        with open(self.decisions, "w", encoding="utf-8") as f:
            f.write("| 2027-01-01 | 役の起動：K | 100001 |\n| 2027-01-01 | 役の起動：K | 100002 |\n"
                    "| 2027-01-01 | 役の起動：V | 100003 |\n| 2027-01-01 | ほかの承認 | 100004 |\n")

    def listing(self, rows):
        with open(os.path.join(self.d, "list.json"), "w") as f:
            json.dump(rows, f)

    def row(self, role, pid=None, cwd=None, name=None):
        return dict(cwd=cwd or self.place, name=name or f"【{role} 整備】", pid=pid or os.getpid())

    def record(self, role, pid):
        os.makedirs(self.state, exist_ok=True)
        with open(os.path.join(self.state, f"{role}.json"), "w") as f:
            json.dump(dict(pid=pid), f)

    def call(self, verb, role="K", approval="100001", **env):
        p = subprocess.run([sys.executable, "-I", TOOL, verb, role, "--approval", approval, "--state", self.state,
                            "--place", self.place, "--claude", os.path.join(self.d, "claude"),
                            "--tmux", os.path.join(self.d, "tmux"), "--project", PROJECT,
                            "--decisions", self.decisions, "--tries", "2"],
                           capture_output=True, text=True, timeout=60, env={"PATH": "/usr/bin:/bin", "HOME": self.d, **env})
        return p.returncode, p.stdout

    def launches(self):
        p = os.path.join(self.d, "tmux.log")
        if not os.path.exists(p):
            return 0
        with open(p) as f:
            return len(f.read().splitlines())

    def refused(self, verb="start", **kw):
        before = self.launches()
        code, out = self.call(verb, **kw)
        self.assertEqual((code, self.launches()), (2, before), out)
        return out

    def test_start_once(self):
        self.record("K", dead_pid())
        code, out = self.call("plan")
        self.assertEqual((code, self.launches()), (0, 0), out)
        self.assertIn("claude-sonnet-5-6", out)
        code, out = self.call("start")
        self.assertEqual((code, self.launches()), (0, 1), out)

    def test_duplicate(self):
        self.record("K", dead_pid())
        self.listing([self.row("K")])
        self.assertIn("一覧に在る", self.refused())
        self.listing([self.row("K", cwd="/elsewhere")])                    # 場所の外でも数える
        self.assertIn("一覧に在る", self.refused())

    def test_unknown_whether_stopped(self):
        self.assertIn("記録が無いか", self.refused())                      # 記録が無い
        self.record("K", os.getpid())
        self.assertIn("残っている", self.refused())                        # 処理が残る
        self.record("K", 0)
        self.assertIn("残っている", self.refused())
        self.record("K", dead_pid())
        self.listing([self.row("K", name="無名")])
        self.assertIn("分からない会話", self.refused())
        with open(os.path.join(self.d, "list.json"), "w") as f:
            f.write("not json")
        self.assertIn("一覧が読めない", self.refused())
        self.listing([{"name": "【K】"}])
        self.assertIn("形の分からない行", self.refused())

    def test_held_role(self):
        self.record("K", dead_pid())
        self.assertEqual(self.call("hold")[0], 0)
        self.assertIn("わざと止めた", self.refused())
        self.assertEqual(self.call("release", approval="100002")[0], 0)
        self.assertEqual(self.call("start")[0], 0)

    def test_number_used_once(self):
        self.record("K", dead_pid())
        self.assertEqual(self.call("start")[0], 0)
        self.listing([])
        self.record("K", dead_pid())
        self.assertIn("使った物", self.refused())

    def test_approval_must_name_the_role(self):
        self.record("K", dead_pid())
        for n in ("100003", "100004", "999999", "", "abc"):
            self.refused(approval=n)
        self.assertFalse(os.path.exists(os.path.join(self.state, "used")))

    def test_after_start_checks(self):
        for i, env in enumerate(({"ADD": "0"}, {"ADD": "2"}, {"TMUX_FAIL": "1"})):
            shutil.rmtree(self.state, True)
            self.listing([])
            self.record("K", dead_pid())
            code, out = self.call("start", **env)
            self.assertEqual(code, 3, (env, out))
            self.listing([])
            self.assertIn("残っている", self.refused(approval="100002"))    # 分からないままは、次を起こさない

    def test_adopt(self):
        self.refused("adopt")
        self.listing([self.row("K")])
        self.assertEqual(self.call("adopt")[0], 0)
        self.listing([])
        self.assertIn("残っている", self.refused())

    def test_no_bulk_and_no_stop(self):
        with open(TOOL, encoding="utf-8") as f:
            text = f.read()
        for bad in ("kill-session", "kill-server", "terminate(", ".kill()", '"all"', "archive"):
            self.assertNotIn(bad, text)


if __name__ == "__main__":
    unittest.main()
