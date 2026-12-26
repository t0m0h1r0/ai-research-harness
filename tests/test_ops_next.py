"""#272 の作業の単位と `waits.py next`（tools/ops/work.py）の再生の試験。

偽の gh の形は gh api の実物の鍵：issues の number・labels[].name、comments の id・body・created_at・updated_at・author_association。
再生（B 7881428376 の条件 4 の組）：12-20 05:07〜05:45 の D・C（READY が在るのに作業が見えなかった）と、全てが WAITING・FROZEN の対照。
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import old_team  # noqa: E402,F401  前の役の文字の試験
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tools", "ops"))
sys.path.insert(0, ROOT)
import waits as WT  # noqa: E402
from arh import leakcheck as LK  # noqa: E402

R = "ccd-two-phase"


def cm(i, who, body, at="2026-12-20T05:00:00Z", assoc="OWNER"):
    return {"id": i, "body": f"【{who}】\n{body}", "created_at": at, "updated_at": at, "author_association": assoc}


class NextTests(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="arh-next-test-")
        self.addCleanup(shutil.rmtree, self.work, True)
        self.open = {R: [], "ai-research-harness": []}
        self.comments = {}
        self.single = {}                                                  # (リポジトリ, コメントの ID) → コメント（承認の読み）
        self.fail_on = None

    def run_(self, argv, **kw):
        self.assertEqual(argv[:2], ["gh", "api"])
        self.assertNotIn("-X", argv)                                          # 読むだけ
        path = argv[-1]
        if self.fail_on and self.fail_on in path:
            return subprocess.CompletedProcess(argv, 1, "", "HTTP 502")
        if "/issues/comments/" in path:                                   # 1 つのコメント：無ければ実の gh の 404 の形
            parts = path.split("/")
            c = self.single.get((parts[2], int(parts[5])))
            if c is None:
                return subprocess.CompletedProcess(argv, 1, '{"message":"Not Found","status":"404"}', "gh: Not Found (HTTP 404)\n")
            return subprocess.CompletedProcess(argv, 0, json.dumps(c), "")
        if "/issues?state=open" in path:
            repo = path.split("/")[2]
            return subprocess.CompletedProcess(argv, 0, json.dumps(self.open[repo]), "")
        parts = path.split("?")[0].split("/")
        return subprocess.CompletedProcess(argv, 0, json.dumps(self.comments.get(f"{parts[2]}#{parts[4]}", [])), "")

    def main(self, *args):
        out = io.StringIO()
        code = WT.main(["--work", self.work, *args], run=self.run_, out=out, env={}, home=self.work)
        return code, out.getvalue()

    def issue(self, n, *labels, repo=R):
        self.open[repo].append({"number": n, "title": "x", "labels": [{"name": x} for x in labels]})

    def count(self, role, *extra):
        code, out = self.main("next", role, "--count", *extra)
        return code, out.strip()

    # 受け入れの組（条件 4）
    def test_1220_d_and_c_had_ready_work(self):
        """12-20 05:07〜05:45 の再生：B が #482 に D の主・C の次を READY で置いていれば、next はそれを出す（止めの材料）。"""
        self.issue(482, "owner:d", "needs:c")
        self.comments[f"{R}#482"] = [cm(7881377908, "B 総監督", "保留の分け\n[作業] d 主 READY G4 完了=理論の先行の表\n"
                                                                 "[作業] c 次 READY G4 完了=独立の反例の探し 止め=D の表と同じ")]
        self.assertEqual(self.count("d"), (0, "1"))
        self.assertEqual(self.count("c"), (0, "1"))
        code, out = self.main("next", "c")
        self.assertIn(f"| 1 | {R}#482/7881377908.2 | 次 | G4 | 独立の反例の探し |", out)
        code, out = self.main("next", "d", "--json")
        it = json.loads(out)["ready"][0]
        self.assertEqual((it["id"], it["done_when"], it["stop_when"]), (f"{R}#482/7881377908.1", "理論の先行の表", ""))

    def test_all_waiting_or_frozen_counts_zero(self):
        """対照：全てが WAITING・COMPUTING・FROZEN の時は READY が 0（正しく終えてよい）。"""
        self.issue(482, "owner:d")
        self.comments[f"{R}#482"] = [cm(1, "B 総監督", "[作業] d 主 WAITING G4\n[作業] d 次 FROZEN G4\n[作業] d 予備 COMPUTING G4")]
        self.assertEqual(self.count("d"), (0, "0"))
        code, out = self.main("next", "d")
        self.assertIn("- READY の作業は無い", out)
        self.assertIn("READY 0・依存待ち 0・RUNNING 0・COMPUTING 1・WAITING 1・REVIEW 0・BLOCKED 0・FROZEN 1", out)

    # 条件 1：FROZEN・REJECTED は B・F だけ、凍結の解除は承認のコメントの ID
    def test_frozen_and_rejected_only_from_b_or_f(self):
        self.issue(482, "owner:d")
        self.comments[f"{R}#482"] = [
            cm(1, "D 設計", "[作業] d 主 FROZEN G4"),                                    # D の凍結の定め：無効
            cm(2, "B 総監督", "[作業] d 主 READY G4\n[作業] d 次 FROZEN G4"),
            cm(3, "D 設計", f"[作業] id={R}#482/2.1 REJECTED", at="2026-12-20T05:01:00Z"),      # D の却下：無効
            cm(4, "D 設計", f"[作業] id={R}#482/2.2 READY", at="2026-12-20T05:02:00Z"),         # D の凍結の解除：無効
            cm(5, "B 総監督", f"[作業] id={R}#482/2.2 READY", at="2026-12-20T05:03:00Z")]       # 承認の ID が無い：無効
        code, out = self.main("next", "d", "--json")
        p = json.loads(out)
        self.assertEqual([x["id"] for x in p["ready"]], [f"{R}#482/2.1"])
        self.assertEqual(p["counts"]["FROZEN"], 1)
        self.assertEqual(len(p["bad"]), 4)
        self.single[(R, 7881999999)] = {"id": 7881999999, "body": "凍結を解いてよい。", "created_at": "2026-12-20T04:00:00Z",
                                        "author_association": "OWNER"}
        self.comments[f"{R}#482"].append(cm(6, "B 総監督", f"[作業] id={R}#482/2.2 READY requires=7881999999",
                                            at="2026-12-20T05:04:00Z"))
        self.assertEqual(self.count("d"), (0, "2"))
        code, out = self.main("next", "d", "--json")
        self.assertEqual(json.loads(out)["ready"][1]["unfrozen_by"], "7881999999")

    def test_unfreeze_needs_an_earlier_human_comment(self):
        """E 7881540066 の所見 1：数字の形だけでは解けない。在る・前・書き手の限りの中・役割の頭が無い、の全て。"""
        self.issue(482, "owner:d")
        H = "ai-research-harness"
        self.single[(H, 50)] = {"id": 50, "body": "凍結を解いてよい", "created_at": "2026-12-20T04:00:00Z", "author_association": "OWNER"}
        self.single[(R, 51)] = {"id": 51, "body": "解いてよい", "created_at": "2026-12-20T06:00:00Z", "author_association": "OWNER"}
        self.single[(R, 52)] = {"id": 52, "body": "【F 研究執行】承認します", "created_at": "2026-12-20T04:00:00Z",
                                "author_association": "OWNER"}
        self.single[(R, 53)] = {"id": 53, "body": "解いてよい", "created_at": "2026-12-20T04:00:00Z", "author_association": "NONE"}
        cases = {"0": "0", "1": "0", "99": "0", "51": "0", "52": "0", "53": "0", "5": "0", "50": "1"}
        self.comments[f"{R}#482"] = [cm(5, "B 総監督", "[作業] d 主 FROZEN G4", at="2026-12-20T03:00:00Z")]
        for rid, want in cases.items():
            with self.subTest(requires=rid):
                self.comments[f"{R}#482"][1:] = [cm(6, "F 研究執行", f"[作業] id={R}#482/5.1 READY requires={rid}",
                                                    at="2026-12-20T05:00:00Z")]
                self.assertEqual(self.count("d"), (0, want))
        self.fail_on = "issues/comments/50"                               # 承認が読めない：件数を出さない
        self.assertEqual(self.count("d"), (1, "読めない"))

    def test_others_cannot_change_an_item_and_owner_can(self):
        self.issue(482, "owner:d")
        self.comments[f"{R}#482"] = [cm(1, "B 総監督", "[作業] d 主 READY G4"),
                                     cm(2, "E 品質保証", f"[作業] id={R}#482/1.1 DONE", at="2026-12-20T05:01:00Z")]
        self.assertEqual(self.count("d"), (0, "1"))
        self.comments[f"{R}#482"].append(cm(3, "D 設計", f"[作業] id={R}#482/1.1 RUNNING", at="2026-12-20T05:02:00Z"))
        self.assertEqual(self.count("d"), (0, "0"))

    def test_requires_wait_until_done(self):
        self.issue(482, "owner:d")
        self.comments[f"{R}#482"] = [cm(1, "B 総監督", f"[作業] d 主 READY G4\n[作業] d 次 READY G4 requires={R}#482/1.1 完了=表")]
        code, out = self.main("next", "d", "--json")
        p = json.loads(out)
        self.assertEqual(([x["id"] for x in p["ready"]], p["counts"]["依存待ち"]), ([f"{R}#482/1.1"], 1))
        self.comments[f"{R}#482"].append(cm(2, "D 設計", f"[作業] id={R}#482/1.1 DONE", at="2026-12-20T05:30:00Z"))
        code, out = self.main("next", "d", "--json")
        self.assertEqual([x["id"] for x in json.loads(out)["ready"]], [f"{R}#482/1.2"])

    def test_priority_order(self):
        self.issue(482, "owner:d")
        self.comments[f"{R}#482"] = [cm(1, "B 総監督", "[作業] d 予備 READY G4\n[作業] d 主 READY G4\n[作業] d 次 READY G4")]
        code, out = self.main("next", "d", "--json")
        self.assertEqual([x["priority"] for x in json.loads(out)["ready"]], ["主", "次", "予備"])

    # 読めない時は「作業が無い」と読まない
    def test_unreadable_is_not_zero(self):
        self.issue(482, "owner:d")
        self.comments[f"{R}#482"] = [cm(1, "B 総監督", "[作業] d 主 READY G4")]
        self.fail_on = "issues/482/comments"
        self.assertEqual(self.count("d"), (1, "読めない"))
        code, out = self.main("next", "d")
        self.assertEqual(code, 1)
        self.assertIn("件数は出さない", out)
        self.assertNotIn("READY 0", out)
        self.fail_on = "ai-research-harness/issues?state=open"
        self.assertEqual(self.count("d"), (1, "読めない"))

    def test_fenced_examples_untrusted_and_unknown_ids_are_ignored(self):
        self.issue(482, "owner:d")
        self.comments[f"{R}#482"] = [cm(1, "G 基盤開発", "形の例：\n```\n[作業] d 主 READY G4\n```\n`[作業] d 主 READY G4`"),
                                     cm(2, "B 総監督", "[作業] d 主 READY G4", assoc="NONE"),       # 書き手の限りの外
                                     cm(3, "B 総監督", f"[作業] id={R}#482/99.1 DONE"),             # 定めの無い id
                                     cm(4, "B 総監督", "[作業] x 主 READY G4")]                     # 形が読めない
        code, out = self.main("next", "d", "--json")
        p = json.loads(out)
        self.assertEqual((p["ready"], len(p["bad"])), ([], 3))

    def test_indented_lines_and_tilde_fences_are_examples(self):
        """E 7881540066 の所見 2：字下げの行（1 字・4 字・タブ）と ~~~ の囲みは例。"""
        self.issue(482, "owner:d")
        for body in (" [作業] d 主 READY G4", "    [作業] d 主 READY G4", "\t[作業] d 主 READY G4",
                     "~~~\n[作業] d 主 READY G4\n~~~", "~~~\n```\n~~~\n~~~\n[作業] d 主 READY G4\n~~~"):
            with self.subTest(body=body):
                self.comments[f"{R}#482"] = [cm(1, "B 総監督", body)]
                self.assertEqual(self.count("d"), (0, "0"))
        self.comments[f"{R}#482"] = [cm(1, "B 総監督", "~~~\n例\n~~~\n[作業] d 主 READY G4")]
        self.assertEqual(self.count("d"), (0, "1"))

    def test_role_header_needs_space_or_bracket_after_letter(self):
        """E 7881540066 の所見 6：【Frozen】・【Data】は役割の頭でない。"""
        self.issue(482, "owner:d")
        for head, want in (("Frozen", "0"), ("Final", "0"), ("Bad news", "0"), ("Data", "0"), ("D", "1"), ("B 総監督", "1")):
            with self.subTest(head=head):
                self.comments[f"{R}#482"] = [cm(1, head, "[作業] d 主 READY G4")]
                self.assertEqual(self.count("d"), (0, want))
        self.comments[f"{R}#482"] = [cm(1, "Frozen", "[作業] d 主 FROZEN G4")]
        code, out = self.main("next", "d", "--json")
        self.assertEqual((json.loads(out)["counts"]["FROZEN"], len(json.loads(out)["bad"])), (0, 1))

    def test_broken_wait_record_is_unreadable(self):
        """E 7881540066 の所見 3：待ちの記録が壊れていたら、件数を出さない（その相手を黙って飛ばさない）。"""
        self.issue(9, "owner:b", repo="ai-research-harness")
        self.comments["ai-research-harness#9"] = [cm(1, "F 研究執行", "[作業] d 主 READY K3")]
        WT.main(["--work", self.work, "set", "d", "ask", "ai-research-harness#9", "--by", "b"], run=self.run_, out=io.StringIO(),
                env={}, home=self.work)
        self.assertEqual(self.count("d"), (0, "1"))
        for name in ("d.json", "d.more.json"):
            with self.subTest(name=name):
                path = os.path.join(self.work, WT.DIR, name)
                keep = None
                if os.path.exists(path):
                    with open(path) as f:
                        keep = f.read()
                with open(path, "w") as f:
                    f.write("{壊れ")
                self.assertEqual(self.count("d"), (1, "読めない"))
                code, out = self.main("next", "d")
                self.assertIn("待ちの記録が壊れている", out)
                if keep is None:
                    os.remove(path)
                else:
                    with open(path, "w") as f:
                        f.write(keep)
        self.assertEqual(self.count("d"), (0, "1"))

    def test_pipe_in_goal_is_escaped_in_table(self):
        """E 7881540066 の所見 4：目当ての | で表の列がずれない。"""
        self.issue(482, "owner:d")
        self.comments[f"{R}#482"] = [cm(1, "B 総監督", "[作業] d 主 READY G1|x|y 完了=a|b")]
        code, out = self.main("next", "d")
        row = [x for x in out.splitlines() if x.startswith("| 1 |")][0]
        self.assertEqual(row, f"| 1 | {R}#482/1.1 | 主 | G1\\|x\\|y | a\\|b |")
        self.assertEqual(row.replace("\\|", "").count("|"), 6)

    def test_places_queue_from_and_wait_records(self):
        self.issue(482, "owner:d")
        self.issue(9, "owner:b", repo="ai-research-harness")
        self.comments["ai-research-harness#9"] = [cm(1, "F 研究執行", "[作業] d 主 READY K3")]
        self.assertEqual(self.count("d"), (0, "0"))                               # キューの外の Issue は読まない
        self.assertEqual(self.count("d", "--from", "ai-research-harness#9"), (0, "1"))
        WT.main(["--work", self.work, "set", "d", "ask", "ai-research-harness#9", "--by", "b"], run=self.run_, out=io.StringIO(),
                env={}, home=self.work)
        self.assertEqual(self.count("d"), (0, "1"))                               # 待ちの記録の相手も読む
        code, out = self.main("next", "d", "--from", "other#1")
        self.assertEqual(code, 1)

    # 条件 2：作業の行・出力にパス・ホスト名・会話の識別を書かない
    def test_leak_check_on_lines_and_output(self):
        self.issue(482, "owner:d")
        body = "[作業] d 主 READY G4 完了=節点の恒等式の表 止め=反例 1 つ"
        self.comments[f"{R}#482"] = [cm(7881377908, "B 総監督", body)]
        code, out = self.main("next", "d")
        rules = LK.load_rules()
        self.assertEqual(LK.scan_text(body + "\n" + out, rules, "text"), [])
        bad = "[作業] d 主 READY G4 完了=" + "session" + "_" + "0" * 24 + " の表"   # 対照：会話の識別の形（偽の値）は検査に当たる
        self.assertNotEqual(LK.scan_text(bad, rules, "text"), [])


