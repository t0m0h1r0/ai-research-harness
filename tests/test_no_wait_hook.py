"""tools/ops/hooks/no_wait.py（前面の待ち・見張りを拒む hook。ユーザーの判断その 40 の 2）の試験。止める形・通す形の表と、
連打の数え方（置き換えの防ぎ）、hook の入出力の形。"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
HOOK = os.path.join(HERE, "..", "tools", "ops", "hooks", "no_wait.py")
_spec = importlib.util.spec_from_file_location("no_wait", HOOK)
nw = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(nw)

DENY = {
    "長い sleep": "sleep 300",
    "分の sleep": "sleep 5m",
    "長さの読めない sleep": "sleep $T",
    "後ろに続く長い sleep": "make build; sleep 120; cat out.log",
    "pgrep の見張り": "while pgrep -f train.py >/dev/null; do sleep 10; done",
    "until の見張り": "until [ -f /tmp/done ]; do sleep 5; done",
    "for と sleep の見張り": "for i in $(seq 1 100); do gh run view 123 --json status; sleep 10; done",
    "while true": "while true; do date; done",
    "watch": "watch -n 5 nvidia-smi",
    "tail -f": "tail -f /var/log/x.log",
    "tail --follow": "tail --follow=name x.log",
    "timeout と tail -f": "timeout 600 tail -f run.log",
    "gh run watch": "gh run watch 123 --exit-status",
    "gh pr checks --watch": "gh pr checks 5 --watch",
    "journalctl -f": "journalctl -u arh-dispatch -f",
    "inotifywait": "inotifywait -e close_write out.json",
    "systemctl の見張り": "while systemctl is-active --quiet x; do sleep 2; done",
    "回数の決まった gh api の見張り": "for i in 1 2 3 4 5 6 7 8 9; do gh api repos/o/r/actions/runs/1; sleep 600; done",
    "待ち直しの形で長い待ち": "for i in 1 2 3; do git fetch origin && break; sleep 900; done",
    "待ち直しの形で変数の待ち": "for i in 1 2 3; do git fetch origin && break; sleep $T; done",
}
ALLOW = {
    "短い sleep": "sleep 2",
    "通信の待ち直し": "for i in 1 2 3 4; do git push -u origin b && break; sleep $((2**i)); done",
    "待ち直し（読めない長さでも通信）": "for i in 1 2 3; do git fetch origin && break; sleep 4; done",
    "普通の命令": "python3 -m unittest discover -s tests",
    "1 回の確かめ": "gh pr view 5 --json state",
    "for で sleep なし": "for f in a b c; do wc -l $f; done",
    "スクリプトの中の待ちは見えない": "python3 tools/train.py --epochs 3",
    "while read": "git log --format=%h | while read h; do echo $h; done",
    "文字列の中の sleep の語": "echo 'sleep 300 は止める'",
    "grep で sleep を探す": "grep -n 'sleep' tools/m5/auto.sh",
}


class JudgeTable(unittest.TestCase):
    def test_deny_table(self):
        for name, cmd in DENY.items():
            with self.subTest(name=name):
                self.assertIsNotNone(nw.judge(cmd), cmd)

    def test_allow_table(self):
        for name, cmd in ALLOW.items():
            with self.subTest(name=name):
                self.assertIsNone(nw.judge(cmd), cmd)


class DecideTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def dec(self, cmd, bg=None, session="s1", now=1000.0, tool="Bash"):
        ti = {"command": cmd}
        if bg is not None:
            ti["run_in_background"] = bg
        return nw.decide({"tool_name": tool, "tool_input": ti, "session_id": session}, now=now, state_dir=self.tmp.name)

    def test_deny_shape_and_alternative(self):
        out = self.dec("sleep 600")
        h = out["hookSpecificOutput"]
        self.assertEqual((h["hookEventName"], h["permissionDecision"]), ("PreToolUse", "deny"))
        self.assertIn("run_in_background", h["permissionDecisionReason"])         # 代わりの正しい道を書く

    def test_background_is_not_touched(self):
        for cmd in DENY.values():
            with self.subTest(cmd=cmd):
                self.assertIsNone(self.dec(cmd, bg=True))

    def test_other_tools_and_bad_input_do_nothing(self):
        self.assertIsNone(self.dec("sleep 600", tool="Read"))
        self.assertIsNone(nw.decide({"tool_name": "Bash", "tool_input": {"command": None}}, state_dir=self.tmp.name))

    def test_repeated_probe_is_denied_after_the_limit(self):
        # sleep を止めても、確かめの連打に置き換わるだけでは対策にならない（B その 40 の 2）
        cmd = "gh run view 123 --json status"
        outs = [self.dec(cmd, now=1000.0 + 30 * i) for i in range(nw.REPEAT + 1)]
        self.assertEqual(outs[:nw.REPEAT], [None] * nw.REPEAT)
        self.assertIn("連打", outs[-1]["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertIsNone(self.dec(cmd, session="s2", now=1100.0))                # 会話ごとに数える
        self.assertIsNone(self.dec(cmd, now=1000.0 + nw.WINDOW + 200))            # 窓の外は数えない

    def test_writes_and_runs_are_not_counted_as_probes(self):
        for i in range(nw.REPEAT + 3):
            self.assertIsNone(self.dec("python3 -m unittest discover -s tests", now=1000.0 + i))
            self.assertIsNone(self.dec("git push origin b", now=1000.0 + i))

    def test_hook_as_a_process(self):
        env = {**os.environ, "ARH_NOWAIT_STATE": self.tmp.name}
        p = subprocess.run([sys.executable, "-I", HOOK], input=json.dumps(
            {"tool_name": "Bash", "tool_input": {"command": "sleep 900"}, "session_id": "x"}),
            capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(json.loads(p.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")
        p = subprocess.run([sys.executable, "-I", HOOK], input="not json", capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual((p.returncode, p.stdout), (0, ""))                        # 読めなければ何もしない


if __name__ == "__main__":
    unittest.main()
