"""tools/ops/meter.py（v0.4 Meter：役割が読む計測）の試験。会話の記録の偽物は、Claude Code 2.1.332 の実物の記録の鍵の形
（type・timestamp・isSidechain・message.id・message.usage の 4 つの数・message.content の tool_use の name・input.command・
isCompactSummary）から作った。1 つの応答が複数の行に分かれる形も実物のとおり。"""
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
spec = importlib.util.spec_from_file_location("meter", os.path.join(HERE, "..", "tools", "ops", "meter.py"))
MT = importlib.util.module_from_spec(spec)
spec.loader.exec_module(MT)
T0 = dt.datetime(2026, 12, 7, 10, 0, 0, tzinfo=dt.timezone.utc)
SID = "fake-session-for-tests"                 # 識別の形（UUID）にしない：公開のリポジトリの漏えいの検査


def at(m):
    return (T0 + dt.timedelta(minutes=m)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def asst(mid, m, usage, content, side=False):
    return {"type": "assistant", "timestamp": at(m), "isSidechain": side,
            "message": {"id": mid, "role": "assistant", "usage": usage, "content": content}}


def u(i, o, cr, cc):
    return {"input_tokens": i, "output_tokens": o, "cache_read_input_tokens": cr, "cache_creation_input_tokens": cc,
            "service_tier": "standard"}


def bash(cmd):
    return {"type": "tool_use", "id": "t", "name": "Bash", "input": {"command": cmd}}


class MeterTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="arh-meter-test-")
        self.addCleanup(shutil.rmtree, self.home, True)
        self.work = os.path.join(self.home, "work")
        os.makedirs(self.work)
        self.proj = os.path.join(self.home, ".claude", "projects", "-x-work")
        os.makedirs(self.proj)
        lines = [
            {"type": "user", "timestamp": at(0), "message": {"role": "user", "content": "始め"}},
            asst("m1", 1, u(10, 100, 1000, 50), [bash("ls")]),
            asst("m1", 1, u(10, 100, 1000, 50), [bash("ls")]),                     # 同じ応答の 2 行め：1 回だけ数える
            asst("m2", 2, u(5, 200, 2000, 0), [bash("ls"), {"type": "tool_use", "name": "Read", "input": {}}]),
            asst("s1", 3, u(999, 999, 999, 999), [bash("x")], side=True),          # 枝の会話（sidechain）は数えない
            {"type": "user", "timestamp": at(20), "isCompactSummary": True, "message": {"role": "user", "content": "要約"}},
            asst("m3", 21, u(7, 300, 3000, 10), [bash("ls"), bash("pwd")]),         # 20 分の間は動いていない。pwd は 1 回
            "{壊れた行",
        ]
        with open(os.path.join(self.proj, SID + ".jsonl"), "w") as f:
            for x in lines:
                f.write((x if isinstance(x, str) else json.dumps(x)) + "\n")

    def main(self, *args, env=None):
        out = io.StringIO()
        code = MT.main(["--work", self.work, *args], out=out, env={"CLAUDE_CODE_SESSION_ID": SID} if env is None else env,
                       home=self.home, now=lambda: T0 + dt.timedelta(hours=2))
        return code, {x.split(" | ")[0][2:]: x.split(" | ")[1] for x in out.getvalue().splitlines()
                      if x.startswith("| ") and not x.startswith(("| 量", "| ---"))}, out.getvalue()

    def test_numbers_from_the_transcript(self):
        code, r, out = self.main()
        self.assertEqual(code, 0)
        self.assertEqual(r["最後の応答の入力の量（入力＋キャッシュの読み＋キャッシュの書き、トークン）"], "3,017")
        self.assertEqual(r["応答の数（モデルを起こした回数）"], "3")
        self.assertEqual(r["入力・出力・キャッシュの読み・キャッシュの書きの累積（トークン）"], "22・600・6,000・60")
        self.assertEqual(r["経過（時間）"], "0.3")                                 # 0 分から 21 分
        self.assertEqual(r["動いていた時間（時間）"], "0.1")                       # 0→1→1→2→3（3 分）＋20→21（1 分）＝ 4 分
        self.assertEqual(r["道具の呼びの回数"], "6（Bash 5・Read 1）")
        self.assertEqual(r["見張り（同じ Bash の命令を 3 回以上）"], "1 種・4 回")
        self.assertEqual(r["要約（圧縮）の回数"], "1")
        for k in ("利用枠の残り・回復の時刻", "成果（マージ・判定）当たりの消費", "API の定価での費用（利用枠の消費とは別の量）"):
            self.assertEqual(r[k], "未計測")
        self.assertNotIn(SID, out)                                                 # 識別・場所を出さない
        self.assertNotIn(self.home, out)

    def test_no_or_ambiguous_session_is_unmeasured(self):
        with open(os.path.join(self.home, ".claude", "projects", "x.jsonl"), "w") as f:   # ../x で届く場所に記録を置く
            f.write("{}\n")
        for env in ({}, {"CLAUDE_CODE_SESSION_ID": "../x"}, {"CLAUDE_CODE_SESSION_ID": "nope"}):
            code, r, _ = self.main(env=env)
            self.assertEqual((code, r["この会話の記録"]), (0, "未計測"), env)
            self.assertNotIn("応答の数", r)
        other = os.path.join(self.home, ".claude", "projects", "-y")
        os.makedirs(other)
        shutil.copy(os.path.join(self.proj, SID + ".jsonl"), os.path.join(other, SID + ".jsonl"))   # 2 つに決まらない
        self.assertEqual(self.main()[1]["この会話の記録"], "未計測")
        os.remove(os.path.join(other, SID + ".jsonl"))
        p = os.path.join(self.proj, SID + ".jsonl")
        os.rename(p, p + ".real")
        os.symlink(p + ".real", p)                                                 # リンクはたどらない
        self.assertEqual(self.main()[1]["この会話の記録"], "未計測")

    def test_gap_boundary_order_and_glob_chars(self):
        """#202 の C・E の軽微：ちょうど 5 分の間は動いていないと数える／時刻の順が乱れた記録／識別の glob の記号。"""
        p = os.path.join(self.proj, SID + ".jsonl")
        with open(p, "w") as f:
            for x in (asst("a", 10, u(1, 1, 1, 1), []), asst("b", 0, u(1, 1, 1, 1), []),      # 順が乱れている
                      asst("c", 5, u(1, 1, 1, 1), []), asst("d", 6, u(1, 1, 1, 1), [])):
                f.write(json.dumps(x) + "\n")
        code, r, _ = self.main()
        self.assertEqual(r["経過（時間）"], "0.2")                                  # 0 分から 10 分
        self.assertEqual(r["動いていた時間（時間）"], "0.1")                       # 0→5 はちょうど 5 分で数えない、5→6・6→10 で 5 分
        for sid in ("*", "fake-*", "fake-session-for-test?"):                     # glob の記号は、そのままの名として読む
            code, r, _ = self.main(env={"CLAUDE_CODE_SESSION_ID": sid})
            self.assertEqual(r["この会話の記録"], "未計測", sid)

    def test_role_waits(self):
        code, r, _ = self.main("--role", "g")
        self.assertEqual(r["待ちの時間（時間）"], "未計測")                          # 履歴が無い
        d = os.path.join(self.work, ".arh-waits")
        os.makedirs(d, mode=0o700)
        with open(os.path.join(d, "g.log"), "w") as f:
            for x in ({"role": "g", "kind": "user", "on": [], "since": "2026-12-07T10:00:00Z"},
                      {"role": "g", "clear": "2026-12-07T10:30:00Z"},
                      {"role": "g", "kind": "user", "on": [], "since": "2026-12-07T11:00:00Z"}):
                f.write(json.dumps(x) + "\n")
        code, r, out = self.main("--role", "g")
        self.assertEqual(r["待ちの時間（時間）"], "0.5、今も開いている待ち 1.0 時間")
        self.assertIn("clear の前に次の set で上書きされた待ちは入らない", out)                 # #1 E 7524568879 の Minor 2
        self.assertIn("の 1 文字", self.main("--role", "x")[2])

    def test_role_of_another_conversation_is_unmeasured(self):
        """#65 F 7504600566：--role c・e が、呼んだ会話（F）の記録を出した。--self が無ければ、会話の記録の行は未計測。"""
        for role in ("c", "e"):
            code, r, out = self.main("--role", role)
            self.assertEqual(code, 0, out)
            self.assertEqual(r["この会話の記録"], "未計測")
            self.assertIn(f"役割 {role} の会話と見分けられない", out)
            self.assertNotIn("応答の数（モデルを起こした回数）", r)
            self.assertNotIn("道具の呼びの回数", r)
            self.assertIn("待ちの時間（時間）", r)                                  # 待ちの記録は役割ごとに読める
        code, r, out = self.main("--role", "g", "--self")
        self.assertEqual(code, 0, out)
        self.assertNotIn("この会話の記録", r)
        self.assertIn("応答の数（モデルを起こした回数）", r)
        self.assertIn("== 会話の記録の行は、この命令を呼んだ会話の物", out)
        code, r, out = self.main()
        self.assertIn("応答の数（モデルを起こした回数）", r)                          # --role なしは、この会話の記録
        code, r, out = self.main("--self")
        self.assertEqual(code, 1)
        self.assertIn("--self は --role と一緒に", out)

    def test_window_counts_only_the_task(self):
        """B 7492107839 の 4：課題の始めと終わりの差（窓の中の物だけ。会話の全体の累積ではない）。"""
        code, r, out = self.main("--since", "2026-12-07T10:02:00Z", "--until", "2026-12-07T10:20:30Z")
        self.assertEqual(code, 0, out)
        self.assertIn("== 窓：2026-12-07T10:02:00Z → 2026-12-07T10:20:30Z（課題の始めと終わりの差", out)
        self.assertEqual(r["応答の数（モデルを起こした回数）"], "1")                          # m2 だけ
        self.assertEqual(r["入力・出力・キャッシュの読み・キャッシュの書きの累積（トークン）"], "5・200・2,000・0")
        self.assertEqual(r["最後の応答の入力の量（入力＋キャッシュの読み＋キャッシュの書き、トークン）"], "2,005")
        self.assertEqual(r["要約（圧縮）の回数"], "1")
        self.assertEqual(r["経過（時間）"], "0.3")                                          # 10:02 → 10:20
        code, r, _ = self.main("--since", "2026-12-07T10:21:00Z")                      # 終わりの既定は今
        self.assertEqual(r["応答の数（モデルを起こした回数）"], "1")                          # m3 だけ
        self.assertEqual(r["要約（圧縮）の回数"], "0")

    def test_window_clips_waits_and_lists_refs(self):
        d = os.path.join(self.work, ".arh-waits")
        os.makedirs(d, mode=0o700)
        with open(os.path.join(d, "g.log"), "w") as f:
            for x in ({"role": "g", "kind": "user", "on": [], "since": "2026-12-07T10:00:00Z"},
                      {"role": "g", "clear": "2026-12-07T10:30:00Z"},
                      {"role": "g", "kind": "user", "on": [], "since": "2026-12-07T11:00:00Z"}):
                f.write(json.dumps(x) + "\n")
        code, r, out = self.main("--role", "g", "--since", "2026-12-07T10:15:00Z", "--until", "2026-12-07T11:30:00Z",
                                 "--refs", "t0m0h1r0/ai-research-harness#200", "t0m0h1r0/ai-research-harness#211")
        self.assertEqual(code, 0, out)
        self.assertEqual(r["待ちの時間（時間）"], "0.2、今も開いている待ち 0.5 時間")          # 0.25 → 0.2（丸め）・11:00〜11:30
        self.assertEqual(r["この窓で進んだ仕事（GitHub の番号）"], "t0m0h1r0/ai-research-harness#200・t0m0h1r0/ai-research-harness#211")
        self.assertIn("読みの限り：副の会話（sidechain）は数えていない", out)
        self.assertIn("週の利用枠そのものではない", out)                          # B 7499590483 の 7
        self.assertIn("1 つの仕事だけの消費と読まない", out)

    def test_window_refusals(self):
        for args, word in ((["--since", "昨日"], "ISO の時刻"), (["--since", "2026-12-07T11:00:00Z", "--until", "2026-12-07T10:00:00Z"], "始め ≦ 終わり"),
                           (["--until", "x"], "ISO の時刻"), (["--refs", "200"], "<owner/repo#番号>")):
            code, _, out = self.main(*args)
            self.assertEqual(code, 1, args)
            self.assertIn(word, out, args)
        code, r, out = self.main()
        self.assertNotIn("== 窓", out)
        self.assertEqual(r["応答の数（モデルを起こした回数）"], "3")                          # 窓なし：全体（今まで通り）
        self.assertEqual(r["この窓で進んだ仕事（GitHub の番号）"], "未（--refs で並べる）")


if __name__ == "__main__":
    unittest.main()