if __name__ == "__main__":
    unittest.main()


class ParallelReadTests(unittest.TestCase):
    """#272 の順 4：読む所のコメントを並んで読む。結果は 1 つずつ読んだ時と同じで、時間は最も遅い所に近い。"""

    def test_parallel_read_same_result_and_faster(self):
        import threading
        import time
        sys.path.insert(0, os.path.join(ROOT, "tools", "ops"))
        import work as WK
        H = "ai-research-harness"
        comments = {n: [cm(n * 10 + 1, "B 総監督", f"[作業] d 主 READY G{n}\n[作業] d 次 READY G{n} requires={H}#{n}/{n * 10 + 1}.1"),
                        cm(n * 10 + 2, "D 設計", f"[作業] id={H}#{n}/{n * 10 + 1}.1 DONE", at="2026-12-20T05:30:00Z")]
                    for n in range(1, 7)}
        live, peak = [0], [0]
        lock = threading.Lock()

        def run(argv, **kw):
            path = argv[-1]
            if "/issues?state=open" in path:
                return subprocess.CompletedProcess(argv, 0, "[]", "")
            with lock:
                live[0] += 1
                peak[0] = max(peak[0], live[0])
            time.sleep(0.3)
            with lock:
                live[0] -= 1
            n = int(path.split("/")[4])
            return subprocess.CompletedProcess(argv, 0, json.dumps(comments[n]), "")
        extra = [f"{H}#{n}" for n in range(1, 7)]
        t0 = time.monotonic()
        p = WK.plan(run, "d", extra)
        took = time.monotonic() - t0
        self.assertEqual([x["id"] for x in p["ready"]], [f"{H}#{n}/{n * 10 + 1}.2" for n in range(1, 7)])
        self.assertEqual((p["counts"]["DONE"], p["bad"]), (6, []))
        self.assertGreater(peak[0], 1)                                   # 並んで読んだ
        self.assertLessEqual(peak[0], WK.MAX_PARALLEL)
        self.assertLess(took, 6 * 0.3 * 0.6)
        peak[0] = 0
        with mock.patch.object(WK, "MAX_PARALLEL", 2):                   # 上限を守る
            WK.plan(run, "d", extra)
        self.assertEqual(peak[0], 2)
        with mock.patch.object(WK, "MAX_PARALLEL", 1):                   # 1 つずつでも同じ結果
            q = WK.plan(run, "d", extra)
        self.assertEqual(([x["id"] for x in q["ready"]], q["counts"]), ([x["id"] for x in p["ready"]], p["counts"]))
