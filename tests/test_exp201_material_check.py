"""#201：課題の材料の切り出しの確かめ（tools/exp201/material_check.py）の試験。

GitHub の答えの形は、実物（研究のリポジトリのコメントの REST と GraphQL の userContentEdits、2026-12-21 に取った）の鍵と同じ：
REST のコメント {id, node_id, created_at, updated_at, issue_url, body}、Issue {number, created_at}、
GraphQL {data: {node: {createdAt, userContentEdits: {totalCount, nodes: [{editedAt, deletedAt, diff}]}}}}（新しい順）。
"""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tools", "exp201"))
import material_check as MC  # noqa: E402

R1, R2 = "o/ccd-two-phase", "o/ai-research-harness"
CUT = "2026-12-21T13:15:13Z"
OLD = "版 1：方式の行\n細かい行\n"
NEW = "版 1：方式の行\n細かい行\n訂正：サブセルの求積の細分（7929814876）\n"


def comment(cid, num, body, created, updated=None, repo=R1):
    return {"id": int(cid), "node_id": f"IC_{cid}", "created_at": created, "updated_at": updated or created,
            "issue_url": f"https://api.github.com/repos/{repo}/issues/{num}", "body": body}


def edits(*versions):
    """versions：(editedAt, diff) を古い順に。答えは新しい順（実物の並び）。"""
    nodes = [{"editedAt": t, "deletedAt": None, "diff": b} for t, b in reversed(versions)]
    return {"data": {"node": {"createdAt": versions[0][0] if versions else None,
                              "userContentEdits": {"totalCount": len(nodes), "nodes": nodes}}}}


