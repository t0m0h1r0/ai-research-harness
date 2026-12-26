"""tools/ops/hooks/stop_check.py（回の終わりの前の確かめ・#272 の順 3）の試験。

入力の形は、研究のホストの Claude Code 2.1.337 の Stop の hook が実際に受けた物（#272 7881423538 の 1 節）の鍵：
session_id・transcript_path・cwd・prompt_id・permission_mode・effort・hook_event_name・stop_hook_active・last_assistant_message・
background_tasks（実行中：{"id","type":"shell","status":"running","description","command"}）・session_crons。
受け入れの組（B 7881428376 の条件 4）：12-20 05:07〜05:45 の D・C（READY が在るのに終えた回を止める）と、全てが WAITING・FROZEN の対照（通す）。
起動の形の行：本物の hook の台本を、本物の waits.py と偽の gh（PATH の先頭・絶対の場所。本物の gh は認証の無い設定で失敗する）で流す。
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import old_team  # noqa: E402,F401  前の役の文字の試験
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
HOOK = os.path.join(ROOT, "tools", "ops", "hooks", "stop_check.py")
sys.path.insert(0, os.path.join(ROOT, "tools", "ops", "hooks"))
import stop_check as SC  # noqa: E402

R = "ccd-two-phase"


def inp(cwd, active=False, bg=()):
    return {"session_id": "00000000-0000-0000-0000-000000000000", "transcript_path": "/x/t.jsonl", "cwd": cwd,
            "prompt_id": "p", "permission_mode": "default", "effort": {"level": "medium"}, "hook_event_name": "Stop",
            "stop_hook_active": active, "last_assistant_message": "終える", "background_tasks": list(bg), "session_crons": []}


def plan(*ready):
    return {"role": "d", "places": [f"{R}#482"], "bad": [], "counts": {},
            "ready": [{"id": i, "priority": "主", "goal": "G4", "done_when": "表"} for i in ready]}


class Unit(unittest.TestCase):
    def fake(self, code=0, out=None, exc=None):
        calls = []

        def run(argv, **kw):
            calls.append(argv)
            if exc:
                raise exc
            return subprocess.CompletedProcess(argv, code, json.dumps(out) if isinstance(out, dict) else (out or ""), "")
        return run, calls

    def test_blocks_only_when_ready_and_names_the_top_item(self):
        run, calls = self.fake(out=plan(f"{R}#482/1.1", f"{R}#482/1.2"))
        r = SC.decide(inp("/w/session-d/basilisk-cupy"), run)
        self.assertEqual(r["decision"], "block")
        self.assertIn(f"READY の作業が 2 つ在る。先頭：{R}#482/1.1（主・G4・完了＝表）", r["reason"])
        self.assertIn("利用枠で続けられない時は、待ちを記録して（waits.py set）終えてよい。", r["reason"])                                          # 条件 3
        self.assertEqual(calls[0][-5:], ["--work", "/w", "next", "d", "--json"])
        run, _ = self.fake(out=plan())
        self.assertIsNone(SC.decide(inp("/w/session-d"), run))                       # READY 0：通す

    def test_reason_fields_are_capped(self):
        """E 7881689667 の所見 1：完了の条件が 5 万字でも、理由は短い（各欄 120 字で切る）。"""
        p = plan(f"{R}#482/1.1")
        p["ready"][0]["done_when"] = "あ" * 50000
        p["ready"][0]["goal"] = "G" * 121
        run, _ = self.fake(out=p)
        r = SC.decide(inp("/w/session-d"), run)["reason"]
        self.assertIn("完了＝" + "あ" * 120 + "…（切った））", r)
        self.assertIn("G" * 120 + "…（切った）・", r)
        self.assertLess(len(r), 700)
        p["ready"][0]["goal"] = "G" * 120
        run, _ = self.fake(out=p)
        self.assertIn("・" + "G" * 120 + "・完了", SC.decide(inp("/w/session-d"), run)["reason"])

    def test_passes_without_reading_when_active_running_or_no_role(self):
        run, calls = self.fake(out=plan("x"))
        self.assertIsNone(SC.decide(inp("/w/session-d", active=True), run))
        self.assertIsNone(SC.decide(inp("/w/session-d", bg=[{"id": "b1", "type": "shell", "status": "running",
                                                              "description": "d", "command": "python3 run.py"}]), run))
        self.assertIsNone(SC.decide(inp("/var/tmp/elsewhere"), run))
        self.assertIsNone(SC.decide("not a dict", run))
        self.assertEqual(calls, [])
        run, calls = self.fake(out=plan("x"))                                         # 終わった後の計算は数えない
        self.assertEqual(SC.decide(inp("/w/session-d", bg=[{"id": "b1", "status": "completed"}]), run)["decision"], "block")

    def test_unreadable_blocks_once_and_never_says_no_work(self):
        for run, _ in (self.fake(code=1, out="=== 作業を読めない ==="), self.fake(out="壊れた"),
                       self.fake(exc=subprocess.TimeoutExpired("x", 50)), self.fake(exc=OSError("x")),
                       self.fake(out={"ready": "形が違う"}), self.fake(out={"ready": None}), self.fake(out={"plan": []})):
            r = SC.decide(inp("/w/session-c"), run)
            self.assertEqual(r["decision"], "block")
            self.assertIn("作業の確かめが読めない", r["reason"])
            self.assertIn("作業が無い、とは読まない", r["reason"])
            self.assertIn("利用枠で続けられない時は、待ちを記録して（waits.py set）終えてよい。", r["reason"])
        run, calls = self.fake(code=1)
        self.assertIsNone(SC.decide(inp("/w/session-c", active=True), run))         # 2 回目は通す（最多 1 回）


FAKE_GH = r'''#!/usr/bin/env python3
import json, os, sys
d = os.environ["FAKE_GH_DIR"]
open(os.path.join(d, "calls"), "a").write(" ".join(sys.argv[1:]) + "\n")
path = sys.argv[-1]
if "/issues?state=open" in path:
    repo = path.split("/")[2]
    print(json.dumps(json.load(open(os.path.join(d, "open.json"))).get(repo, [])))
else:
    parts = path.split("?")[0].split("/")
    print(json.dumps(json.load(open(os.path.join(d, "comments.json"))).get(f"{parts[2]}#{parts[4]}", [])))
'''


class LaunchForm(unittest.TestCase):
    """本物の hook の台本を、標準入力に実物の形の JSON を渡して流す（本物の waits.py・work.py と、偽の gh）。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="arh-stop-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.bin = os.path.join(self.tmp, "bin")
        self.data = os.path.join(self.tmp, "gh")
        os.makedirs(self.bin)
        os.makedirs(self.data)
        with open(os.path.join(self.bin, "gh"), "w") as f:
            f.write(FAKE_GH)
        os.chmod(os.path.join(self.bin, "gh"), 0o755)
        self.work = os.path.join(self.tmp, "work")
        for r in "cd":
            os.makedirs(os.path.join(self.work, f"session-{r}", "clone"))

    def world(self, comments):
        with open(os.path.join(self.data, "open.json"), "w") as f:
            json.dump({R: [{"number": 482, "title": "x", "labels": [{"name": "owner:d"}, {"name": "needs:c"}]}],
                       "ai-research-harness": []}, f)
        with open(os.path.join(self.data, "comments.json"), "w") as f:
            json.dump({f"{R}#482": comments}, f)

    def hook(self, role, **kw):
        env = {"PATH": self.bin + os.pathsep + "/usr/bin:/bin", "HOME": self.tmp, "ARH_TOOL": ROOT,
               "FAKE_GH_DIR": self.data, "GH_CONFIG_DIR": os.path.join(self.tmp, "no-gh-config")}   # 本物の gh は認証が無く失敗する
        p = subprocess.run([sys.executable, "-I", HOOK], input=json.dumps(inp(os.path.join(self.work, f"session-{role}", "clone"), **kw)),
                           capture_output=True, text=True, timeout=120, env=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout) if p.stdout.strip() else None

    def calls(self):
        p = os.path.join(self.data, "calls")
        return open(p).read().splitlines() if os.path.exists(p) else []

    def test_1220_d_and_c_are_stopped_and_all_waiting_passes(self):
        b = {"id": 7881377908, "created_at": "2026-12-20T05:07:00Z", "updated_at": "2026-12-20T05:07:00Z",
             "author_association": "OWNER",
             "body": "【B 総監督】\n[作業] d 主 READY G4 完了=理論の先行の表\n[作業] c 次 READY G4 完了=独立の反例の探し"}
        self.world([b])
        for role, n in (("d", 1), ("c", 2)):
            r = self.hook(role)
            self.assertEqual(r["decision"], "block", role)
            self.assertIn(f"先頭：{R}#482/7881377908.{n}", r["reason"])
            self.assertIn("利用枠で続けられない時は", r["reason"])
        self.assertTrue(self.calls())                                                  # 偽の gh が呼ばれた（本物でない）
        self.assertIsNone(self.hook("d", active=True))                                # 続けの 2 回目は通す
        b2 = dict(b, body="【B 総監督】\n[作業] d 主 WAITING G4\n[作業] c 次 FROZEN G4")       # 対照：全てが WAITING・FROZEN
        self.world([b2])
        self.assertIsNone(self.hook("d"))
        self.assertIsNone(self.hook("c"))

    def test_gh_failure_blocks_with_unreadable(self):
        self.world([])
        os.remove(os.path.join(self.bin, "gh"))
        with open(os.path.join(self.bin, "gh"), "w") as f:
            f.write("#!/bin/sh\necho 'HTTP 502' >&2\nexit 1\n")
        os.chmod(os.path.join(self.bin, "gh"), 0o755)
        r = self.hook("d")
        self.assertEqual(r["decision"], "block")
        self.assertIn("作業の確かめが読めない（終了の値 1）", r["reason"])

    def test_bad_stdin_passes(self):
        p = subprocess.run([sys.executable, "-I", HOOK], input="壊れた", capture_output=True, text=True, timeout=60)
        self.assertEqual((p.returncode, p.stdout), (0, ""))


if __name__ == "__main__":
    unittest.main()
