"""tools/ops/meter_roles.py（全部の役割の利用の集計）の試験。偽の会話の記録は、実物の行の欄（turnOrigin・origin・fromAnotherSession・
promptSource・isMeta・isCompactSummary、queue-operation の operation、attachment の hook）の形から作った。"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import old_team  # noqa: E402,F401  前の役の文字の試験
import datetime as dt
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools", "ops"))
spec = importlib.util.spec_from_file_location("meter_roles", os.path.join(HERE, "..", "tools", "ops", "meter_roles.py"))
MR = importlib.util.module_from_spec(spec)
spec.loader.exec_module(MR)
T0 = dt.datetime(2026, 12, 7, 10, 0, 0, tzinfo=dt.timezone.utc)
SINCE, UNTIL = "2026-12-07T10:00:00Z", "2026-12-07T12:00:00Z"
SECRET = "会話の中身の字"


def at(m):
    return (T0 + dt.timedelta(minutes=m)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def user(m, text=SECRET, **k):
    return {"type": "user", "timestamp": at(m), "isSidechain": False, "message": {"role": "user", "content": text}, **k}


PEER = dict(turnOrigin="system", fromAnotherSession=True, promptSource="system", isMeta=True)
TIMER = dict(turnOrigin="system", promptSource="system", isMeta=True)
TASK = dict(turnOrigin="task_notification", origin={"kind": "task-notification"}, promptSource="system")
HUMAN = dict(turnOrigin="human", origin={"kind": "human"}, promptSource="sdk")
AGENT = dict(turnOrigin="peer", origin={"kind": "peer"}, promptSource="system")


def answer(m, ident, ctx, out, side=False):
    return {"type": "assistant", "timestamp": at(m), "isSidechain": side, "message": {
        "id": ident, "content": [{"type": "text", "text": SECRET}],
        "usage": {"input_tokens": 1, "output_tokens": out, "cache_read_input_tokens": ctx - 3, "cache_creation_input_tokens": 2, "service_tier": "x"}}}


def hook(role, m=-600):
    return {"type": "attachment", "timestamp": at(m), "attachment": {"type": "hook_success", "hookEvent": "SessionStart",
                                                                         "content": "【役割 %s の待ちの今の状態（基盤の hook）】" % role}}


class Roles(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)

    def put(self, name, rows):
        p = os.path.join(self.d, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write("壊れた行\n" + "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n[]\n")
        return p

    def run_it(self, *more):
        o = io.StringIO()
        return MR.main(["--since", SINCE, "--until", UNTIL, "--dir", self.d, *more], o), o.getvalue()

    def test_counts_causes_and_context(self):
        self.put("x1.jsonl", [
            hook("C"), user(-60, **PEER), answer(-59, "old", 9000, 9000),                        # 窓の前
            answer(1, "a0", 100000, 10), user(2, **PEER), answer(3, "a1", 200000, 1000), answer(3, "a1", 200000, 1000),      # 同じ応答の 2 行め
            {**user(4), "message": {"content": [{"type": "tool_result", "content": SECRET}]}}, answer(5, "a2", 300000, 2000),
            user(6, **TASK), answer(7, "a3", 400000, 3000), user(8, **TIMER), user(9, **HUMAN), answer(10, "a4", 500000, 4000),
            user(11, **AGENT), user(12, isCompactSummary=True, turnOrigin="system"), user(13, "<command-name>/compact</command-name>"),
            {"type": "queue-operation", "operation": "remove", "timestamp": at(14), "content": SECRET},
            {"type": "queue-operation", "operation": "enqueue", "timestamp": at(14), "content": SECRET},
            answer(15, "zero", 3, 0) | {"message": {"id": "zero", "usage": {"input_tokens": 0, "output_tokens": 0}}}, user(500, **HUMAN)])
        self.put("x1/subagents/agent-1.jsonl", [answer(20, "s1", 50000, 7000, side=True), answer(-20, "s0", 5, 5, side=True)])
        code, out = self.run_it()
        self.assertEqual(code, 0)
        self.assertIn("| C | 1 | 5 | 300／500 | 10 | 1 | 1・1・7 |", out)
        self.assertIn("| C | 5 | 1（1） | 1（2） | 1（0） | 1（1） | 1（0） | 0（0） | 1 | <!-- 窓の前からの続きの応答 1 -->", out)
        for word in (SECRET, "x1", "agent-1", self.d):
            self.assertNotIn(word, out)                                                     # 中身・識別・場所を出さない

    def test_a_talk_whose_role_is_not_clear_is_not_guessed(self):
        self.put("p.jsonl", [hook("E"), hook("E"), hook("E"), hook("A"), user(1, **PEER), answer(2, "a", 10000, 1000)])
        self.put("q.jsonl", [hook("E"), hook("E"), hook("A"), user(1, **PEER), answer(2, "b", 20000, 1000)])
        self.put("r.jsonl", [user(1, "【役割 B の待ちの今の状態", **PEER), answer(2, "c", 40000, 1000)])           # hook でない字は数えない
        out = self.run_it()[1]
        self.assertIn("| E | 1 | 1 | 10／10 |", out)
        self.assertIn("| 分からない | 2 | 2 | 30／40 |", out)
        self.assertNotIn("| B |", out)

    def test_two_talks_of_one_role_are_added(self):
        for n in "pq":
            self.put(n + ".jsonl", [hook("F"), user(1, **PEER), answer(2, n, 10000, 1000)])
        self.assertIn("| F | 2 | 2 |", self.run_it()[1])

    def test_links_are_not_read_and_nothing_is_an_error(self):
        out = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, out)
        p = os.path.join(out, "z.jsonl")
        with open(p, "w", encoding="utf-8") as f:
            f.write(json.dumps(hook("F")) + "\n" + json.dumps(answer(2, "n", 10000, 1000)))
        os.symlink(p, os.path.join(self.d, "z.jsonl"))
        self.assertEqual(self.run_it()[0], 1)

    def test_bad_times(self):
        for a in (["--since", "きのう"], ["--since", UNTIL, "--until", SINCE], ["--since", SINCE, "--until", "x"]):
            self.assertEqual(MR.main([*a, "--dir", self.d], io.StringIO()), 2)


if __name__ == "__main__":
    unittest.main()
