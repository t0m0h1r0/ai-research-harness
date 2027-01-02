"""tools/ops/problems.py（問題の票の止める範囲）の試験。GitHub は偽物だけ。票の形は、実物の 1 件め（研究 #893）から。"""
import datetime
import io
import os
import sys
import unittest
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import old_team  # noqa: E402,F401
import check_merge_ready as CM  # noqa: E402
import problems as P  # noqa: E402

R, H = P.REPOS
NOW = datetime.datetime(2026, 12, 27, 3, 0, tzinfo=datetime.timezone.utc)
REAL = """<!-- 問題の票 -->
**何が起きたか（1文）と型**：文を別の所へ移す時に、項や条件が落ちる。局所の収支の定理が落としている。
**止める範囲**：
docs/notes/192_local_balance_theorem.md
formal/CrestFormal/BudgetChain.lean
**次に見る日**：2026-12-29

（止めるのは、3.5 次を「成る」と書く PR。）

## 掘る
"""


def ticket(scope, what="小さい型の話", n=7):
    return {"number": n, "title": "t", "labels": [{"name": "問題"}], "body": f"**何が起きたか（1文）と型**：{what}\n**止める範囲**：{scope}\n**次に見る日**：x\n"}


class Base(unittest.TestCase):
    def setUp(self):
        self.t = {R: [], H: []}
        self.comments, self.broken = [], ""

    def get(self, path):
        if self.broken and self.broken in path:
            raise P.Unreadable("x")
        repo = path.split("/")[2]
        if "/issues?" in path:
            self.assertIn("labels=" + urllib.parse.quote("問題") + "&", path)
            return self.t[repo]
        if "/comments?" in path:
            return self.comments
        self.fail(path)

    def stops(self, *files, repo=R, n=50, body="", branch="t/9-x", heads="PB", now=NOW):
        return P.stops(repo, n, body, branch, list(files), self.get, heads, now)


