"""arh/usage.py（#66 T1）の試験。合成の会話の記録だけを使う（本物の記録を読まない）。出力に識別の値が入らないこと。"""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from arh import usage as us

MAP = [["^\\[A", "a"], ["^\\[G", "g"]]


def asst(mid, day, out, tools=(), cr=1000, cw=10, inp=2, think=5, ts="10:00:00", extra=None):
    o = {"type": "assistant", "timestamp": f"{day}T{ts}Z", "sessionId": "SECRET-SESSION", "cwd": "/secret/path",
         "message": {"id": mid, "model": "claude-x", "content": [{"type": "tool_use", "id": t, "name": n, "input": i}
                                                                  for t, n, i in tools],
                     "usage": {"input_tokens": inp, "output_tokens": out, "cache_read_input_tokens": cr,
                               "cache_creation_input_tokens": cw, "output_tokens_details": {"thinking_tokens": think}}}}
    o.update(extra or {})
    return o


def limit(day, ts, text="You've hit your 5-hour limit · resets 4:30am (UTC)"):
    return {"type": "assistant", "timestamp": f"{day}T{ts}Z", "isApiErrorMessage": True, "error": "rate_limit",
            "message": {"id": "lim-" + ts, "model": "<synthetic>", "content": [{"type": "text", "text": text}]}}


def user(day, text, ts="09:00:00", meta=False):
    o = {"type": "user", "timestamp": f"{day}T{ts}Z", "message": {"content": text}}
    if meta:
        o["isMeta"] = True
    return o


def result(day, n):
    return {"type": "user", "timestamp": f"{day}T10:00:01Z",
            "message": {"content": [{"type": "tool_result", "tool_use_id": "x", "content": "y" * n}]}}


class UsageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def write(self, name, recs):
        with open(os.path.join(self.tmp.name, name), "w") as f:
            for r in recs:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
            f.write("not json\n")                                   # 読めない行は飛ばす

    def test_counts_dedupe_and_roles(self):
        d1, d2 = "2026-11-28", "2026-11-29"
        self.write("s1.jsonl", [
            {"type": "agent-name", "agentName": "[A推進]"},
            user(d1, "仕事"),
            asst("m1", d1, 10, tools=[("t1", "Bash", {"command": "gh issue view 23 -R o/r"})]),
            asst("m1", d1, 30, tools=[("t1", "Bash", {"command": "gh issue view 23 -R o/r"})]),   # 同じ応答の別の行
            asst("m2", d1, 7, tools=[("t2", "Bash", {"command": "gh issue view 23 -R o/r"}),
                                     ("t3", "Read", {"file_path": "/x/a.py"}), ("t4", "Read", {"file_path": "/x/a.py"})]),
            result(d1, us.BIG_RESULT + 1),
            {"type": "system", "subtype": "compact_boundary", "timestamp": f"{d1}T11:00:00Z"},
            limit(d1, "12:00:00"), limit(d1, "12:01:00"),             # 同じ解除の時刻：1 回
            user(d2, "<cross-session-message from-session=\"x\">…"),
            asst("m3", d2, 5, ts="13:00:00", cw=us.CACHE_WRITE_BIG + 1),
            asst("m4", "2026-11-30", 99),                              # 範囲の外
        ])
        self.write("s2.jsonl", [{"type": "agent-name", "agentName": "[G専任]"}, asst("g1", d2, 1)])
        self.write("s3.jsonl", [{"type": "agent-name", "agentName": "名前の無い古い会話"}, asst("o1", d2, 1)])
        out = us.summarize(self.tmp.name, MAP, d1, d2)
        a1 = out["roles"]["a"][d1]
        self.assertEqual((a1["responses"], a1["output_tokens"], a1["tool_calls"]), (2, 37, 4))
        self.assertEqual((a1["cache_read_tokens"], a1["cache_write_tokens"], a1["input_tokens"], a1["thinking_tokens"]),
                         (2000, 20, 4, 10))
        self.assertEqual(a1["limit_stops"], 1)
        self.assertEqual(a1["limit_stops_5_hour"], 1)
        self.assertEqual(a1["est_repeated_issue_reads"], 1)
        self.assertEqual(a1["est_repeated_reads"], 1)
        self.assertEqual(a1["est_big_tool_results"], 1)
        self.assertEqual(a1["est_compactions"], 1)
        self.assertEqual(a1["tools_by_name"], {"Bash": 2, "Read": 2})
        self.assertEqual(a1["context_tokens_per_response"], (2000 + 20 + 4) // 2)
        self.assertEqual(a1["models"], {"claude-x": 2})            # 同じ条件の確かめ（応答ごとのモデル・版。E の判定 PR #72）
        self.assertEqual(a1["cc_versions"], {"other": 2})
        a2 = out["roles"]["a"][d2]
        self.assertEqual(a2["est_turns_cross_session"], 1)
        self.assertEqual(a2["est_big_cache_writes"], 1)
        self.assertEqual(a2["est_limit_wait_min"], round((13 * 60) - (12 * 60)) + 24 * 60)   # 停止から次の応答まで
        self.assertNotIn("2026-11-30", out["roles"]["a"])
        self.assertEqual(out["sessions_per_role"], {"a": 1, "g": 1, "other": 1})
        self.assertEqual(out["unreadable_lines"], 3)                   # 読めない行の数を出す（E の Minor 3）
        text = json.dumps(out, ensure_ascii=False)
        for secret in ("SECRET-SESSION", "/secret/path", "/x/a.py", "s1.jsonl", "仕事", "gh issue view"):
            self.assertNotIn(secret, text)                           # 識別の値・本文・パスを出さない

    def test_limit_kinds_and_synthetic_not_counted_as_responses(self):
        d = "2026-11-29"
        self.write("s.jsonl", [{"type": "agent-name", "agentName": "[G"}, limit(d, "01:00:00", "You've hit your weekly limit · resets Nov 29"),
                                limit(d, "02:00:00", "You've hit your Fable limit · resets 1am (UTC). Switch"),
                                asst("m", d, 1, ts="03:00:00")])
        g = us.summarize(self.tmp.name, MAP)["roles"]["g"][d]
        self.assertEqual((g["limit_stops"], g["limit_stops_weekly"], g["limit_stops_model"], g["responses"]), (2, 1, 1, 1))

    def test_subagents_are_added_to_the_parent_role_and_separately(self):
        # サブエージェントの記録（<セッション>/subagents/）も数え、親の役割に足し、sub_ の欄にも（C・E の判定 PR #71）
        d = "2026-11-29"
        self.write("p.jsonl", [{"type": "agent-name", "agentName": "[A推進]"}, asst("m1", d, 10)])
        os.makedirs(os.path.join(self.tmp.name, "p", "subagents"))
        self.write(os.path.join("p", "subagents", "agent-x.jsonl"),
                   [asst("s1", d, 7, tools=[("st1", "Read", {"file_path": "/x"})], cw=100), asst("m1", d, 10)])  # m1 は重複
        a = us.summarize(self.tmp.name, MAP)["roles"]["a"][d]
        self.assertEqual((a["responses"], a["output_tokens"], a["tool_calls"]), (2, 17, 1))
        self.assertEqual((a["sub_responses"], a["sub_output_tokens"], a["sub_tool_calls"], a["sub_cache_write_tokens"]),
                         (1, 7, 1, 100))

    def test_turn_origins_include_meta_inputs(self):
        # 定期の起動・自動の挿入（isMeta）・圧縮の続き・人を分ける（E の判定 PR #71 の Major 2）
        d = "2026-11-29"
        self.write("s.jsonl", [{"type": "agent-name", "agentName": "[G"},
                               user(d, "C 監修の次のサイクル（規約を読む）", meta=True),
                               user(d, "F 研究執行の定期確認", meta=True),
                               user(d, "<cross-session-message from-session=\"x\">…", meta=True),
                               user(d, "Base directory for this skill", meta=True),
                               user(d, "なにかの自動の挿入", meta=True),
                               user(d, "This session is being continued from a previous conversation"),
                               {"type": "user", "timestamp": f"{d}T09:00:00Z",
                                "message": {"content": [{"type": "text", "text": "人の指示 1"}, {"type": "text", "text": "続き"}]}},
                               asst("m", d, 1)])
        g = us.summarize(self.tmp.name, MAP)["roles"]["g"][d]
        got = {k: v for k, v in g.items() if k.startswith("est_turns_")}
        self.assertEqual(got, {"est_turns_scheduled": 2, "est_turns_cross_session": 1, "est_turns_auto_other": 1,
                               "est_turns_auto_unknown": 1, "est_turns_compaction_continue": 1, "est_turns_human": 1})

    def test_issue_reads_exclude_writes_and_keep_repos_apart(self):
        cmds = ["gh issue view 5 -R o/a", "gh issue view 5 -R o/b", "gh api repos/o/a/issues/5/comments",
                "gh api -X POST repos/o/a/issues/5/labels -f 'labels[]=x'", "gh api repos/o/a/issues/5/labels",
                "gh api -X PATCH repos/o/a/pulls/5 -F body=@x", "gh pr view 7"]
        got = [k for c in cmds for k in us._issue_reads(c)]
        self.assertEqual(got, ["o/a#5", "o/b#5", "o/a#5", "?#7"])

    def test_mcp_server_names_are_masked_unless_allowed(self):
        d = "2026-11-29"
        self.write("s.jsonl", [{"type": "agent-name", "agentName": "[G"},
                               asst("m", d, 1, tools=[("t1", "mcp__claude-code-remote__get_session", {}),
                                                     ("t2", "mcp__private-service__do", {})])])
        g = us.summarize(self.tmp.name, MAP)["roles"]["g"][d]
        self.assertEqual(g["tools_by_name"], {"mcp:claude-code-remote": 1, "mcp:other": 1})
        self.assertNotIn("private-service", json.dumps(g))

    def test_role_map_validation(self):
        p = os.path.join(self.tmp.name, "m.json")
        with open(p, "w") as f:
            json.dump(MAP, f)
        self.assertEqual(us.load_role_map(p), [tuple(x) for x in MAP])
        with open(p, "w") as f:
            json.dump({"a": "b"}, f)
        with self.assertRaises(ValueError):
            us.load_role_map(p)


if __name__ == "__main__":
    unittest.main()
