"""#201 第 3 段：採点に渡す物の伏せ（tools/exp201/blind.py）の試験。

流れの形は、Claude Code 2.1.337 の `-p --output-format stream-json` と、続けた `--continue` の実物（2026-12-22）の鍵と並び：
2 段目の始めにも system・init が出て、段ごとに result が 1 つ出る。
"""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools", "exp201"))
import blind as BL  # noqa: E402

GOOD = "## 判定\n差し戻し\n\n## 指摘\n- 階数の数え方が違う\n\n## 根拠\n原文の 2 節\n"


def init():
    return {"type": "system", "subtype": "init", "tools": ["Bash", "Read"], "mcp_servers": []}


def say(mid, *blocks):
    return {"type": "assistant", "message": {"id": mid, "role": "assistant", "content": list(blocks),
                                             "usage": {"input_tokens": 2, "output_tokens": 2}}}


def text(t):
    return {"type": "text", "text": t}


def tool(i):
    return {"type": "tool_use", "id": i, "name": "Read", "input": {}}


def result(t, **k):
    return {"type": "result", "subtype": "success", "is_error": False, "result": t, "usage": {}, **k}


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="arh-blind-")
        self.addCleanup(shutil.rmtree, self.d)
        self.place = os.path.join(self.d, "run")
        os.makedirs(os.path.join(self.place, "out"))
        self.into, self.met = os.path.join(self.d, "score"), os.path.join(self.d, "metrics")

    def put(self, events, **res):
        with open(os.path.join(self.place, "out", "stream.jsonl"), "w", encoding="utf-8") as f:
            for e in events:
                f.write(e if isinstance(e, str) else json.dumps(e, ensure_ascii=False) + "\n")
        r = {"name": "r00000001", "exit": 0, "capped": None, "weighted": 10.0, "usage": None, "responses": 1, "seconds": 1.0,
             "tools_outside": [], "kind": "S", "model": "m", "settings_sha256": "x", "claude": "2.1.337", **res}
        with open(os.path.join(self.place, "out", "result.json"), "w", encoding="utf-8") as f:
            json.dump(r, f)

    def run_it(self, name="r00000001", into=None, metrics=None):
        o = io.StringIO()
        with redirect_stdout(o):
            rc = BL.main([self.place, "--name", name, "--into", into or self.into, "--metrics", metrics or self.met])
        self.out = o.getvalue()
        return rc

    def scored(self, name="r00000001"):
        with open(os.path.join(self.into, name + ".md"), encoding="utf-8") as f:
            return f.read()


