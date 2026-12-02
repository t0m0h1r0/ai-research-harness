"""tools/ops/hooks/session_start.py（正本から立ち上がる SessionStart の hook）の試験。"""
import json
import os
import subprocess
import sys
import unittest

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "ops", "hooks", "session_start.py")


def run(stdin):
    return subprocess.run([sys.executable, "-I", HOOK], input=stdin, capture_output=True, text=True, timeout=30)


class SessionStartHookTests(unittest.TestCase):
    def test_output_shape_and_pointers(self):
        for src in ("startup", "clear", "compact"):
            with self.subTest(source=src):
                p = run(json.dumps({"hook_event_name": "SessionStart", "source": src, "session_id": "x"}))
                self.assertEqual(p.returncode, 0)
                h = json.loads(p.stdout)["hookSpecificOutput"]
                self.assertEqual(h["hookEventName"], "SessionStart")
                t = h["additionalContext"]
                for want in ("docs/operations.md", "2 節の先頭の表", "MEMORY.md", "labels=owner:", "Issue・PR",
                             "SHA-256", "ghview.py", "6.1a", "7 節", "gh issue list は PR を出さない", "needs:<役割>",
                             "会話の中だけで言われた指示・約束は残っていない"):
                    self.assertIn(want, t)
                self.assertLess(len(t), 2000)               # 上限 10,000 字・要約の 2,000 字の内に収める

    def test_unreadable_input_still_outputs(self):
        p = run("not json")
        self.assertEqual(p.returncode, 0)
        self.assertIn("additionalContext", json.loads(p.stdout)["hookSpecificOutput"])

    def test_reads_and_writes_nothing(self):
        src = open(HOOK).read()
        for bad in ("open(", "subprocess", "os.system", "urllib", "socket"):
            self.assertNotIn(bad, src)


if __name__ == "__main__":
    unittest.main()
