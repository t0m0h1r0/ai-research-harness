"""arh/hooks/send_guard.py（#69）の試験。合成の ID・本文だけ。既定が deny であること、決まった形だけが allow。"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("send_guard", os.path.join(HERE, "..", "arh", "hooks", "send_guard.py"))
sg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sg)

OK_SID = "session_" + "A1b2C3d4E5f6G7h8"        # 合成の ID
OTHER_SID = "session_" + "Z9y8X7w6V5u4T3s2"
CFG = {"allowed_session": OK_SID, "repo": "t0m0h1r0/ai-research-harness", "issue": 23}
URL = "https://github.com/t0m0h1r0/ai-research-harness/issues/23#issuecomment-1234567890"


def ev(sid=OK_SID, msg=None, extra=None, tool=sg.TOOL):
    ti = {"session_id": sid, "message": sg.expected_message(URL) if msg is None else msg}
    ti.update(extra or {})
    return {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": ti}


class DecideTests(unittest.TestCase):
    def test_only_the_exact_form_is_allowed(self):
        self.assertEqual(sg.decide(ev(), CFG)[0], "allow")

    def test_everything_else_is_denied(self):
        good = sg.expected_message(URL)
        cases = {
            "別の相手": ev(sid=OTHER_SID),
            "ほかの引数（priority）": ev(extra={"priority": "now"}),
            "1 語足す": ev(msg=good + " ついでに"),
            "先頭を変える": ev(msg=good.replace("【G 基盤開発】", "【G】")),
            "URL が 2 つ": ev(msg=good.replace(URL, URL + " " + URL)),
            "別の Issue": ev(msg=sg.expected_message(URL.replace("/issues/23#", "/issues/24#"))),
            "別のリポジトリ": ev(msg=sg.expected_message(URL.replace("ai-research-harness", "other"))),
            "コメントでない URL": ev(msg=sg.expected_message("https://github.com/t0m0h1r0/ai-research-harness/issues/23")),
            "別の道具": ev(tool="mcp__claude-code-remote__create_session"),
            "型が違う": {"tool_name": sg.TOOL, "tool_input": {"session_id": 1, "message": good}},
            "引数が無い": {"tool_name": sg.TOOL, "tool_input": {"session_id": OK_SID}},
            "入力が辞書でない": ["x"],
        }
        for name, e in cases.items():
            with self.subTest(name=name):
                d, why = sg.decide(e, CFG)
                self.assertEqual(d, "deny")
                self.assertNotIn(OK_SID, why)
                self.assertNotIn(OTHER_SID, why)


class MainTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = os.path.join(self.tmp.name, "send-guard.json")
        with open(self.cfg, "w") as f:
            json.dump(CFG, f)

    def run_main(self, payload, cfg=None):
        out = io.StringIO()
        rc = sg.main(io.StringIO(payload), out, {sg.CONFIG_ENV: cfg or self.cfg})
        return rc, json.loads(out.getvalue())["hookSpecificOutput"]

    def test_allow_and_output_shape(self):
        rc, o = self.run_main(json.dumps(ev()))
        self.assertEqual((rc, o["hookEventName"], o["permissionDecision"]), (0, "PreToolUse", "allow"))

    def test_default_is_deny(self):
        for payload in ("not json", "", json.dumps(ev(sid=OTHER_SID))):
            self.assertEqual(self.run_main(payload)[1]["permissionDecision"], "deny", payload[:20])
        missing = os.path.join(self.tmp.name, "none.json")
        self.assertEqual(self.run_main(json.dumps(ev()), missing)[1]["permissionDecision"], "deny")
        for bad in ({"allowed_session": OK_SID, "repo": "x/y"}, {**CFG, "extra": 1}, {**CFG, "issue": True},
                    {**CFG, "allowed_session": "not-a-session"}, {**CFG, "repo": "a/b/c"}):
            with open(self.cfg, "w") as f:
                json.dump(bad, f)
            self.assertEqual(self.run_main(json.dumps(ev()))[1]["permissionDecision"], "deny", bad)

    def test_unexpected_error_is_deny(self):
        orig = sg.decide
        sg.decide = lambda e, c: 1 / 0
        try:
            self.assertEqual(self.run_main(json.dumps(ev()))[1]["permissionDecision"], "deny")
        finally:
            sg.decide = orig

    def test_no_network_and_no_subprocess_in_the_tool(self):
        # 外への通信をしない（F の条件）：道具は socket・urllib・subprocess・http を読み込まない
        src = open(os.path.join(HERE, "..", "arh", "hooks", "send_guard.py"), encoding="utf-8").read()
        for mod in ("socket", "urllib", "subprocess", "http.client", "requests"):
            self.assertNotRegex(src, rf"^\s*(import|from)\s+{mod}\b", mod)


if __name__ == "__main__":
    unittest.main()