class BlindTests(Base):
    def test_one_and_two_phase_runs_with_the_same_answer_are_identical(self):
        self.put([init(), say("a", tool("t1")), say("b", text(GOOD)), result(GOOD)])
        self.assertEqual(self.run_it(), 0)
        one = self.scored()
        self.put([init(), say("a", text("先に置く答え：answer1.md に書いた")), result("answer1.md に書いた"),
                  init(), say("b", text(GOOD)), result("照合した。\n\n" + GOOD + "\n## 手順\nclaim/ と照合した\n")],
                 weighted=99.0, responses=2)
        self.assertEqual(self.run_it("r00000002"), 0)
        self.assertEqual(self.scored("r00000002"), one)
        self.assertEqual(one, "形：完結\n\n" + GOOD)
        self.assertIn("節の外を省いた", self.out)                     # 省いた事は G に見せる
        self.assertEqual(sorted(os.listdir(self.into)), ["r00000001.md", "r00000002.md"])

    def test_metrics_are_kept_apart(self):
        self.put([init(), say("a", tool("t1"), tool("t2")), say("a", tool("t2")), result(GOOD)], weighted=123.5, seconds=7.0)
        self.run_it()
        self.assertNotIn("123", self.scored())
        with open(os.path.join(self.met, "r00000001.json")) as f:
            m = json.load(f)
        self.assertEqual((m["weighted"], m["seconds"], m["tool_calls"], m["broken_lines"]), (123.5, 7.0, 2, 0))
        self.assertEqual(os.stat(os.path.join(self.met, "r00000001.json")).st_mode & 0o777, 0o600)

    def test_malformed_answers_are_passed_whole(self):
        for i, t in enumerate(("判定は OK", GOOD.replace("## 根拠\n原文の 2 節\n", ""), GOOD + "## 判定\nOK\n",
                               "## 判定\n\n## 指摘\nx\n## 根拠\ny\n")):
            with self.subTest(i=i):
                self.put([init(), result(t)])
                n = f"r0000001{i}"
                self.assertEqual(self.run_it(n), 0)
                self.assertEqual(self.scored(n), f"形：形が違う\n\n{t.strip()}\n")

    def test_long_text_outside_the_sections_is_not_dropped(self):
        """E 7942442103 の 1：節の外が 200 字までは省き、201 字からは全文を渡す（外の指摘を隠さない）。"""
        self.put([init(), result("あ" * 200 + "\n" + GOOD)])
        self.run_it("r00000041")
        self.assertEqual(self.scored("r00000041"), "形：完結\n\n" + GOOD)
        t = "あ" * 201 + "\n" + GOOD
        self.put([init(), result(t)])
        self.run_it("r00000042")
        self.assertEqual(self.scored("r00000042"), "形：形が違う\n\n" + t)

    def test_cost_usable_only_with_the_final_usage(self):
        for n, u in (("r00000051", None), ("r00000052", {"input_tokens": 1})):
            self.put([init(), result(GOOD)], usage=u)
            self.run_it(n)
            with open(os.path.join(self.met, n + ".json")) as f:
                self.assertIs(json.load(f)["cost_usable"], u is not None)

    def test_capped_and_failed_shapes(self):
        self.put([init(), say("a", text("途中まで書いた"))], capped="tokens", exit=-15)
        self.run_it("r00000021")
        self.assertEqual(self.scored("r00000021"), "形：打ち切り\n\n途中まで書いた\n")
        self.put([init(), say("a", text("1 段の答え")), result("1 段の答え"), init(), say("b", text("2 回目の途中"))], capped="time", exit=-15)
        self.run_it("r00000022")
        self.assertEqual(self.scored("r00000022"), "形：打ち切り\n\n2 回目の途中\n")
        self.put([init(), result(GOOD, is_error=True)])
        self.run_it("r00000023")
        self.assertTrue(self.scored("r00000023").startswith("形：失敗"))
        self.put([init(), result(GOOD)], exit=1)
        self.run_it("r00000024")
        self.assertTrue(self.scored("r00000024").startswith("形：失敗"))
        self.put([init(), say("a", text("書きかけ"))])
        self.run_it("r00000025")
        self.assertEqual(self.scored("r00000025"), "形：失敗\n\n書きかけ\n")

    def test_order_heading_style_and_code_fences(self):
        t = ("## 根拠\n```\n## 判定\nコードの中\n```\n~~~~\n~~~\n# x\n~~~~\n後\n## 指摘 ##\ny\n### 小見出し\nz\n## **判定**：\nOK\n")
        got, dropped = BL.sections(t)
        self.assertEqual(got, "## 判定\nOK\n\n## 指摘\ny\n### 小見出し\nz\n\n## 根拠\n```\n## 判定\nコードの中\n```\n~~~~\n~~~\n# x\n~~~~\n後\n")
        self.assertEqual(dropped, 0)
        t = "# 判定\n" + GOOD.replace("原文の 2 節", "~~~~\n````\n## 指摘\n中\n~~~~")      # 1 段の見出しは節でない・別の記号では閉じない
        got, _ = BL.sections(t)
        self.assertEqual(got, t.split("\n", 1)[1])

    def test_arm_words_and_broken_lines_are_shown_to_g_only(self):
        t = GOOD.replace("原文の 2 節", "登録簿の値と照合した")
        self.put([init(), "壊れた行\n", "[1]\n", result(t)])
        self.run_it()
        self.assertIn("登録簿 1", self.out)
        self.assertIn("照合 1", self.out)
        self.assertIn("読めない行：2", self.out)
        self.assertIn("登録簿の値と照合した", self.scored())               # 文は変えない
        self.assertNotIn("G だけ", self.scored())

    def test_stops(self):
        self.put([init(), result(GOOD)])
        self.assertEqual(self.run_it("armA"), 1)
        os.symlink(self.d, os.path.join(self.d, "link"))
        for into, met in ((self.met, self.met), (self.into, os.path.join(self.into, "m")), (os.path.join(self.met, "s"), self.met),
                          (self.into, os.path.join(self.d, "link", "score", "m"))):
            self.assertEqual(self.run_it(into=into, metrics=met), 1)
            self.assertIn("一方をもう一方の下に置かない", self.out)
        self.assertFalse(os.path.exists(self.met) or os.path.exists(self.into))
        self.assertEqual(self.run_it("r0000003a", into=self.into + "2"), 0)      # 名の頭が同じだけの場所は別
        self.assertEqual(self.run_it("r0000003b", metrics=self.into + "3"), 0)
        self.assertEqual(self.run_it(), 0)
        self.assertEqual(self.run_it(), 1)
        self.assertIn("上書きしない", self.out)
        os.remove(os.path.join(self.into, "r00000001.md"))
        self.assertEqual(self.run_it(), 1)                                # 数の側だけが在っても
        self.assertFalse(os.path.exists(os.path.join(self.into, "r00000001.md")))
        rp = os.path.join(self.place, "out", "result.json")
        with open(rp) as f:
            r = json.load(f)
        del r["usage"]
        with open(rp, "w") as f:
            json.dump(r, f)
        self.assertEqual(self.run_it("r00000031"), 1)
        self.assertIn("前の版の本", self.out)
        r["usage"] = None
        with open(rp + ".x", "w") as f:
            json.dump(r, f)
        os.remove(rp)
        os.symlink(rp + ".x", rp)
        self.assertEqual(self.run_it("r00000031"), 1)
        sp = os.path.join(self.place, "out", "stream.jsonl")
        os.rename(sp, sp + ".x")
        os.symlink(sp + ".x", sp)
        self.assertEqual(self.run_it("r00000031"), 1)
        self.assertIn("stream.jsonl", self.out)


if __name__ == "__main__":
    unittest.main()