class ScopeTests(Base):
    def test_the_first_real_ticket(self):
        self.t[R] = [dict(ticket(""), number=893, body=REAL)]
        self.assertEqual(len(self.stops("docs/notes/192_local_balance_theorem.md")), 1)      # 範囲の中
        self.assertEqual(self.stops("docs/notes/187_x.md", "tools/a.py"), [])                 # 範囲の外
        self.assertEqual(self.stops("docs/notes/192_local_balance_theorem.md", body="直し\n\n対策：#893\n"), [])
        self.assertEqual(self.stops("docs/notes/192_local_balance_theorem.md", repo=H), [])   # 別のリポジトリの同じ道
        self.assertEqual(self.stops("formal/CrestFormal/BudgetChain.lean", body="- 対策：#12、#893"), [])
        self.assertEqual(self.stops("formal/CrestFormal/BudgetChain.lean", body="直し\r\n対策：#893\r\n"), [])          # 画面で書いた本文
        for body in ("対策：#894", "#893 の対策です", "対策は #893", "対策：893", "対策：まだ無い（#893 とは別の PR）", "対策：これは #893 の対策ではない",
                     "対策：\n#893", "**対策**：\nまだ直していない。#893 が開いている", "対策：#893 ではない", "対策：#8931"):   # 行の全体が番号だけ
            self.assertEqual(len(self.stops("formal/CrestFormal/BudgetChain.lean", body=body)), 1, body)

    def test_forms_of_a_row(self):
        for scope, files, hit in (("design/", ["design/a/b.md"], 1), ("design/", ["designs/a.md"], 0), ("a.md", ["b/a.md"], 0),
                                  ("\n- `a.md`\n- b.md", ["b.md"], 1), (f"{H}:a.md", ["a.md"], 0), ("無し", ["a.md"], 0)):
            self.t[R] = [ticket(scope)]
            self.assertEqual(len(self.stops(*files)), hit, scope)
        self.t[R] = [ticket(f"{H}:tools/x.py")]
        self.assertEqual(len(self.stops("tools/x.py", repo=H)), 1)
        for scope in ("crest/step", "crest/step/", "/crest/step/a.py", "./crest/step", "\n- x.md\n**crest/step/a.py**\n`y.md`", "\n**crest/step/**", "\r\ncrest/step/\r"):
            self.t[R] = [ticket(scope)]                                                          # 書き方の違いで黙って外れない（C・E、#307）
            self.assertEqual(len(self.stops("crest/step/a.py")), 1, scope)
            self.assertEqual(self.stops("crest/stepper/a.py"), [], scope)
        self.assertIn("範囲に当たる", P.stops("basilisk-cupy", 50, "", None, ["crest/step/a.py"], self.get, "P", NOW)[0])     # 旧い名
        self.assertIn("照らせないリポジトリ", P.stops("other", 50, "", None, [], self.get, "P", NOW)[0])

    def test_numbers(self):
        self.t[R] = [ticket("\n#50\n#60")]
        self.assertEqual(len(self.stops("x.md")), 1)                                             # その PR
        self.assertEqual(self.stops("x.md", n=51), [])
        self.assertEqual(len(self.stops("x.md", n=51, branch="t/60-work")), 1)                   # 票の枝
        for body, hit in (("票：#60", 1), ("Closes #60", 1), ("#60 を参照", 0), (f"票：{H}#60", 0)):
            self.assertEqual(len(self.stops("x.md", n=51, body=body)), hit, body)

    def test_unreadable_stops_every_pr_but_its_fix(self):
        for body in ("", "**止める範囲**：\n**次に見る日**：", "**止める範囲**：（ファイルの道か票の番号。1行に1つ）", "**止める範囲**：全部です",
                     "**止める範囲**：a.md\n**止める範囲**：b.md", "**止める範囲**：a.md\n**tools/ops/**：理由"):
            self.t[R] = [dict(ticket(""), body=body)]
            self.assertIn("範囲が読めない", self.stops("x.md")[0], body)
            self.assertEqual(self.stops("x.md", body="対策：#7"), [])
        for self.broken in (R + "/issues", H + "/issues"):
            self.assertIn("取れない", self.stops("x.md")[0])
            self.assertIn("取れない", self.stops("x.md", body="対策：#7")[0])
        self.broken = ""
        self.t[R] = [ticket("a.md")]
        self.assertIn("ファイルが読めない", P.stops(R, 1, "", None, None, self.get, "P", NOW)[0])
        self.get_, self.get = self.get, lambda path: {"message": "x"}
        self.assertIn("取れない", self.stops("x.md")[0])

    def test_tracking_label_and_prs_do_not_stop(self):
        self.t[R] = [dict(ticket("a.md"), labels=[{"name": "問題：追跡"}]), dict(ticket("a.md"), pull_request={})]
        self.assertEqual(self.stops("a.md"), [])

    def test_two_tickets_are_two_reasons(self):
        self.t[R], self.t[H] = [ticket("a.md"), ticket("a.md", n=8)], [ticket(f"{R}:a.md", n=9)]
        self.assertEqual(len(self.stops("a.md")), 3)
        self.assertEqual(len(self.stops("a.md", body=f"対策：#7\n対策：{H}#9")), 1)


class LiftTests(Base):
    LINE = "【P 統括】止めを外す：#50 | 期限 2026-12-29 | 理由：別の道で確かめた"

    def lift(self, line=None, **k):
        self.comments = [dict({"body": line or self.LINE, "created_at": "2026-12-26T16:00:00Z", "updated_at": "2026-12-26T16:00:00Z",
                               "author_association": "OWNER"}, **k)]
        return self.stops("a.md") == []

    def test_only_the_window_role_with_reason_and_short_limit(self):
        self.t[R] = [ticket("a.md")]
        self.assertTrue(self.lift())
        self.assertTrue(self.lift(self.LINE.replace("12-29", "12-30")))                          # 書いた日（12-27 JST）から 3 日
        for bad in (self.LINE.replace("12-29", "12-31"), self.LINE.replace("【P 統括】", "【K 整備】"), self.LINE.replace("#50", "#51"),
                    self.LINE.split(" | 理由")[0], self.LINE.replace("別の道で確かめた", ""), self.LINE.replace("12-29", "13-29"), "x\n" + self.LINE):
            self.assertFalse(self.lift(bad), bad)
        self.assertFalse(self.lift(author_association="NONE"))
        self.assertFalse(self.lift(updated_at="2026-12-26T17:00:00Z"))
        self.broken = "/comments"
        self.assertFalse(self.lift())

    def test_it_ends_with_the_day(self):
        self.t[R] = [ticket("a.md")]
        self.lift()
        end = datetime.datetime(2026, 12, 29, 14, 59, tzinfo=datetime.timezone.utc)
        self.assertEqual(self.stops("a.md", now=end), [])
        self.assertEqual(len(self.stops("a.md", now=end + datetime.timedelta(minutes=1))), 1)

    def test_safety_and_theorems_cannot_be_lifted(self):
        for t in (ticket("a.md", "安全の決まりが抜けた"), ticket("a.md", "本線の定理の条件が落ちた"), ticket("\na.md\nformal/"),
                  ticket("\na.md\ndocs/notes/187_x.md"), ticket("\na.md\ndocs/notes/"), ticket("\na.md\ndocs/"), ticket("\na.md\ntools/ops"), dict(ticket(""), body="**止める範囲**：a.md\n")):
            self.t[R] = [t]
            self.assertFalse(self.lift(), t["body"])
            self.assertIn("外せない", self.stops("a.md")[0])