class World:
    """偽の gh の答え（引数の並び → JSON、None は 404）。呼びを記録する。"""

    def __init__(self):
        self.comments, self.issues, self.gql, self.calls, self.fail = {}, {}, {}, [], set()

    def __call__(self, args):
        self.calls.append(args)
        if args[1] == "graphql":
            nid = args[-1].split("=", 1)[1]
            if nid in self.fail:
                raise MC.Bad("gh が失敗した")
            return self.gql.get(nid)
        path = args[1]
        parts = path.split("/")
        repo = parts[1] + "/" + parts[2]
        if parts[3] == "issues" and parts[4] == "comments":
            if parts[5] in self.fail:
                raise MC.Bad("gh が失敗した")
            return self.comments.get((repo, parts[5]))
        return self.issues.get((repo, parts[4]))


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="arh-mat-")
        self.addCleanup(shutil.rmtree, self.d)
        self.w = World()
        self.w.comments[(R1, "7913236285")] = comment("7913236285", 145, NEW, "2026-12-21T13:15:13Z", "2026-12-21T23:10:28Z")
        self.w.gql["IC_7913236285"] = edits(("2026-12-21T13:15:13Z", OLD), ("2026-12-21T13:44:27Z", NEW))
        self.w.comments[(R1, "7929814876")] = comment("7929814876", 145, "訂正", "2026-12-21T22:00:00Z")
        self.w.comments[(R1, "7909961038")] = comment("7909961038", 482, "前", "2026-12-20T10:00:00Z")
        self.w.issues[(R1, "145")] = {"number": 145, "created_at": "2026-11-01T00:00:00Z"}
        self.w.issues[(R1, "482")] = {"number": 482, "created_at": "2026-11-20T00:00:00Z"}
        self.w.issues[(R1, "999")] = {"number": 999, "created_at": "2026-12-22T00:00:00Z"}

    def put(self, rel, text, raw=None):
        p = os.path.join(self.d, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(raw if raw is not None else text.encode("utf-8"))
        return p

    def run_check(self, forbid=(), cut=CUT):
        return MC.check(self.d, MC.when(cut), MC.GitHub((R1, R2), call=self.w), list(forbid))

    def outcome(self, lines, rel):
        hit = [ln for ln in lines if f"：{rel}" in ln]
        self.assertEqual(len(hit), 1, lines)
        return hit[0]


class VersionTests(Base):
    def test_src_copy_of_the_version_at_cutoff_is_ok(self):
        self.put("task.md", "頼み")
        self.put("src/ccd-two-phase_145_7913236285.md", OLD + "\n\n")
        lines, bad, _ = self.run_check()
        self.assertEqual(bad, 0, lines)

    def test_src_copy_of_the_current_edited_body_is_refused(self):
        self.put("src/ccd-two-phase_145_7913236285.md", NEW)
        lines, bad, _ = self.run_check()
        ln = self.outcome(lines, "src/ccd-two-phase_145_7913236285.md")
        self.assertIn("写しが切り出しの時刻の版と違う", ln)
        self.assertIn("後のコメントの ID を参照（7929814876）", ln)
        self.assertEqual(bad, 1)

    def test_cutoff_between_versions_picks_the_newest_not_after(self):
        self.put("src/ccd-two-phase_145_7913236285.md", NEW.replace("（7929814876）", ""))
        self.w.gql["IC_7913236285"] = edits(("2026-12-21T13:15:13Z", OLD),
                                            ("2026-12-21T13:44:27Z", NEW.replace("（7929814876）", "")),
                                            ("2026-12-21T23:10:28Z", NEW))
        _, bad, _ = self.run_check(cut="2026-12-21T14:00:00Z")
        self.assertEqual(bad, 0)
        _, bad, _ = self.run_check(cut="2026-12-21T13:20:00Z")
        self.assertEqual(bad, 1)

    def test_excerpt_outside_src(self):
        self.put("claim/ccd-two-phase_145_7913236285.md", "版 1：方式の行\n\n")
        _, bad, _ = self.run_check()
        self.assertEqual(bad, 0)
        self.put("claim/ccd-two-phase_145_7913236285.md", "版 1：方式の行\n訂正：サブセルの求積の細分\n")
        lines, bad, _ = self.run_check()
        self.assertIn("抜き出しの行が切り出しの時刻の版に無い（2 行）", lines[0])

    def test_unreadable_history(self):
        self.put("src/ccd-two-phase_145_7913236285.md", OLD)
        cases = {
            "消されている": edits(("2026-12-21T13:15:13Z", OLD), ("2026-12-21T13:44:27Z", NEW)),
            "版が編集の履歴に無い": edits(("2026-12-21T13:44:27Z", NEW)),
            "100 を超える": edits(("2026-12-21T13:15:13Z", OLD)),
            "形が違う": {"data": {"node": None}},
        }
        cases["消されている"]["data"]["node"]["userContentEdits"]["nodes"][-1]["deletedAt"] = "2026-12-21T20:00:00Z"
        cases["100 を超える"]["data"]["node"]["userContentEdits"]["totalCount"] = 101
        for want, g in cases.items():
            with self.subTest(want=want):
                self.w.gql["IC_7913236285"] = g
                self.w.calls.clear()
                lines, bad, _ = self.run_check()
                self.assertEqual(bad, 1)
                self.assertIn("読めない", lines[0])
                self.assertIn(want, lines[0])

    def test_never_edited_but_updated_later_uses_body(self):
        self.w.gql["IC_7913236285"] = {"data": {"node": {"createdAt": CUT, "userContentEdits": {"totalCount": 0, "nodes": []}}}}
        self.w.comments[(R1, "7913236285")]["body"] = OLD
        self.put("src/ccd-two-phase_145_7913236285.md", OLD)
        _, bad, _ = self.run_check()
        self.assertEqual(bad, 0)

    def test_unedited_comment_needs_no_history(self):
        self.put("src/ccd-two-phase_482_7909961038.md", "前\n")
        _, bad, _ = self.run_check()
        self.assertEqual(bad, 0)
        self.assertFalse(any(c[1] == "graphql" for c in self.w.calls))


class NameAndRefTests(Base):
    def test_named_file_defects(self):
        self.put("src/ccd-two-phase_482_7913236285.md", OLD)          # 番号が違う
        self.put("src/ccd-two-phase_145_7929814876.md", "訂正")        # 後に作られた
        self.put("src/ccd-two-phase_145_1111111111.md", "x")          # 無い
        self.put("src/other_145_7913236285.md", OLD)                   # 知らないリポジトリ
        lines, bad, _ = self.run_check()
        self.assertEqual(bad, 4)
        self.assertIn("#482 の物でない", self.outcome(lines, "src/ccd-two-phase_482_7913236285.md"))
        self.assertIn("後に作られた", self.outcome(lines, "src/ccd-two-phase_145_7929814876.md"))
        self.assertIn("名のコメントが無い", self.outcome(lines, "src/ccd-two-phase_145_1111111111.md"))
        self.assertIn("--repo に無い", self.outcome(lines, "src/other_145_7913236285.md"))

    def test_references_in_text(self):
        self.put("task.md", "7909961038 と 7929814876 と 1234567890 と #145・#999・#7・x#482・&#145; と abc7929814876")
        lines, bad, other = self.run_check()
        ln = self.outcome(lines, "task.md")
        self.assertIn("後のコメントの ID を参照（7929814876）", ln)
        self.assertNotIn("7909961038", ln)
        self.assertIn("o/ccd-two-phase#999 が切り出しの時刻より後に作られた", ln)
        self.assertIn("o/ccd-two-phase#7 が無い", ln)
        self.assertIn("照らせないリポジトリの #482 を参照", ln)            # x#482：x は照らし元に無い
        self.assertNotIn("o/ccd-two-phase#482", ln)
        self.assertNotIn("#145", ln)
        self.assertEqual(other, 1)                                      # 1234567890
        self.assertEqual(bad, 1)

    def test_later_references_in_every_form(self):
        """C 7930936015：後のコメント・Issue を、API・URL・repo#番号の形で書いても見落とさない（既知の答えの行）。"""
        forms = {
            "a.md": "gh api repos/o/ccd-two-phase/issues/comments/7929814876 を読む",
            "b.md": "https://github.com/o/ccd-two-phase/issues/145#issuecomment-7929814876",
            "c.md": "ccd-two-phase#999 を見よ",
            "d.md": "o/ccd-two-phase#999 を見よ",
            "e.md": "https://github.com/o/ccd-two-phase/issues/999",
            "f.md": "https://github.com/o/ccd-two-phase/pull/999",
            "g.md": "gh api repos/o/ccd-two-phase/pulls/999",
            "h.md": "other#3 と https://github.com/x/other/issues/4 と x/other#5",
            "i.md": "gh api repos/o/ccd-two-phase/issues/comments/7777777 を読む",
        }
        for n, t in forms.items():
            self.put(f"problem/{n}", t)
        lines, bad, _ = self.run_check()
        self.assertEqual(bad, len(forms), lines)
        for n in "ab":
            self.assertIn("後のコメントの ID を参照（7929814876）", self.outcome(lines, f"problem/{n}.md"))
        for n in "cdefg":
            self.assertIn("o/ccd-two-phase#999 が切り出しの時刻より後に作られた", self.outcome(lines, f"problem/{n}.md"))
        ln = self.outcome(lines, "problem/h.md")
        self.assertIn("照らせないリポジトリの #3", ln)
        self.assertIn("照らせないリポジトリの #4", ln)
        self.assertIn("照らせないリポジトリの #5", ln)
        self.assertIn("参照したコメント 7777777 が照らし元のリポジトリに無い", self.outcome(lines, "problem/i.md"))

    def test_earlier_references_in_every_form_pass(self):
        self.put("problem/q.md", "gh api repos/o/ccd-two-phase/issues/comments/7909961038・issuecomment-7909961038・"
                                 "ccd-two-phase#482・o/ccd-two-phase#145・https://github.com/o/ccd-two-phase/issues/482・"
                                 "repos/o/ccd-two-phase/pulls/145")
        lines, bad, _ = self.run_check()
        self.assertEqual(bad, 0, lines)

    def test_malformed_comment_answer_is_unreadable(self):
        self.w.comments[(R1, "7909961038")] = ["not", "a", "comment"]
        self.put("problem/q.md", "7909961038 を読む")
        lines, bad, _ = self.run_check()
        self.assertEqual(bad, 1)
        self.assertIn("答えの形が違う", lines[0])

    def test_github_failure_is_unreadable(self):
        self.w.fail.add("7909961038")
        self.put("problem/q.md", "7909961038 を読む")
        lines, bad, _ = self.run_check()
        self.assertEqual(bad, 1)
        self.assertIn("読めない", lines[0])

    def test_cache_one_call_per_object(self):
        self.put("problem/a.md", "7909961038 #145")
        self.put("problem/b.md", "7909961038 #145")
        self.run_check()
        self.assertEqual(sum(1 for c in self.w.calls if "7909961038" in c[1]), 1)
        self.assertEqual(sum(1 for c in self.w.calls if c[1].endswith("/issues/145")), 1)


class LayoutAndWordsTests(Base):
    def test_layout(self):
        self.put("task.md", "x")
        self.put("code/a.py", "x")
        self.put("notes.md", "x")
        self.put("def/bin.dat", "", raw=b"\xff\xfe\x00")
        os.symlink(os.path.join(self.d, "task.md"), os.path.join(self.d, "def", "link.md"))
        os.symlink(os.path.join(self.d, "def"), os.path.join(self.d, "problem"))
        with mock.patch.object(MC, "MAX_FILE", 3):
            self.put("claim/big.md", "1234")
            lines, bad, _ = self.run_check()
        text = "\n".join(lines)
        for want in ("code：一番上に置けない", "notes.md：一番上に置けない", "def/bin.dat：UTF-8 の文でない",
                     "def/link.md：リンクか通常でない物", "problem：リンク", "claim/big.md：大きすぎる"):
            self.assertIn(want, text)
        self.assertEqual(bad, 6)

    def test_answer_words_report_only_place(self):
        self.put("def/a.md", "一行目\n二行目にサブセルの求積が在る\n三 四\nＳＵＢＣＥＬＬ\n")
        lines, bad, _ = self.run_check(forbid=["サブセルの求積", "subcell", " "])
        ln = self.outcome(lines, "def/a.md")
        self.assertIn("答えの語の一覧に当たる（2・4 行）", ln)
        self.assertNotIn("サブセル", ln)
        self.assertNotIn("subcell", ln.casefold())
        self.assertEqual(bad, 1)


class CliTests(Base):
    def cli(self, *args):
        o, e = io.StringIO(), io.StringIO()
        with redirect_stdout(o), redirect_stderr(e), mock.patch.object(MC, "gh_json", self.w):
            rc = MC.main(list(args))
        return rc, o.getvalue(), e.getvalue()

    def test_rc(self):
        self.put("task.md", "頼み")
        fb = os.path.join(tempfile.mkdtemp(prefix="arh-mat-fb-"), "f.txt")
        self.addCleanup(shutil.rmtree, os.path.dirname(fb))
        with open(fb, "w", encoding="utf-8") as f:
            f.write("答え\n")
        rc, out, _ = self.cli(self.d, "--cutoff", CUT, "--forbid", fb, "--repo", R1)
        self.assertEqual(rc, 0, out)
        self.assertIn("答えの語 1 語で照らした", out)
        self.put("task.md", "答え")
        self.assertEqual(self.cli(self.d, "--cutoff", CUT, "--forbid", fb, "--repo", R1)[0], 1)
        self.assertEqual(self.cli(self.d, "--cutoff", "2026-12-21T13:15:13")[0], 2)        # 時差なし
        self.assertEqual(self.cli(self.d, "--cutoff", "x")[0], 2)
        self.assertEqual(self.cli(os.path.join(self.d, "none"), "--cutoff", CUT)[0], 2)
        with open(fb, "w", encoding="utf-8") as f:
            f.write("\n \n")
        self.assertEqual(self.cli(self.d, "--cutoff", CUT, "--forbid", fb)[0], 2)


class GhJsonTests(unittest.TestCase):
    """gh_json：偽の gh（PATH は偽の場所だけ。本物の gh は届かない）。"""

    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="arh-mat-gh-")
        self.addCleanup(shutil.rmtree, self.d)
        gh = os.path.join(self.d, "gh")
        with open(gh, "w", encoding="utf-8") as f:
            f.write(f"""#!{sys.executable}
import sys
p = sys.argv[2]
if p.endswith("/404"):
    print("gh: Not Found (HTTP 404)", file=sys.stderr); sys.exit(1)
if p.endswith("/500"):
    print("gh: Server Error (HTTP 500)", file=sys.stderr); sys.exit(1)
if p.endswith("/junk"):
    print("not json"); sys.exit(0)
print('{{"created_at": "2026-12-20T00:00:00Z"}}')
""")
        os.chmod(gh, 0o755)
        self.env = {"PATH": self.d, "GH_TOKEN": "", "GH_CONFIG_DIR": os.path.join(self.d, "nocfg")}

    def test_shapes(self):
        self.assertEqual(shutil.which("gh", path=self.env["PATH"]), os.path.join(self.d, "gh"))
        with mock.patch.dict(os.environ, self.env):
            self.assertEqual(MC.gh_json(["api", "x/1"]), {"created_at": "2026-12-20T00:00:00Z"})
            self.assertIsNone(MC.gh_json(["api", "x/404"]))
            with self.assertRaises(MC.Bad):
                MC.gh_json(["api", "x/500"])
            with self.assertRaises(MC.Bad):
                MC.gh_json(["api", "x/junk"])


if __name__ == "__main__":
    unittest.main()
