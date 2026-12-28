"""tools/ops/hooks/no_wait.py（前面の待ち・見張りを拒む hook。ユーザーの判断その 40 の 2）の試験。止める形・通す形の表と、
連打の数え方（置き換えの防ぎ）、hook の入出力の形。"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import old_team  # noqa: E402,F401  前の役の文字の試験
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
    "ヒアドキュメントの後の本物の待ち": "cat > a <<'EOF'\nx\nEOF\nsleep 600",
    "語の並びでも待ちの合計が長い": "for u in a b c d; do pgrep -f $u; sleep 20; done",
    "seq の繰り返しの短い待ち": "for i in $(seq 1 50); do pgrep -f x && sleep 5; done",
    "引用符の外の見張り": "echo 'start'; while pgrep -f train.py; do sleep 10; done",
    "ls の見張り": "until ls /tmp/done; do sleep 5; done",
    "grep の見張り": "while ! grep -q finished run.log; do sleep 5; done",
    "cat の見張り": "until [ \"$(cat state)\" = done ]; do cat state; sleep 3; done",
    # E の #142 の 2 回目：引用符の中の命令の置き換えと、確かめの語の無い while・until の見張り
    "引用符の中の $(grep) の until": 'until [ "$(grep -c done run.log)" -gt 0 ]; do sleep 5; done',
    "引用符の中の ` ` の while": 'while [ "`jobs -p`" ]; do sleep 2; done',
    "確かめの語の無い until": "until [ $n -ge 10 ]; do n=$((n+1)); sleep 3; done",
    "通信の until でも長い待ち": "until git fetch origin; do sleep 120; done",
    "引用符の中の $( ) の長い待ち": 'x="$(sleep 120)"',
    "引用符の中の ` ` の長い待ち": 'x="`sleep 120`"',
    "引用符の中の $( ) の追いかけ": 'line="$(tail -f run.log)"',
    "for と ls の見張り": "for i in $(seq 1 20); do ls /tmp/done && break; sleep 5; done",
    "for と grep の見張り": "for i in $(seq 1 20); do grep -q ok run.log && break; sleep 5; done",
    "for と cat の見張り": "for i in $(seq 1 20); do cat state; sleep 5; done",
    # E の #142 の 3 回目：繰り返しの後の通信の命令で、繰り返しの見張りが通っていた
    "until の後に git push": "until [ -f done ]; do sleep 20; done; git push origin b",
    "while の後に curl": "while pgrep -f x; do sleep 5; done && curl -s https://example.invalid/x",
    "for の見張りの後に gh pr create": "for i in $(seq 1 30); do gh run view 1 --json status; sleep 10; done; gh pr create --fill",
    "待ち直しの後に別の長い待ち": "for i in 1 2 3; do git fetch && break; sleep 2; done; sleep 300",
    "条件に done の語がある until": "until [ -f /tmp/done ]; do sleep 20; done; git push origin b",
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
    # E の #142 の実測の誤りの類型（記録の文そのものではなく、同じ形の合成）
    "ファイルを書くヒアドキュメント": "cat > note.md <<'EOF'\n## 手順\nwhile pgrep -f x; do sleep 60; done は使わない。\ncat と ls で確かめる。\nEOF",
    "python のヒアドキュメント": "python3 - <<'EOF'\nimport time\nwhile True:\n    time.sleep(300)  # sleep 300\nEOF",
    "<<- と引用なしの区切り": "cat <<-END > x.sh\n\twhile true; do tail -f log; done\n\tEND",
    "二重の引用符の中の文": 'gh pr comment 5 --body "watch -n 5 は使わない。 sleep 600 も。"',
    "単一の引用符の中の命令の形": "echo 'x; sleep 300; tail -f log'",
    "待ち直し（式の待ち・fetch）": "for i in 1 2 3; do git fetch origin && break; sleep $((2**i)); done",
    "kill と短い待ちと 1 回の確かめ": "kill 1234; sleep 2; ps -p 1234 || echo gone",
    "語の並びの短い確かめ": "for u in arh-a arh-f; do systemctl is-active x@$u; sleep 1; done",
    "while read の流れ処理と短い待ち": "gh api x --jq '.[]' | while read n; do gh api y/$n >/dev/null; sleep 1; done",
    "通信の until と短い待ち": "until git push origin b; do sleep 5; done",
    "引用符の中の文の $( ) は残しても待ちでない": 'echo "today: $(date)"',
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

    def _burst(self, cmds, session):
        """続けて流した時に、何番目が止まったか（1 始まり。止まらなければ None）。"""
        for i, c in enumerate(cmds):
            if self.dec(c, session=session, now=2000.0 + i) is not None:
                return i + 1
        return None

    def test_different_searches_are_counted_apart(self):                        # #320
        many = {
            "single": [f"git grep -n '{w}' -- docs/n.md" for w in "abcdef"],
            "double": [f'git grep -n "{w}" -- docs/n.md' for w in "abcdef"],
            "tail": ["grep -n a " + "p" * 300 + w for w in "abcdef"],
            "inside-spaces": ["grep -n 'a b' f", "grep -n 'a  b' f", "grep -n 'a   b' f", "grep -n 'a    b' f"],
            "substitution": [f'ls "$(cat {w})"' for w in "abcdef"],
        }
        for name, cmds in many.items():
            with self.subTest(name):
                self.assertIsNone(self._burst(cmds, name))

    def test_the_same_probe_stops_at_the_same_count(self):                      # #320：直す前と同じ回数
        for i, cmd in enumerate(["git grep -n 'a' -- d", 'gh api "repos/o/r" -q .x', "grep -n a " + "p" * 400]):
            with self.subTest(cmd=cmd[:40]):
                self.assertEqual(self._burst([cmd] * 6, f"same{i}"), nw.REPEAT + 1)
        spaced = ["ls  -l 'a b'", "ls -l  'a b'", "ls\t-l 'a b'", "  ls -l 'a b' "]   # 引用符の外の空白の違いは同じ物
        self.assertEqual(self._burst(spaced, "spaces"), nw.REPEAT + 1)

    def test_state_keeps_no_command_text(self):                                 # #320
        for i in range(nw.REPEAT):
            self.dec("grep -n 'SECRETWORD' plainfile", session="st", now=3000.0 + i)
        for name in os.listdir(self.tmp.name):
            with open(os.path.join(self.tmp.name, name)) as f:
                text = f.read()
            for word in ("SECRETWORD", "plainfile", "grep"):
                self.assertNotIn(word, text)

    def test_quoted_probe_words_are_not_counted(self):
        # 投稿の本文（引用符の中）の確かめの語は、連打に数えない（E の #142 の重要 1 の類型）
        for i in range(nw.REPEAT + 3):
            self.assertIsNone(self.dec('gh pr comment 5 --body "pgrep で見る"', now=1000.0 + i))

    def test_writes_and_runs_are_not_counted_as_probes(self):
        for i in range(nw.REPEAT + 3):
            self.assertIsNone(self.dec("python3 -m unittest discover -s tests", now=1000.0 + i))
            self.assertIsNone(self.dec("git push origin b", now=1000.0 + i))

    def test_monitor_calls_are_not_stopped(self):
        # E の harness #65 7355242347：Monitor の until の待ち（正しい待ち方）を止めていた。G が再現：Monitor の命令は
        # この hook に届く。Monitor の入力（command・description・timeout_ms、または ws）は止めない
        cmd = "until [ -f /tmp/done ]; do sleep 10; done; echo ready"
        for payload in ({"tool_name": "Bash", "tool_input": {"command": cmd, "description": "d", "timeout_ms": 300000}},
                        {"tool_name": "Monitor", "tool_input": {"command": cmd, "description": "d", "timeout_ms": 300000}},
                        {"tool_name": "Monitor", "tool_input": {"ws": {"url": "wss://x"}, "description": "d", "timeout_ms": 1000}}):
            with self.subTest(payload=payload):
                self.assertIsNone(nw.decide({**payload, "session_id": "m"}, now=1.0, state_dir=self.tmp.name))
        # Bash の同じ命令（timeout は ms でも鍵の名が違う）は止める
        out = nw.decide({"tool_name": "Bash", "tool_input": {"command": cmd, "timeout": 120000}, "session_id": "m"},
                        now=1.0, state_dir=self.tmp.name)
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_key_names_are_logged_without_values(self):
        path = os.path.join(self.tmp.name, "keys-s_9.json")
        for i in range(8):
            nw.decide({"tool_name": "Bash", "tool_input": {"command": "echo secret-value-x", "timeout_ms": 5},
                       "session_id": "s/9"}, now=1.0 + i, state_dir=self.tmp.name)
            self.assertEqual(len(json.load(open(path))), min(i + 1, 5))         # 最初の 5 回だけ。6 回目からは書かない（E の #146）
        rows = json.load(open(path))
        self.assertEqual(rows[0], {"tool_name": "Bash", "keys": ["command", "timeout_ms"]})
        self.assertNotIn("secret-value-x", open(path).read())                 # 値は書かない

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
