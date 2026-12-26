"""tools/ops/hooks/launch_guard.py（起動の道具の中身を実行の直前に照らす hook。ARH48 の版 2）の試験。"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import old_team  # noqa: E402,F401  前の役の文字の試験
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
HOOK = os.path.join(HERE, "..", "tools", "ops", "hooks", "launch_guard.py")
_spec = importlib.util.spec_from_file_location("launch_guard", HOOK)
lg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lg)
LA = os.path.join(HERE, "..", "tools", "ops", "launch_approved.py")


class LaunchGuard(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.tool = os.path.join(self.d, "arh-launch.py")
        with open(self.tool, "wb") as f:
            f.write(b"print('tool')\n")
        self.sha = hashlib.sha256(b"print('tool')\n").hexdigest()

    def p(self, cmd, tool="Bash"):
        return {"tool_name": tool, "tool_input": {"command": cmd, "description": "x"}}

    def dec(self, cmd, tool="Bash"):
        return lg.decide(self.p(cmd, tool), self.tool, self.sha)

    def denied(self, cmd, why, tool="Bash"):
        out = self.dec(cmd, tool)
        self.assertIsNotNone(out, cmd)
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn(why, out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_constant_is_the_launcher_on_this_tree(self):
        """定数は、この木の launch_approved.py の SHA-256（道具を変える時に、同じ PR で変える）。"""
        with open(LA, "rb") as f:
            self.assertEqual(lg.EXPECT_TOOL_SHA256, hashlib.sha256(f.read()).hexdigest())

    def test_unrelated_commands_untouched(self):
        for cmd in ("ls -la", "python3 -I tools/ops/job_state.py launch x -- y", "git status"):
            self.assertIsNone(self.dec(cmd), cmd)
        self.assertIsNone(lg.decide({"tool_name": "Read", "tool_input": {"file_path": self.tool}}, self.tool, self.sha))

    def test_run_form_passes_only_with_the_approved_file(self):
        run = "python3 -I %s --approval 1 --cwd x -- y" % self.tool
        self.assertIsNone(self.dec(run))
        self.assertIsNone(self.dec(run, "Monitor"))
        self.assertIsNone(self.dec("python3 -I %s" % self.tool))
        with open(self.tool, "ab") as f:                              # 書き換えた道具
            f.write(b"import os\n")
        self.denied(run, "SHA-256 が承認の版と違う")
        os.remove(self.tool)
        self.denied(run, "無いか、普通のファイルでない")
        other = os.path.join(self.d, "other.py")
        with open(other, "wb") as f:
            f.write(b"print('tool')\n")
        os.symlink(other, self.tool)                                    # 記号リンクで同じ中身を指す
        self.denied(run, "無いか、普通のファイルでない")

    def test_compound_commands_starting_with_the_run_form_are_denied(self):   # C の #158 重要
        base = "python3 -I %s --approval 1 --cwd x -- y" % self.tool
        for tail in ("; cp /tmp/e %s" % self.tool, " && rm -rf x", " | sh", " & sleep 1", " `id`", " $(id)", " > /tmp/x",
                     " < /etc/passwd", " 'a b'", ' "a"', "\nrm x", " {a,b}", " \\x"):
            self.denied(base + tail, "シェルの制御の記号")
        self.assertIsNone(self.dec(base + " --env WORKERS=4 --script prototypes/g1/run.py"))   # 普通の引数は通す

    def test_path_is_matched_literally(self):                                   # E の #158：re.escape
        dotted = self.tool.replace(".py", "Xpy")                               # 「.」が任意の 1 字に当たらない
        self.denied("python3 -I %s --approval 1" % dotted, "起動の形")

    def test_tool_place_is_under_the_home_claude_dir(self):                     # E の #158：TOOL の置き場
        self.assertEqual(lg.TOOL, os.path.expanduser("~/.claude/arh-launch.py"))
        self.assertTrue(os.path.isabs(lg.TOOL))

    def test_unreadable_tool_is_denied(self):
        """読めない時は止める（root では chmod で読めなくできないので、読み出しを差し替える）。"""
        def boom(*a, **k):
            raise PermissionError("no")
        lg.open = boom
        try:
            self.assertEqual(lg.tool_ok(self.tool, self.sha), "道具のファイルが読めない")
            self.denied("python3 -I %s --approval 1" % self.tool, "読めない")
        finally:
            del lg.open

    def test_other_commands_touching_the_tool_are_denied(self):
        for cmd in ("cp /tmp/evil.py %s" % self.tool, "echo x > %s" % self.tool, "rm %s" % self.tool,
                    "sed -i s/a/b/ ~/.claude/arh-launch.py", "cat ~/.claude/arh-launch-guard.py",
                    "python3 %s --approval 1" % self.tool,                 # -I が無い
                    "  python3 -I %s.bak --approval 1" % self.tool,        # 別のファイル
                    "OMP_NUM_THREADS=1 python3 -I %s" % self.tool):        # 前に環境の変数
            self.denied(cmd, "起動の形", "Bash")
        self.denied("cp x %s" % self.tool, "起動の形", "Monitor")

    def test_hook_io(self):
        """hook の入出力の形（ARH47 の記録の形：tool_name・tool_input の command・description）。"""
        bad = json.dumps(self.p("rm ~/.claude/arh-launch.py"))
        r = subprocess.run([sys.executable, "-I", HOOK], input=bad, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")
        r = subprocess.run([sys.executable, "-I", HOOK], input="not json", capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        r = subprocess.run([sys.executable, "-I", HOOK], input=json.dumps(self.p("ls")), capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout), (0, ""))


if __name__ == "__main__":
    unittest.main()