class MergeCheckTests(Base):
    def test_the_merge_check_refuses_and_passes(self):
        head = "a" * 40
        ok = [{"body": f"【{w}】{head} **判定：OK**", "created_at": "t", "updated_at": "t", "author_association": "OWNER"} for w in "CE"]
        pr = {"state": "open", "base": {"ref": "main"}, "labels": [], "head": {"sha": head, "ref": "g/9-x"}, "body": ""}

        green = {"total_count": 1, "check_runs": [{"name": "unit", "status": "completed", "conclusion": "success", "head_sha": head, "app": {"slug": "github-actions"}}]}

        def gh(path):
            if "/check-runs" in path:
                return green
            if "/files" in path:
                return [{"filename": "new.py", "previous_filename": "tools/a.py"}]                # 改名は元の道も見る
            return pr if path.endswith("/pulls/5") else ok if "/issues/5/comments" in path else self.get(path)
        out, keep = io.StringIO(), sys.stdout
        try:
            sys.stdout = out
            self.assertEqual(CM.main(["5"], gh=gh), 0)
            self.t[H] = [ticket("tools/a.py")]
            self.assertEqual(CM.main(["5"], gh=gh), 1)
            pr["body"] = "対策：#7"
            self.assertEqual(CM.main(["5"], gh=gh), 0)
            self.broken = R + "/issues"
            self.assertEqual(CM.main(["5"], gh=gh), 1)
        finally:
            sys.stdout = keep
        self.assertIn(f"問題の票 {H}#7 の止める範囲に当たる（tools/a.py）", out.getvalue())

    def test_command_line(self):
        self.t[R] = [ticket("a.md")]
        pr, tree = {"body": "", "head": {"ref": "x"}}, {"tree": [{"path": "b/a.md"}]}

        def get(path):
            return tree if "/git/trees/main" in path else [{"filename": "a.md"}] if "/files" in path else pr if "/pulls/" in path else self.get(path)
        out = io.StringIO()
        self.assertEqual(P.main(["list"], get=get, out=out), 0)
        self.assertIn("a.md（**当たるファイルが main に無い**）", out.getvalue())                  # 打ち間違いに気づける
        tree["tree"].append({"path": "a.md"})
        out = io.StringIO()
        P.main(["list"], get=get, out=out)
        self.assertNotIn("当たるファイルが", out.getvalue())
        self.assertEqual([P.main([f"o/{R}", "50"], get=get, heads="P", out=out), P.main([f"o/{H}", "50"], get=get, heads="P", out=out)], [1, 0])
        self.broken = "/issues"
        self.assertEqual((P.main(["list"], get=get, out=out), P.main(["x"], get=get, out=out)), (2, 2))


class TemplateTests(unittest.TestCase):
    def test_template_is_short_and_has_the_fields(self):
        with open(os.path.join(HERE, "..", "profiles", "basilisk-cupy", "problem.md"), encoding="utf-8") as f:
            t = f.read()
        self.assertLessEqual(len(t), 600)                                                        # 上げるのはユーザーの承認だけ（#303 の 5 節）
        with self.assertRaises(P.Unreadable):                                                    # 書き込む前のひな型は、どの PR も止める
            P.scope(t, R)
        self.assertEqual(P.scope(t.replace("（ファイルの道か票の番号。1行に1つ）", "\na.md\n#3"), R), [(R, "a.md"), (R, 3)])


if __name__ == "__main__":
    unittest.main()
