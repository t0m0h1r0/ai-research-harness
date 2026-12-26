"""tools/ops/waits.py（v0.3.0：待ちの理由の記録と止まりの検出）の試験。gh は偽（鍵の名は gh api の実物の出力から：
issues の state・pull_request、pulls の merged、comments の body・created_at・updated_at・author_association）。"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import old_team  # noqa: E402,F401  前の役の文字の試験
import datetime as dt
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools", "ops"))
spec = importlib.util.spec_from_file_location("waits", os.path.join(HERE, "..", "tools", "ops", "waits.py"))
WT = importlib.util.module_from_spec(spec)
spec.loader.exec_module(WT)
T0 = dt.datetime(2026, 12, 7, 10, 0, 0, tzinfo=dt.timezone.utc)


def c(who, body, at, assoc="OWNER"):
    return {"body": f"【{who}】{body}", "created_at": at, "updated_at": at, "author_association": assoc}


class WaitsTests(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="arh-waits-test-")
        self.addCleanup(shutil.rmtree, self.work, True)
        self.issues = {}     # "repo#n" -> issue dict
        self.pulls = {}
        self.comments = {}
        self.queue = {"t0m0h1r0/ccd-two-phase": [], "t0m0h1r0/ai-research-harness": []}
        self.fail_gh = False
        self.raise_on = None
        self.env = {}                                                           # 本物の会話の記録を読まない

    def run_(self, argv, **kw):
        self.assertEqual(argv[:2], ["gh", "api"])                             # 読むだけ
        self.assertNotIn("-X", argv)
        path = argv[-1]
        if "comments" in path or "/issues?state=open" in path:
            self.assertIn("--paginate", argv)                                 # 100 件を超える物も 1 つの配列で読む
        if self.raise_on and self.raise_on in path:
            raise OSError("偽の失敗")
        if self.fail_gh:
            return subprocess.CompletedProcess(argv, 1, "", "HTTP 502")
        if "/issues?state=open" in path:
            repo = path.split("/issues")[0][len("repos/"):]
            return subprocess.CompletedProcess(argv, 0, json.dumps(self.queue[repo]), "")
        parts = path.split("?")[0].split("/")                                 # repos/o/r/issues/n[/comments] or pulls/n
        self.assertIn(parts[2], ("ccd-two-phase", "ai-research-harness"))    # 段 2：研究のリポジトリは新しい名を明示して読む
        key = f"{'basilisk-cupy' if parts[2] == 'ccd-two-phase' else parts[2]}#{parts[4]}"   # 試験の資料は旧い名の鍵のまま（同じリポジトリ）
        data = (self.comments.get(key, []) if parts[-1] == "comments" else
                self.pulls[key] if parts[3] == "pulls" else self.issues[key])
        return subprocess.CompletedProcess(argv, 0, json.dumps(data), "")

    def main(self, *args, at=T0):
        out = io.StringIO()
        code = WT.main(["--work", self.work, *args], run=self.run_, out=out, now=lambda: at, env=self.env, home=self.work)
        return code, out.getvalue()

    def rows(self, at):
        code, out = self.main("check", "--json", at=at)
        return code, {r["role"]: r for r in json.loads(out)}

    def pr(self, key, state="open", merged=False, head="cc2eaf8" + "0" * 33, merged_at="2026-12-07T10:05:00Z"):
        self.issues[key] = {"state": state, "pull_request": {"url": "x"}}           # pulls の実物の鍵：merged・merged_at・head.sha
        self.pulls[key] = {"merged": merged, "merged_at": merged_at if merged else None, "state": state, "head": {"sha": head}}

    def test_new_research_name_reads_the_same_repository(self):
        """その 131 の段 0：新しい名 ccd-two-phase#N も相手として受け、GitHub は今の名（basilisk-cupy）で読む（同じ番号）。"""
        self.issues["basilisk-cupy#20"] = {"state": "closed"}
        code, out = self.main("set", "a", "user", "ccd-two-phase#20")
        self.assertEqual(code, 0, out)
        _, r = self.rows(T0)
        self.assertEqual(r["a"]["state"], "済んでいる（動かす）")
        code, out = self.main("set", "a", "user", "other-repo#20")
        self.assertNotEqual(code, 0)
        self.assertIn("ccd-two-phase", out)

    def test_set_and_clear_write_local_records(self):
        code, out = self.main("set", "g", "verdict", "ai-research-harness#181", "--note", "C・E の判定待ち")
        self.assertEqual(code, 0, out)
        d = os.path.join(self.work, ".arh-waits")
        self.assertEqual(os.stat(d).st_mode & 0o777, 0o700)
        self.assertEqual(os.stat(os.path.join(d, "g.json")).st_mode & 0o777, 0o600)
        with open(os.path.join(d, "g.json")) as f:
            self.assertEqual(json.load(f), {"role": "g", "kind": "verdict", "on": ["ai-research-harness#181"],
                                            "since": "2026-12-07T10:00:00Z", "note": "C・E の判定待ち",
                                            "by": "ce"})
        self.assertEqual(self.main("clear", "g")[0], 0)
        self.assertFalse(os.path.exists(os.path.join(d, "g.json")))
        with open(os.path.join(d, "g.log")) as f:
            self.assertEqual(len(f.readlines()), 2)                               # 履歴は足すだけ

    def test_set_refuses_bad_input(self):
        for args, word in ((["set", "h", "merge", "basilisk-cupy#1"], "の 1 文字"),
                           (["set", "g", "wait", "basilisk-cupy#1"], "種類は"),
                           (["set", "g", "merge", "other-repo#1"], "相手は"),
                           (["set", "g", "merge", "file:/x"], "相手は"),
                           (["set", "g", "job", "file:/x\nfile:/y"], "相手は"),
                           (["set", "g", "verdict"], "相手が要る"),
                           (["set", "g", "user", "--note", "x" * 201], "200 字"),
                           (["set", "g", "verdict", "basilisk-cupy#1", "--by", "f"], "--by は")):
            code, out = self.main(*args)
            self.assertEqual(code, 1, args)
            self.assertIn(word, out, args)
        self.assertFalse(os.path.exists(os.path.join(self.work, ".arh-waits", "g.json")))

    def test_verdict_names_the_current_head(self):
        """その 74 の B：PR の判定は 1 行目が今の head を名指す物だけ。待ち始める前の物も数える（書く前に済んでいた時）。"""
        self.pr("ai-research-harness#181")
        self.main("set", "g", "verdict", "ai-research-harness#181")
        self.comments["ai-research-harness#181"] = [
            c("E 品質保証", "#181 head `1111111`：**判定：OK**", "2026-12-07T10:20:00Z"),          # 古い head：数えない
            c("C 監修", "#181 head `cc2eaf8`：**判定：要修正**", "2026-12-07T10:30:00Z"),
            c("E 品質保証", "判定：OK cc2eaf8", "2026-12-07T10:40:00Z", assoc="NONE")]             # 持ち主でない：数えない
        _, r = self.rows(T0 + dt.timedelta(hours=1))
        self.assertEqual(r["g"]["state"], "待っている")
        self.assertIn("今の head（cc2eaf8）への判定の来た担当：C／待つ担当：C・E", r["g"]["targets"][0])
        self.assertEqual(r["g"]["hours"], 1.0)
        self.comments["ai-research-harness#181"].append(c("E 品質保証", "#181 head `cc2eaf8`：**判定：OK**",
                                                          "2026-12-07T09:00:00Z"))          # 待ち始める前でも、今の head なら
        _, r = self.rows(T0 + dt.timedelta(hours=1))
        self.assertEqual(r["g"]["state"], "済んでいる（動かす）")              # 要修正でも、待っていた役割が動く番

    def test_verdict_on_an_issue_counts_after_since(self):
        """Issue（head が無い）への判定は、前のとおり待ち始めた後の物を数える。"""
        self.issues["basilisk-cupy#145"] = {"state": "open"}
        self.main("set", "g", "verdict", "basilisk-cupy#145")
        self.comments["basilisk-cupy#145"] = [c("C 監修", "判定：OK", "2026-12-07T09:00:00Z"),
                                              c("E 品質保証", "判定：OK", "2026-12-07T10:10:00Z")]
        _, r = self.rows(T0)
        self.assertEqual(r["g"]["state"], "待っている")
        self.assertIn("判定の来た担当：E／待つ担当：C・E（待ち始めた後）", r["g"]["targets"][0])

    def test_verdict_by_one_reviewer(self):
        """C の #182 の要修正 2：E の OK が既に有効で、C の取り直しだけを待つ（--by c）。E は待ち始める前・C は後 → 済んでいる。"""
        self.pr("basilisk-cupy#575")
        code, out = self.main("set", "a", "verdict", "basilisk-cupy#575", "--by", "c")
        self.assertIn("C・E の判定（C）", out)
        self.comments["basilisk-cupy#575"] = [c("E 品質保証", "head `1111111`：**判定：OK**", "2026-12-07T09:00:00Z")]
        _, r = self.rows(T0)
        self.assertEqual(r["a"]["state"], "待っている")
        self.comments["basilisk-cupy#575"].append(c("C 監修", "head `cc2eaf8`：**判定：OK**", "2026-12-07T10:20:00Z"))
        _, r = self.rows(T0)
        self.assertEqual(r["a"]["state"], "済んでいる（動かす）")
        self.main("set", "a", "verdict", "basilisk-cupy#575", "--by", "c,e")        # 既定と同じ：両方
        _, r = self.rows(T0)
        self.assertEqual(r["a"]["state"], "待っている")

    def test_user_without_target_is_not_machine_readable(self):
        """C の #182 の要修正 1：相手なしの user も「機械では読めない」（「待っている」と読み違えない）。"""
        self.main("set", "c", "user", "--note", "ユーザーの判断待ち")
        _, r = self.rows(T0)
        self.assertEqual(r["c"]["state"], "機械では読めない")

    def test_approval_merge_closed_user_job_empty(self):
        self.pr("ai-research-harness#181")
        self.pr("basilisk-cupy#518")
        self.issues["basilisk-cupy#20"] = {"state": "closed"}
        job = os.path.join(self.work, "end.mark")
        self.main("set", "f", "approval", "ai-research-harness#181")
        self.main("set", "c", "merge", "basilisk-cupy#518")
        self.main("set", "a", "user", "basilisk-cupy#20")
        self.main("set", "d", "user", "ai-research-harness#181")
        self.main("set", "e", "job", f"file:{job}")
        self.main("set", "b", "empty")
        _, r = self.rows(T0)
        self.assertEqual({k: r[k]["state"] for k in "abcdef"},
                         {"a": "済んでいる（動かす）", "b": "待っている", "c": "待っている", "d": "機械では読めない",
                          "e": "待っている", "f": "待っている"})
        self.comments["ai-research-harness#181"] = [c("F 研究執行", "#181 の head cc2eaf8 を承認します", "2026-12-07T10:10:00Z")]
        self.pulls["basilisk-cupy#518"]["merged"] = True
        open(job, "w").close()
        self.queue["t0m0h1r0/ccd-two-phase"] = [{"number": 9, "title": "x", "labels": [{"name": "owner:b"}]}]
        _, r = self.rows(T0)
        self.assertEqual({k: r[k]["state"] for k in "bcef"}, {k: "済んでいる（動かす）" for k in "bcef"})

    def test_no_record_with_and_without_queue(self):
        self.queue["t0m0h1r0/ai-research-harness"] = [
            {"number": 1, "title": "x", "labels": [{"name": "owner:g"}]},
            {"number": 2, "title": "y", "labels": [{"name": "needs:c"}], "pull_request": {}}]
        code, r = self.rows(T0)
        self.assertEqual(code, 0)
        self.assertEqual((r["g"]["state"], r["g"]["queue"]), ("記録なし・キューあり", 1))
        self.assertEqual(r["c"]["state"], "記録なし・キューあり")
        self.assertEqual(r["a"]["state"], "記録なし・キューが空")

    def test_unreadable_is_reported(self):
        d = os.path.join(self.work, ".arh-waits")
        os.makedirs(d, mode=0o700)
        with open(os.path.join(d, "a.json"), "w") as f:
            f.write("{壊れ")
        code, r = self.rows(T0)
        self.assertEqual(code, 1)
        self.assertEqual(r["a"]["state"], "記録が壊れている")
        self.main("set", "g", "merge", "basilisk-cupy#518")
        self.fail_gh = True
        code, r = self.rows(T0)
        self.assertEqual(code, 1)
        self.assertEqual(r["g"]["state"], "読めない（GitHub か相手の形）")
        self.assertIn("basilisk-cupy#518：読めない（Stop）", r["g"]["targets"][0])
        self.assertIsNone(r["g"]["queue"])

    def test_table_output(self):
        code, out = self.main("check")
        self.assertEqual(code, 0)
        self.assertIn("| 役割 | 状態 | 種類 | 相手 | 待ち（時間） | キュー |", out)
        self.assertEqual(len([x for x in out.splitlines() if x.startswith("| ")]), 9)


    # #182 の E の要修正
    def test_all_targets_must_be_done(self):
        self.pr("basilisk-cupy#518")
        self.pr("basilisk-cupy#575", merged=True)
        self.main("set", "c", "merge", "basilisk-cupy#518", "basilisk-cupy#575")
        _, r = self.rows(T0)
        self.assertEqual(r["c"]["state"], "待っている")                          # 一部だけ済んでも動かさない
        self.assertEqual(r["c"]["targets"], ["basilisk-cupy#518：まだ開いている", "basilisk-cupy#575：マージ済み"])

    def test_what_counts_as_verdict_and_approval(self):
        self.pr("ai-research-harness#182")
        self.main("set", "g", "verdict", "ai-research-harness#182", "--by", "c")
        self.main("set", "f", "approval", "ai-research-harness#182")
        at = "2026-12-07T10:00:00Z"                                            # 待ち始めた時刻ちょうどは数える
        self.comments["ai-research-harness#182"] = [
            c("C 監修", "確かめを始めます（引き継ぎの連絡）", at),                 # 判定の語が無い：数えない
            c("F 研究執行", "#182 の確かめの範囲の決め", at),                     # 「承認」が無い：数えない
            c("C 監修", "承認します", at),                                       # 【F でない：承認と数えない
            c("F 研究執行", "承認します", at, assoc="NONE")]                     # 持ち主でない：数えない
        _, r = self.rows(T0)
        self.assertEqual((r["g"]["state"], r["f"]["state"]), ("待っている", "待っている"))
        self.comments["ai-research-harness#182"] += [c("C 監修", "cc2eaf8 判定：OK", at), c("F 研究執行", "承認します（cc2eaf8）", at)]
        _, r = self.rows(T0)
        self.assertEqual((r["g"]["state"], r["f"]["state"]), ("済んでいる（動かす）", "済んでいる（動かす）"))

    def test_links_are_refused(self):
        d = os.path.join(self.work, ".arh-waits")
        other = os.path.join(self.work, "other")
        os.makedirs(other)
        os.symlink(other, d)
        code, out = self.main("set", "g", "user")
        self.assertEqual(code, 1)
        self.assertIn("記録の場所がリンク", out)
        os.remove(d)
        os.makedirs(d, mode=0o700)
        target = os.path.join(self.work, "target.txt")
        valid = json.dumps({"role": "g", "kind": "empty", "on": [], "since": "2026-12-07T09:00:00Z", "note": ""})
        with open(target, "w") as f:
            f.write(valid)                                                     # 正しい形の記録をリンクの先に置く
        os.symlink(target, os.path.join(d, "g.json"))
        code, out = self.main("set", "g", "user")
        self.assertEqual(code, 1)
        self.assertIn("g.json に書けない", out)
        with open(target) as f:
            self.assertEqual(f.read(), valid)                                   # リンクの先に書かない
        code, r = self.rows(T0)
        self.assertEqual((code, r["g"]["state"]), (1, "記録が壊れている"))

    def test_broken_records_do_not_break_check(self):
        d = os.path.join(self.work, ".arh-waits")
        os.makedirs(d, mode=0o700)
        bad = {"a": {"kind": "merge", "since": 5, "on": []}, "b": {"kind": "merge", "since": None, "on": []},
               "c": {"kind": "merge", "since": "x", "on": None}, "d": {"kind": "merge", "since": "x", "on": "a#1"},
               "e": {"kind": "verdict", "since": "x", "on": [], "by": 5}, "f": ["not", "a", "dict"]}
        for k, v in bad.items():
            with open(os.path.join(d, f"{k}.json"), "w") as f:
                json.dump(v, f)
        self.main("set", "g", "empty")
        code, r = self.rows(T0)
        self.assertEqual(code, 1)
        self.assertEqual({k: r[k]["state"] for k in "abcdef"}, {k: "記録が壊れている" for k in "abcdef"})
        self.assertEqual(r["g"]["state"], "待っている")                          # ほかの役割は読める

    def test_unreadable_parts_set_exit_1(self):
        self.pr("basilisk-cupy#518")
        self.main("set", "c", "merge", "basilisk-cupy#518")
        self.raise_on = "pulls/518"                                            # 相手だけが読めない
        code, r = self.rows(T0)
        self.assertEqual((code, r["c"]["state"]), (1, "読めない（GitHub か相手の形）"))
        self.raise_on = "/issues?state=open"                                   # キューの読みが例外
        code, r = self.rows(T0)
        self.assertEqual(code, 1)
        self.assertIsNone(r["c"]["queue"])
        self.assertEqual(r["a"]["state"], "記録なし（キューを読めない）")


    # v0.3.0 の受け渡しの 1 行と、#182 の E の軽微
    def test_lines_for_f(self):
        self.pr("basilisk-cupy#518", merged=True)
        self.pr("ai-research-harness#182")
        self.main("set", "c", "merge", "basilisk-cupy#518")
        self.main("set", "g", "verdict", "ai-research-harness#182")
        self.queue["t0m0h1r0/ai-research-harness"] = [{"number": 1, "title": "x", "labels": [{"name": "owner:a"}]}]
        code, out = self.main("check", "--lines")
        self.assertEqual(code, 0)
        lines = out.splitlines()
        self.assertIn("c\tGitHub のキューを確認：basilisk-cupy#518（待っていたマージが済んだ。waits.py clear c の後に続きを）", lines)
        self.assertIn("d\t（キューが空：B が先の仕事を足す）", lines)
        self.assertIn("b\t（キューが空：B が先の仕事を足す）", lines)
        self.assertFalse([x for x in lines if x.startswith(("g\t", "a\t"))])      # 待っている・キューあり は出さない
        with self.assertRaises(SystemExit):                                       # 2 つの出し方は同時に選べない
            self.main("check", "--lines", "--json")

    def test_user_with_open_target_and_unknown_kind(self):
        self.pr("ai-research-harness#1")
        self.main("set", "a", "user", "ai-research-harness#1")
        _, r = self.rows(T0)
        self.assertEqual(r["a"]["state"], "機械では読めない")                         # 相手が開いている人の答え
        self.assertEqual(r["a"]["targets"], ["ai-research-harness#1：人の答え（機械では読めない）"])
        d = os.path.join(self.work, ".arh-waits")
        with open(os.path.join(d, "b.json"), "w") as f:
            json.dump({"kind": "later", "since": "2026-12-07T10:00:00Z", "on": []}, f)  # 知らない種類
        code, r = self.rows(T0)
        self.assertEqual((code, r["b"]["state"]), (1, "記録が壊れている"))


    # その 74 の B
    def test_old_job_mark_is_not_the_end(self):
        job = os.path.join(self.work, "end.mark")
        open(job, "w").close()
        os.utime(job, (T0.timestamp() - 3600, T0.timestamp() - 3600))         # 待ち始めの 1 時間前
        self.main("set", "e", "job", f"file:{job}")
        _, r = self.rows(T0)
        self.assertEqual(r["e"]["state"], "待っている")
        self.assertIn("終わりの印が待ち始めより古い", r["e"]["targets"][0])
        os.utime(job, (T0.timestamp() + 60, T0.timestamp() + 60))
        _, r = self.rows(T0)
        self.assertEqual(r["e"]["state"], "済んでいる（動かす）")

    def test_notified_time_is_kept(self):
        self.pr("basilisk-cupy#518")
        self.pulls["basilisk-cupy#518"]["merged"] = True
        self.main("set", "c", "merge", "basilisk-cupy#518")
        code, out = self.main("notified", "c", at=T0 + dt.timedelta(minutes=30))
        self.assertEqual(code, 0, out)
        _, r = self.rows(T0 + dt.timedelta(hours=2, minutes=30))
        self.assertEqual((r["c"]["state"], r["c"]["notified_hours"]), ("済んでいる（動かす）", 2.0))
        code, out = self.main("check", at=T0 + dt.timedelta(hours=2, minutes=30))
        self.assertIn("| c | 済んでいる（動かす）（F が知らせてから 2.0 時間） |", out)
        self.assertIn("記録が無いか壊れている", self.main("notified", "d")[1])


    # #190 の E の軽微
    def test_head_only_in_the_first_line(self):
        self.pr("ai-research-harness#181")
        self.main("set", "g", "verdict", "ai-research-harness#181", "--by", "c")
        self.comments["ai-research-harness#181"] = [
            c("C 監修", "#181 head `1111111`：**判定：OK**\n\n再判定の対象：cc2eaf8 を次に見る", "2026-12-07T10:30:00Z")]
        _, r = self.rows(T0)
        self.assertEqual(r["g"]["state"], "待っている")                          # 本文の後ろの head は数えない

    def test_notified_role_shape_and_history(self):
        self.main("set", "c", "user")
        for bad in ("ab", "../x", "h"):
            code, out = self.main("notified", bad)
            self.assertEqual(code, 1, bad)
            self.assertIn("の 1 文字", out)
        self.assertEqual(self.main("notified", "c", at=T0 + dt.timedelta(minutes=5))[0], 0)
        with open(os.path.join(self.work, ".arh-waits", "c.log")) as f:
            lines = [json.loads(x) for x in f]
        self.assertEqual(lines[-1], {"role": "c", "notified": "2026-12-07T10:05:00Z"})   # 履歴に足す
        self.assertEqual(len(lines), 2)                                         # 上書きでなく足す（C の #191 の軽微）

    def test_job_mark_in_the_same_second(self):
        job = os.path.join(self.work, "end.mark")
        open(job, "w").close()
        os.utime(job, (T0.timestamp(), T0.timestamp()))                        # 待ち始めと同じ秒：新しい側
        self.main("set", "e", "job", f"file:{job}")
        _, r = self.rows(T0)
        self.assertEqual(r["e"]["state"], "済んでいる（動かす）")


    # v0.4 の実測
    def test_record_done_once_and_stats(self):
        self.pr("basilisk-cupy#518", merged=True)
        self.main("set", "c", "merge", "basilisk-cupy#518")                     # 10:00 から待つ
        for m in (10, 20):                                                      # 2 回見ても 1 回だけ足す
            code, _ = self.main("check", "--record", at=T0 + dt.timedelta(minutes=m))
            self.assertEqual(code, 0)
        with open(os.path.join(self.work, ".arh-waits", "c.log")) as f:
            seen = [json.loads(x) for x in f if "done_seen" in x]
        self.assertEqual(seen, [{"role": "c", "done_seen": "2026-12-07T10:10:00Z", "done_seen_for": "2026-12-07T10:00:00Z",
                                 "done_at": "2026-12-07T10:05:00Z"}])                  # 実際に済んだ時刻（マージの時刻）
        self.main("notified", "c", at=T0 + dt.timedelta(minutes=30))
        self.main("clear", "c", at=T0 + dt.timedelta(minutes=71))              # 済んでから 66 分、知らせてから 41 分で動いた
        self.main("set", "g", "user", at=T0 + dt.timedelta(hours=1))            # 開いたまま
        code, out = self.main("stats", at=T0 + dt.timedelta(hours=3))
        self.assertEqual(code, 0)
        # t1 10:05（マージ）・t2 10:10（初めて見た）・t3 10:30（知らせ）・t4 11:11（記録を消した）
        self.assertIn("| c | 1 | 1.2 | 1・0.1・未計測 0 | 1・1.0・未計測 0 | 1・0.7・未計測 0 | ― |", out)
        self.assertIn("| g | 1 | 0.0 | 0・―・未計測 0 | 0・―・未計測 0 | 0・―・未計測 0 | 2.0 時間 |", out)
        self.assertIn("| a | 0 | 0.0 | 0・―・未計測 0 | 0・―・未計測 0 | 0・―・未計測 0 | ― |", out)
        self.assertIn("- 「記録を消した」（t4）は担当が待ちの記録を消した時刻で、研究の仕事へ戻ったか（t5）は見ていない（未計測）", out)
        code, out = self.main("stats", "--hours", "1", at=T0 + dt.timedelta(hours=3))   # 窓の外の待ちは数えない
        self.assertIn("| c | 0 | 0.0 |", out)
        self.assertIn("| g | 0 | 0.0 | 0・―・未計測 0 | 0・―・未計測 0 | 0・―・未計測 0 | 2.0 時間 |", out)

    def test_check_without_record_writes_nothing(self):
        self.pr("basilisk-cupy#518", merged=True)
        self.main("set", "c", "merge", "basilisk-cupy#518")
        self.main("check")
        with open(os.path.join(self.work, ".arh-waits", "c.log")) as f:
            self.assertEqual(len(f.readlines()), 1)                              # set の 1 行だけ


    # #195 の E の要修正
    def log(self, role, *lines):
        d = os.path.join(self.work, ".arh-waits")
        os.makedirs(d, mode=0o700, exist_ok=True)
        with open(os.path.join(d, f"{role}.log"), "a") as f:
            for x in lines:
                f.write((x if isinstance(x, str) else json.dumps(x)) + "\n")

    def test_record_only_done_rows(self):
        self.pr("basilisk-cupy#518")                                            # 開いたまま：待っている
        self.main("set", "c", "merge", "basilisk-cupy#518")
        self.main("check", "--record")
        with open(os.path.join(self.work, ".arh-waits", "c.log")) as f:
            self.assertNotIn("done_seen", f.read())

    def test_done_seen_belongs_to_its_wait_and_average(self):
        s = lambda h, m=0: (T0 + dt.timedelta(hours=h, minutes=m)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.log("c",
                 {"role": "c", "kind": "merge", "on": ["basilisk-cupy#1"], "since": s(0), "note": ""},
                 {"role": "c", "done_seen": s(0, 20), "done_seen_for": s(0), "done_at": s(0, 10)},
                 {"role": "c", "clear": s(1, 20)},                               # t1→t2 0.17、t2→t4 1.0
                 {"role": "c", "kind": "merge", "on": ["basilisk-cupy#2"], "since": s(2), "note": ""},
                 {"role": "c", "done_seen": s(3), "done_seen_for": s(2), "done_at": None},          # 済んだ時刻が読めない
                 {"role": "c", "done_seen": s(4), "done_seen_for": s(0), "done_at": s(0, 50)},       # 前の待ちの物：付かない
                 {"role": "c", "clear": s(6)})                                    # F が見てから 3.0
        code, out = self.main("stats", at=T0 + dt.timedelta(hours=7))
        # t1→t2：1 件（0.17）・未計測 1（2 件目は済んだ時刻が読めない：F が見た時刻で埋めない）
        # t2→t4：平均 (1.0 + 3.0) / 2。t3→t4：知らせが無い 2 件は未計測
        self.assertIn("| c | 2 | 5.3 | 1・0.2・未計測 1 | 2・2.0・未計測 0 | 0・―・未計測 2 | ― |", out)

    def test_default_window_is_72_hours(self):
        s = lambda h: (T0 - dt.timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.log("a", {"role": "a", "kind": "user", "on": [], "since": s(80), "note": ""}, {"role": "a", "clear": s(79)},
                 {"role": "a", "kind": "user", "on": [], "since": s(70), "note": ""}, {"role": "a", "clear": s(69)})
        code, out = self.main("stats", at=T0)
        self.assertIn("待ちの実測（直近 72 時間", out)
        self.assertIn("| a | 1 | 1.0 |", out)                                 # 70 時間前の 1 件だけ

    def test_done_at_from_verdict_comments(self):
        self.pr("ai-research-harness#195")
        self.main("set", "g", "verdict", "ai-research-harness#195")
        self.comments["ai-research-harness#195"] = [
            c("C 監修", "cc2eaf8 判定：OK", "2026-12-07T10:20:00Z"), c("C 監修", "cc2eaf8 判定：OK（取り直し）", "2026-12-07T10:50:00Z"),
            c("E 品質保証", "cc2eaf8 判定：OK", "2026-12-07T10:40:00Z")]
        _, r = self.rows(T0 + dt.timedelta(hours=1))
        self.assertEqual(r["g"]["done_at"], "2026-12-07T10:40:00Z")             # 各担当の最初の判定の、遅い方

    def test_history_is_robust(self):
        d = os.path.join(self.work, ".arh-waits")
        os.makedirs(d, mode=0o700)
        other = os.path.join(self.work, "other.log")
        with open(other, "w") as f:
            f.write(json.dumps({"role": "b", "kind": "user", "on": [], "since": "2026-12-07T09:00:00Z"}) + "\n")
        os.symlink(other, os.path.join(d, "b.log"))                            # リンクはたどらない
        self.log("e", "{壊れ", '["配列"]', '"kind since clear"', {"role": "e", "kind": "user", "on": [], "since": "2026-12-07T09:00:00"},   # 時差なし
                 {"role": "e", "clear": "2026-12-07T09:30:00Z"})
        code, out = self.main("stats", at=T0)
        self.assertEqual(code, 0)
        self.assertIn("| b | 0 | 0.0 |", out)
        self.assertIn("| e | 1 | 0.5 |", out)

    def test_overlapping_set_counts_until_the_next_set(self):
        s = lambda h: (T0 + dt.timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.log("f", {"role": "f", "kind": "user", "on": [], "since": s(0)},
                 {"role": "f", "kind": "user", "on": [], "since": s(1)}, {"role": "f", "clear": s(2)})
        code, out = self.main("stats", at=T0 + dt.timedelta(hours=3))
        self.assertIn("| f | 2 | 2.0 |", out)                                 # C の #195 の軽微

    # v0.4.1 の順 1（#1 E 7524568879 の Minor 1・2、F 7525085453）
    def test_every_wait_lands_in_exactly_one_place(self):
        """上書きで終わった待ちも、各区間の「測れた」か「未計測」に入る。測れた ＋ 未計測 ＋ 開いている ＝ 待ちの件数。"""
        s = lambda h, m=0: (T0 + dt.timedelta(hours=h, minutes=m)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.log("f",
                 {"role": "f", "kind": "merge", "on": ["x#1"], "since": s(0)},
                 {"role": "f", "done_seen": s(0, 30), "done_seen_for": s(0), "done_at": s(0, 6)},
                 {"role": "f", "kind": "user", "on": [], "since": s(1)},           # 上書き：t1→t2 は測れる、t4 は無い
                 {"role": "f", "notified": s(1, 30)},
                 {"role": "f", "kind": "user", "on": [], "since": s(2)},           # 上書き：何も測れない
                 {"role": "f", "clear": s(3)},                                      # clear で終わった
                 {"role": "f", "kind": "user", "on": [], "since": s(4)})           # 今も開いている
        code, out = self.main("stats", at=T0 + dt.timedelta(hours=5))
        self.assertEqual(code, 0)
        # 4 件、待った時間の計 3.0（開いている待ちは入れない）：t1→t2 は 1 件目だけ測れる（0.4）・未計測 2（上書きの 2 件目・clear の 3 件目）＋ 開いている 1
        #       t2→t4・t3→t4 は clear の 3 件目に t2・t3 が無いので測れない：未計測 3 ＋ 開いている 1
        self.assertIn("| f | 4 | 3.0 | 1・0.4・未計測 2 | 0・―・未計測 3 | 0・―・未計測 3 | 1.0 時間 | 1・2・1 |", out)
        self.assertIn("- 窓の中の全ての待ち 4 件：clear で終わった 1・上書きで終わった 2", out)
        self.assertIn("・今も開いている 1。", out)                                  # 合計の行の開いている
        self.assertIn("測れた割合：t1→t2 1/4（25%）・t2→t4 0/4（0%）・t3→t4 0/4（0%）", out)
        self.assertIn("Meter（meter.py --role）の「待ちの時間」は clear で終わった待ちだけ", out)

    # v0.4.1 の順 2（自分の計測を set に添える）
    def talk(self, sid, n, start_min=0, ctx=(5, 100, 1000, 50), compact=False):
        """偽の会話の記録（応答 n 回）を、本物の置き場の形（<home>/.claude/projects/<名>/<識別>.jsonl）に書く。"""
        d = os.path.join(self.work, ".claude", "projects", "-x-work")
        os.makedirs(d, exist_ok=True)
        rows = [{"type": "user", "timestamp": (T0 + dt.timedelta(minutes=start_min)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                 "message": {"role": "user", "content": "偽"}}]
        if compact:
            rows.append({"type": "user", "isCompactSummary": True, "timestamp": rows[0]["timestamp"],
                         "message": {"role": "user", "content": "要約"}})
        for i in range(n):
            u = dict(zip(("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"), ctx))
            rows.append({"type": "assistant", "timestamp": (T0 + dt.timedelta(minutes=start_min + i + 1)).strftime(
                "%Y-%m-%dT%H:%M:%SZ"), "message": {"id": f"m{i}", "role": "assistant", "usage": u, "content": []}})
        with open(os.path.join(d, sid + ".jsonl"), "w") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")

    def test_set_adds_own_numbers_only(self):
        sid = "-".join(["fake", "talk", "one"])
        self.talk(sid, 4, compact=True)
        self.env = {"CLAUDE_CODE_SESSION_ID": sid}
        code, out = self.main("set", "g", "user")
        self.assertEqual(code, 0)
        self.assertIn("自分の計測：応答 4・1 回の応答あたりの文脈 1,055", out)      # (5 + 1000 + 50)
        with open(os.path.join(self.work, ".arh-waits", "g.log")) as f:
            raw = f.read()
        rec = json.loads(raw.splitlines()[-1])
        self.assertEqual(rec["self"], {"start": "2026-12-07T10:00:00Z", "responses": 4, "ctx_avg": 1055,
                                       "cache_read": 4000, "output": 400, "compactions": 1})
        self.assertNotIn(sid, raw)                                              # 会話の識別・場所は書かない
        self.assertNotIn(".claude", raw)

    def test_set_without_a_readable_talk_is_unmeasured(self):
        for env in ({}, {"CLAUDE_CODE_SESSION_ID": "../x"}, {"CLAUDE_CODE_SESSION_ID": "missing"}):
            with self.subTest(env=env):
                self.env = env
                code, out = self.main("set", "c", "user")
                self.assertEqual(code, 0)                                       # 計測は待ちの記録を止めない
                self.assertIn("自分の計測：未計測", out)
                with open(os.path.join(self.work, ".arh-waits", "c.json")) as f:
                    self.assertNotIn("self", json.load(f))
        code, out = self.main("stats", at=T0 + dt.timedelta(hours=1))
        self.assertIn("| c | 0 | 未計測 | 未計測 | 未計測 | 未計測 | 未計測 |", out)

    def test_set_survives_empty_and_unreadable_talks(self):
        """会話の記録が空・応答が無い・読めない（場所がディレクトリ）・読みの途中で例外、のどれでも、待ちの登録は通り、
        計測は「未計測」（C 7526761330・E 7526774024 の軽微、#1 B 7527520134 の 3）。"""
        d = os.path.join(self.work, ".claude", "projects", "-x-work")
        os.makedirs(d, exist_ok=True)
        sid = "-".join(["fake", "talk", "bad"])
        p = os.path.join(d, sid + ".jsonl")
        self.env = {"CLAUDE_CODE_SESSION_ID": sid}

        def check(label):
            code, out = self.main("set", "d", "user")
            self.assertEqual(code, 0, label)
            self.assertIn("自分の計測：未計測", out, label)
            with open(os.path.join(self.work, ".arh-waits", "d.json")) as f:
                self.assertNotIn("self", json.load(f), label)
        open(p, "w").close()                                                    # 空
        check("空")
        with open(p, "w") as f:                                                 # 応答が無い（0 で割らない）
            f.write(json.dumps({"type": "user", "timestamp": "2026-12-07T10:00:00Z", "message": {}}) + "\n{壊れ\n")
        check("応答が無い")
        os.remove(p)
        os.mkdir(p)                                                             # 読めない（ディレクトリ）
        check("読めない")
        os.rmdir(p)
        self.talk(sid, 2)
        import meter as real_meter
        orig = real_meter.read_transcript

        def boom(*a, **k):
            raise RuntimeError("偽の読みの失敗")
        real_meter.read_transcript = boom
        self.addCleanup(setattr, real_meter, "read_transcript", orig)
        check("読みの途中で例外")

    def test_stats_lists_latest_and_growth_per_talk(self):
        sid = "-".join(["fake", "talk", "two"])
        self.env = {"CLAUDE_CODE_SESSION_ID": sid}
        self.talk(sid, 2)
        self.main("set", "e", "user", at=T0 + dt.timedelta(minutes=10))
        self.main("clear", "e", at=T0 + dt.timedelta(minutes=20))
        self.talk(sid, 6)                                                       # 同じ会話で応答が 4 回増えた
        self.main("set", "e", "user", at=T0 + dt.timedelta(minutes=30))
        self.talk(sid, 3, start_min=40)                                         # 会話が替わった（始めの時刻が違う）
        self.main("set", "e", "user", at=T0 + dt.timedelta(minutes=50))
        self.talk(sid, 4, start_min=40)
        self.main("set", "e", "user", at=T0 + dt.timedelta(minutes=55))
        code, out = self.main("stats", at=T0 + dt.timedelta(hours=1))
        # 最後の 1 組：応答 4、文脈の平均 1,055、キャッシュの読み 4,000。増え：(6−2)+(4−3)=5 応答、(6000−2000)+(4000−3000)=5,000
        self.assertIn("| e | 4 | 4 | 1,055 | 4,000 | 0 | 5・5,000 |", out)
        self.assertIn("| a | 0 | 未計測 |", out)
        code, out = self.main("stats", "--hours", "0.2", at=T0 + dt.timedelta(hours=1))   # 10:48 から：10:50・10:55 の 2 つ
        self.assertIn("| e | 2 | 4 | 1,055 | 4,000 | 0 | 1・1,000 |", out)
        code, out = self.main("stats", "--hours", "0.1", at=T0 + dt.timedelta(hours=1))   # 10:54 から：10:55 だけ
        self.assertIn("| e | 1 | 4 | 1,055 | 4,000 | 0 | 0・0 |", out)

    def test_overwritten_wait_never_borrows_the_next_set_as_t4(self):
        s = lambda h: (T0 + dt.timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.log("c",
                 {"role": "c", "kind": "merge", "on": ["x#1"], "since": s(0)},
                 {"role": "c", "done_seen": s(1), "done_seen_for": s(0), "done_at": s(0)},
                 {"role": "c", "notified": s(1)},
                 {"role": "c", "kind": "user", "on": [], "since": s(2)}, {"role": "c", "clear": s(3)})
        code, out = self.main("stats", at=T0 + dt.timedelta(hours=4))
        self.assertIn("| c | 2 | 3.0 | 1・1.0・未計測 1 | 0・―・未計測 2 | 0・―・未計測 2 | ― | 1・1・0 |", out)

    def test_window_counts_only_waits_that_start_inside(self):
        """窓の前に始まった待ちは、終わり方にも区間にも数えない（件数と同じ規則）。開いている待ちが窓の前なら、開いているの
        時間は出すが、窓の中の件数には入れない。"""
        s = lambda h: (T0 - dt.timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.log("a", {"role": "a", "kind": "user", "on": [], "since": s(80)},
                 {"role": "a", "kind": "user", "on": [], "since": s(10)}, {"role": "a", "clear": s(9)},
                 {"role": "a", "kind": "user", "on": [], "since": s(100)})       # 時刻の順でない古い set：窓の外で開いたまま
        code, out = self.main("stats", at=T0)
        self.assertIn("| a | 1 | 1.0 | 0・―・未計測 1 | 0・―・未計測 1 | 0・―・未計測 1 | 100.0 時間 | 1・0・0 |", out)
        self.assertIn("- 窓の中の全ての待ち 1 件：clear で終わった 1・上書きで終わった 0", out)

    def test_every_row_adds_up_on_many_histories(self):
        """多くの履歴で、各役割の行の 3 区間の全てで、測れた ＋ 未計測 ＋ 開いている（窓の中）＝ 待ちの件数。"""
        import random
        import re
        rnd = random.Random(7)
        for trial in range(40):
            for r in "abcdefg":
                p = os.path.join(self.work, ".arh-waits", f"{r}.log")
                if os.path.exists(p):
                    os.remove(p)
            for r in "abcdefg":
                t, last = 0, None
                rows = []
                for _ in range(rnd.randint(0, 12)):
                    t += rnd.randint(1, 50)
                    at = (T0 + dt.timedelta(minutes=t)).strftime("%Y-%m-%dT%H:%M:%SZ")
                    kind = rnd.choice(["set", "set", "clear", "seen", "notified"])
                    if kind == "set":
                        last = at
                        rows.append({"role": r, "kind": "user", "on": [], "since": at})
                    elif kind == "clear":
                        rows.append({"role": r, "clear": at})
                    elif kind == "seen" and last:
                        rows.append({"role": r, "done_seen": at, "done_seen_for": last,
                                     "done_at": rnd.choice([None, last])})
                    elif kind == "notified":
                        rows.append({"role": r, "notified": at})
                if rows:
                    self.log(r, *rows)
            hours = rnd.choice([72, 3, 1])
            code, out = self.main("stats", "--hours", str(hours), at=T0 + dt.timedelta(hours=11))
            self.assertEqual(code, 0)
            tot = 0
            for line in out.splitlines():
                m = re.match(r"\| ([a-g]) \| (\d+) \| [\d.]+ \| (.+) \| (.+) \| (.+) \| (.+) \| (\d+)・(\d+)・(\d+) \|$", line)
                if not m:
                    continue
                n, opened = int(m.group(2)), int(m.group(9))
                self.assertEqual(int(m.group(7)) + int(m.group(8)) + opened, n, (trial, line))
                for c in m.group(3, 4, 5):
                    got, miss = re.match(r"(\d+)・.*・未計測 (\d+)", c).groups()
                    self.assertEqual(int(got) + int(miss) + opened, n, (trial, line))
                tot += n
            self.assertIn(f"- 窓の中の全ての待ち {tot} 件", out)


    # #195 の E の再判定：実際に済んだ時刻の読みの全ての種類と、行への集約
    def test_done_at_kinds_and_row_aggregation(self):
        job = os.path.join(self.work, "end.mark")
        open(job, "w").close()
        os.utime(job, (T0.timestamp() + 600, T0.timestamp() + 600))            # 10:10
        self.main("set", "e", "job", f"file:{job}")
        self.issues["basilisk-cupy#20"] = {"state": "closed", "closed_at": "2026-12-07T10:20:00Z"}
        self.main("set", "a", "user", "basilisk-cupy#20")
        self.pr("ai-research-harness#1")
        self.main("set", "f", "approval", "ai-research-harness#1")
        self.comments["ai-research-harness#1"] = [c("F 研究執行", "承認します（2 回目。cc2eaf8）", "2026-12-07T10:45:00Z"),
                                                  c("F 研究執行", "承認します（cc2eaf8）", "2026-12-07T10:30:00Z")]   # PR：head を名指す
        self.pr("basilisk-cupy#518", merged=True, merged_at="2026-12-07T10:05:00Z")
        self.issues["basilisk-cupy#575"] = {"state": "closed", "closed_at": "2026-12-07T10:40:00Z"}
        self.main("set", "c", "merge", "basilisk-cupy#518", "basilisk-cupy#575")   # 2 つとも読める → 遅い方
        self.issues["basilisk-cupy#576"] = {"state": "closed"}                        # 閉じた時刻が無い
        self.main("set", "b", "merge", "basilisk-cupy#518", "basilisk-cupy#576")   # 一方が読めない → 行に出さない
        self.pr("basilisk-cupy#577", merged=True, merged_at=12345)                  # 文字列でない時刻 → 読めない
        self.main("set", "d", "merge", "basilisk-cupy#577")
        _, r = self.rows(T0 + dt.timedelta(hours=1))
        self.assertEqual(r["e"]["done_at"], "2026-12-07T10:10:00Z")                    # 終わりの印の更新時刻
        self.assertEqual(r["a"]["done_at"], "2026-12-07T10:20:00Z")                    # 閉じた時刻
        self.assertEqual(r["f"]["done_at"], "2026-12-07T10:30:00Z")                    # 最初の承認
        self.assertEqual(r["c"]["done_at"], "2026-12-07T10:40:00Z")                    # 遅い方
        self.assertNotIn("done_at", r["b"])
        self.assertNotIn("done_at", r["d"])
        self.assertEqual({k: r[k]["state"] for k in "abcdef"}, {k: "済んでいる（動かす）" for k in "abcdef"})


if __name__ == "__main__":
    unittest.main()


class TableTests(WaitsTests):
    """その 96 の 2・3（#1 G 7529331561、F の決め）：複数の待ち・承認の照らし・頼み・割り当て・短い表。"""
    AT = "2026-12-07T10:30:00Z"

    def table(self, role, at=T0 + dt.timedelta(hours=1)):
        code, out = self.main("table", role, at=at)
        self.assertEqual(code, 0, out)
        return {l.split(" | ")[0][2:]: l.split(" | ")[2] for l in out.splitlines()
                if l.startswith("| ") and not l.startswith(("| 相手", "| ---"))}, out

    def test_several_waits_per_role_and_clear_one(self):
        self.pr("ai-research-harness#243")
        self.pr("ai-research-harness#245", merged=True)
        self.issues["basilisk-cupy#482"] = {"state": "open"}
        self.main("set", "g", "verdict", "ai-research-harness#243")
        self.main("set", "g", "merge", "ai-research-harness#245", "--add")
        self.main("set", "g", "user", "basilisk-cupy#482", "--add")
        t, out = self.table("g")
        self.assertEqual(t, {"ai-research-harness#243": "まだ", "ai-research-harness#245": "済み", "basilisk-cupy#482": "分からない"})
        self.assertIn("に GitHub をその場で読んだ", out)
        code, rows = self.rows(T0 + dt.timedelta(hours=1))                     # check・stats は最初の待ちを読む（今まで通り）
        self.assertEqual(rows["g"]["on"], ["ai-research-harness#243"])
        self.main("clear", "g", "--on", "ai-research-harness#243")
        t, _ = self.table("g")
        self.assertEqual(set(t), {"ai-research-harness#245", "basilisk-cupy#482"})
        code, rows = self.rows(T0 + dt.timedelta(hours=1))
        self.assertEqual(rows["g"]["on"], ["ai-research-harness#245"])         # 残りの最初の物が、最初の待ちに上がる
        self.main("set", "g", "verdict", "ai-research-harness#243")             # 足さない set は、全てを替える
        t, _ = self.table("g")
        self.assertEqual(set(t), {"ai-research-harness#243"})
        self.main("clear", "g")
        t, _ = self.table("g")
        self.assertEqual(t, {"―": "待ちの記録が無い"})

    def test_approval_must_name_the_current_head_or_the_sha(self):
        self.pr("ai-research-harness#247", head="55cc23d" + "1" * 33)
        self.main("set", "f", "approval", "ai-research-harness#247")
        key = "ai-research-harness#247"
        self.comments[key] = [c("F 研究執行", "**承認します**：head 364c9e8 の文", self.AT)]       # 前の head
        t, _ = self.table("f")
        self.assertEqual(t[key], "まだ")
        self.assertIn("承認の後に head が変わった", self.table("f")[1])          # 既知の誤り（F の足し）
        self.comments[key] = [dict(c("F 研究執行", "**承認します**：head 55cc23d", self.AT), updated_at="2026-12-07T10:40:00Z")]
        self.assertEqual(self.table("f")[0][key], "まだ")                       # 編集された承認は数えない
        self.comments[key] = [c("F 研究執行", "**承認します**：head 55cc23d", self.AT),
                              c("F 研究執行", "承認の取り消し：見直す", "2026-12-07T10:40:00Z")]
        t, out = self.table("f")
        self.assertEqual(t[key], "まだ")
        self.assertIn("取り消し", out)
        self.comments[key] = [c("F 研究執行", "**承認します**：head 55cc23d", self.AT)]
        self.assertEqual(self.table("f")[0][key], "済み")
        sha = "d7bcf58c" + "0" * 56
        self.main("set", "f", "approval", key, "--sha", sha)
        self.assertEqual(self.table("f")[0][key], "まだ")                       # SHA-256 を名指さない
        self.comments[key] = [c("F 研究執行", f"**承認します**：文書 SHA-256 `{sha}`", self.AT)]
        self.assertEqual(self.table("f")[0][key], "済み")
        code, out = self.main("set", "f", "approval", key, "--sha", "d7bcf58c")
        self.assertEqual(code, 1)                                               # 全桁でない SHA-256 は受けない

    def test_ask_and_assign(self):
        self.issues["ai-research-harness#1"] = {"state": "open"}
        self.issues["basilisk-cupy#482"] = {"state": "open"}
        self.main("set", "g", "ask", "ai-research-harness#1", "--by", "d")
        self.main("set", "d", "assign", "basilisk-cupy#482")
        self.comments["ai-research-harness#1"] = [c("E 品質保証", "答え", self.AT)]
        self.comments["basilisk-cupy#482"] = [c("F 研究執行", "DE の割り当ての相談", self.AT),     # D の 1 文字でない
                                              c("F 研究執行", "割り当て：D2 の候補の表は A", self.AT)]   # 数字の続く語（#248 C）
        self.assertEqual(self.table("g")[0]["ai-research-harness#1"], "まだ")
        self.assertEqual(self.table("d")[0]["basilisk-cupy#482"], "まだ")
        self.comments["ai-research-harness#1"].append(c("D 設計", "頼まれた数", self.AT))
        self.comments["basilisk-cupy#482"].append(c("F 研究執行", "割り当て：D は順 160 の表", self.AT))
        t, out = self.table("g")
        self.assertEqual(t["ai-research-harness#1"], "済み")
        self.assertIn("1 行目の役割の頭で読む", out)                             # 限りを書く
        self.assertEqual(self.table("d")[0]["basilisk-cupy#482"], "済み")
        code, out = self.main("set", "g", "ask", "ai-research-harness#1", "--by", "x")
        self.assertEqual(code, 1)

    def test_unknown_and_broken_are_never_done(self):
        self.issues["basilisk-cupy#20"] = {"state": "open"}
        self.main("set", "a", "user", "basilisk-cupy#20")
        with open(os.path.join(self.work, ".arh-waits", "a.more.json"), "w") as f:
            f.write("{壊れ")
        t, out = self.table("a")
        self.assertEqual(t["basilisk-cupy#20"], "分からない")
        self.assertIn("| ― | ― | 分からない | 記録が壊れている | ― |", out)


class TableGapTests(TableTests):
    """#248 E 7529686289 の Major 1・Minor 2・3・5。"""
    KEY = "ai-research-harness#247"

    def approval_state(self, comments):
        self.pr(self.KEY, head="55cc23d" + "1" * 33)
        self.main("set", "f", "approval", self.KEY)
        self.comments[self.KEY] = comments
        return self.table("f")[0][self.KEY]

    def test_retraction_and_negation_are_not_approvals(self):
        AT, LATER = self.AT, "2026-12-07T10:40:00Z"
        self.assertEqual(self.approval_state([c("F 研究執行", "承認の取り消し：head 55cc23d の承認を取り消す", AT)]), "まだ")
        self.assertEqual(self.approval_state([c("F 研究執行", "**承認します**：head 55cc23d", AT),
                                              c("F 研究執行", "承認の取り消し：head 55cc23d の承認を取り消す", LATER)]), "まだ")
        for neg in ("承認しません：head 55cc23d は未確認", "承認待ち：head 55cc23d を C が見ている", "承認できません：55cc23d"):
            with self.subTest(neg):
                self.assertEqual(self.approval_state([c("F 研究執行", neg, AT)]), "まだ")
        self.assertEqual(self.approval_state([c("C 監修", "**承認します**：head 55cc23d", AT)]), "まだ")     # F でない
        self.assertEqual(self.approval_state([c("F 研究執行", "**承認します**：head 55cc23", AT)]), "まだ")   # 6 字
        self.assertEqual(self.approval_state([c("F 研究執行", "メモ\n**承認します**：head 55cc23d", AT)]), "まだ")  # 2 行目
        self.assertEqual(self.approval_state([c("F 研究執行", "**v0.6.1 のリリースの承認。** head 55cc23d", AT)]), "済み")

    def test_clear_on_keeps_other_targets_and_refuses_unknown(self):
        self.pr("ai-research-harness#243")
        self.pr("ai-research-harness#245")
        self.main("set", "g", "verdict", "ai-research-harness#243", "ai-research-harness#245")
        self.main("clear", "g", "--on", "ai-research-harness#243")
        self.assertEqual(set(self.table("g")[0]), {"ai-research-harness#245"})
        code, out = self.main("clear", "g", "--on", "ai-research-harness#999")
        self.assertEqual(code, 1)
        self.assertIn("相手 ai-research-harness#999 が無い", out)
        with open(os.path.join(self.work, ".arh-waits", "g.log")) as f:
            self.assertIn('"clear_on": "ai-research-harness#243"', f.read())
        self.main("set", "g", "merge", "ai-research-harness#243", "--add")
        self.main("clear", "g")
        self.assertFalse(os.path.exists(os.path.join(self.work, ".arh-waits", "g.more.json")))

    def test_ask_needs_every_role_and_assign_needs_the_word_and_f(self):
        self.issues["ai-research-harness#1"] = {"state": "open"}
        self.issues["basilisk-cupy#482"] = {"state": "open"}
        self.main("set", "g", "ask", "ai-research-harness#1", "--by", "d,e")
        self.main("set", "d", "assign", "basilisk-cupy#482")
        self.comments["ai-research-harness#1"] = [c("D 設計", "答え", self.AT)]
        self.comments["basilisk-cupy#482"] = [c("F 研究執行", "D は順 160 の表", self.AT),          # 割り当ての語が無い
                                              c("B 総監督", "割り当て：D は順 160", self.AT)]         # F でない
        self.assertEqual(self.table("g")[0]["ai-research-harness#1"], "まだ")
        self.assertEqual(self.table("d")[0]["basilisk-cupy#482"], "まだ")

    def test_empty_is_unknown_in_the_table_and_sha_only_for_approval(self):
        self.main("set", "a", "empty")
        self.assertEqual(self.table("a")[0]["（自分のキュー）"], "分からない")
        code, out = self.main("set", "a", "verdict", "ai-research-harness#1", "--sha", "a" * 64)
        self.assertEqual(code, 1)
