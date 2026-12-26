"""tools/ops/verdict.py の CI の入口と、CI だけの規則（完全な SHA・編集・守る場所）の試験。GitHub に届かない偽物の http。"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import old_team  # noqa: E402,F401  前の役の文字の試験
import importlib.util
import json
import os
import tempfile
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("verdict", os.path.join(HERE, "..", "tools", "ops", "verdict.py"))
vd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vd)
HEAD = "635dcff" + "a" * 33
API = "https://api.example.invalid"


def c(who, body, t, assoc="OWNER", updated=None):
    return {"body": f"【{who} 品質保証】{body}", "created_at": t, "updated_at": updated or t, "author_association": assoc}


FULL_OK = [c("C", f"head `{HEAD}`：**判定：OK**", "2026-12-02T10:00:00Z"),
           c("E", f"head `{HEAD}`：判定：OK", "2026-12-02T10:01:00Z")]


class FakeGitHub:
    def __init__(self, comments, head=HEAD, state="open", files=("arh/x.py",), base="ci-trial", page=None, files_page=None):
        self.comments, self.head, self.state, self.files, self.base, self.page = list(comments), head, state, files, base, page
        self.posts, self.gets, self.files_page = [], [], files_page

    def __call__(self, method, url, token, body=None):
        assert token == "tok"
        if method == "POST":
            self.posts.append((url, body))
            return {}, {}
        self.gets.append(url)
        if url.endswith("/pulls/7"):
            return {"state": self.state, "head": {"sha": self.head}, "base": {"ref": self.base}, "labels": []}, {}
        if "/issues/7/comments" in url:
            if self.page and "page=2" not in url:                 # 2 ページに分ける（Link の rel="next" をたどるか）
                return self.comments[:self.page], {"Link": f'<{API}/repos/o/r/issues/7/comments?per_page=100&page=2>; rel="next"'}
            return (self.comments[self.page:] if self.page else self.comments), {}
        if "/pulls/7/files" in url:
            fs = [dict(f) if isinstance(f, dict) else {"filename": f} for f in self.files]
            if self.files_page and "page=2" not in url:          # 変更のファイルの一覧も 2 ページに分ける（E の #140 の試験の穴）
                return fs[:self.files_page], {"Link": f'<{API}/repos/o/r/pulls/7/files?per_page=100&page=2>; rel="next"'}
            return (fs[self.files_page:] if self.files_page else fs), {}
        raise AssertionError(url)


class CiTests(unittest.TestCase):
    def run_ci(self, event, gh, **extra):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "event.json")
            with open(p, "w") as f:
                json.dump(event, f)
            env = {"GITHUB_EVENT_PATH": p, "GITHUB_REPOSITORY": "o/r", "GH_TOKEN": "tok", "GITHUB_API_URL": API, **extra}
            return vd.ci(env, http=gh)

    def test_protected_change_on_the_second_files_page_needs_e(self):
        # 2 ページ目の .github/ の変更でも、E を足す（1 ページだけ読むと漏れる）。1 ページ目は C の場所だけ
        files = tuple(f"basilisk_cupy/f{i}.py" for i in range(100)) + (".github/workflows/x.yml",)
        gh = FakeGitHub(FULL_OK[:1], files=files, files_page=100)
        self.run_ci({"pull_request": {"number": 7}}, gh)
        concl, summary = self.check(gh)
        self.assertEqual(concl, "failure")
        self.assertIn("E：判定のコメント", summary)
        gh2 = FakeGitHub(FULL_OK[:1], files=files[:100], files_page=50)       # C の場所だけなら C だけで通る
        self.run_ci({"pull_request": {"number": 7}}, gh2)
        self.assertEqual(self.check(gh2)[0], "success")

    def test_rename_out_of_a_protected_place_in_ci(self):
        gh = FakeGitHub(FULL_OK[:1], files=({"filename": "design/x.yml", "previous_filename": ".github/workflows/v.yml"},))
        self.run_ci({"pull_request": {"number": 7}}, gh)
        concl, summary = self.check(gh)
        self.assertEqual(concl, "failure")
        self.assertIn("E：判定のコメント", summary)

    def test_env_can_only_add(self):
        gh = FakeGitHub(FULL_OK[:1], files=("basilisk_cupy/x.py",))
        self.run_ci({"pull_request": {"number": 7}}, gh, ARH_VERDICT_REVIEWERS="E")
        self.assertEqual(self.check(gh)[0], "failure")                        # 環境の変数で E を足した

    def check(self, gh):
        self.assertEqual(len(gh.posts), 1, gh.posts)
        url, body = gh.posts[0]
        self.assertTrue(url.endswith("/repos/o/r/check-runs"))
        self.assertEqual((body["name"], body["head_sha"], body["status"]), ("arh-verdict", gh.head, "completed"))
        return body["conclusion"], body["output"]["summary"]

    def test_full_sha_ok_succeeds_on_the_current_head(self):
        gh = FakeGitHub(FULL_OK)
        self.assertEqual(self.run_ci({"pull_request": {"number": 7, "head": {"sha": "0" * 40}}}, gh), 0)
        self.assertEqual(self.check(gh)[0], "success")          # 出来事の中の古い head でなく、今の head に付ける

    def test_short_hash_ok_fails_in_ci(self):
        # 以後、判定の文には完全な SHA を書く（B その 34 の 4）。7 字の OK は CI では足りない
        gh = FakeGitHub([c("C", "head `635dcff`：判定：OK", "t1"), FULL_OK[1]])
        self.run_ci({"pull_request": {"number": 7}}, gh)
        concl, summary = self.check(gh)
        self.assertEqual(concl, "failure")
        self.assertIn("完全な SHA", summary)

    def test_new_push_needs_new_ok(self):
        gh = FakeGitHub(FULL_OK, head="9f00aa1" + "c" * 33)
        self.run_ci({"pull_request": {"number": 7}}, gh)
        self.assertEqual(self.check(gh)[0], "failure")

    def test_comment_events_on_pr_reevaluate_and_issue_comments_do_nothing(self):
        gh = FakeGitHub(FULL_OK)
        self.run_ci({"issue": {"number": 7, "pull_request": {"url": "x"}}, "action": "edited"}, gh)
        self.assertEqual(self.check(gh)[0], "success")
        gh2 = FakeGitHub(FULL_OK)
        self.assertEqual(self.run_ci({"issue": {"number": 7}}, gh2), 0)
        self.assertEqual((gh2.posts, gh2.gets), ([], []))

    def test_edited_latest_verdict_fails_and_older_ok_does_not_stand(self):
        # B その 34 の 4 (b)：編集された判定のコメントは数えない。前の OK が生きる形にもしない（読めない＝OK でない）
        later = c("C", f"head `{HEAD}`：判定：OK", "2026-12-02T11:00:00Z", updated="2026-12-02T11:05:00Z")
        gh = FakeGitHub(FULL_OK + [later])
        self.run_ci({"pull_request": {"number": 7}}, gh)
        concl, summary = self.check(gh)
        self.assertEqual(concl, "failure")
        self.assertIn("編集", summary)

    def test_deleted_latest_ng_lets_the_previous_ok_decide(self):
        # 削除の後は、残るコメントで評価し直す（消えた要修正は数えない）
        gh = FakeGitHub(FULL_OK)
        self.run_ci({"issue": {"number": 7, "pull_request": {}}, "action": "deleted"}, gh)
        self.assertEqual(self.check(gh)[0], "success")

    def test_latest_ng_fails(self):
        gh = FakeGitHub(FULL_OK + [c("E", f"head `{HEAD}`：**判定：要修正**", "2026-12-02T12:00:00Z")])
        self.run_ci({"pull_request": {"number": 7}}, gh)
        self.assertEqual(self.check(gh)[0], "failure")

    def test_closed_pr_posts_nothing(self):
        gh = FakeGitHub(FULL_OK, state="closed")
        self.assertEqual(self.run_ci({"pull_request": {"number": 7}}, gh), 0)
        self.assertEqual(gh.posts, [])

    def test_follows_pagination(self):
        gh = FakeGitHub([c("E", f"head `{HEAD}`：判定：要修正", "2026-12-02T09:00:00Z")] + FULL_OK, page=1)
        self.run_ci({"pull_request": {"number": 7}}, gh)
        self.assertEqual(self.check(gh)[0], "success")             # 2 ページ目の OK まで読んだ
        self.assertTrue(any("page=2" in u for u in gh.gets))

    def test_base_is_not_required_to_be_main_in_ci(self):
        # 試しの枝（ci-trial）への PR も評価する。保護は枝ごとに掛けるので、CI は base を見ない
        gh = FakeGitHub(FULL_OK, base="ci-trial")
        self.run_ci({"pull_request": {"number": 7}}, gh)
        self.assertEqual(self.check(gh)[0], "success")

    def test_api_failure_posts_no_success(self):
        def broken(method, url, token, body=None):
            if method == "POST":
                raise AssertionError("書いた")
            raise vd.urllib.error.URLError("down")
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "e.json")
            with open(p, "w") as f:
                json.dump({"pull_request": {"number": 7}}, f)
            env = {"GITHUB_EVENT_PATH": p, "GITHUB_REPOSITORY": "o/r", "GH_TOKEN": "tok"}
            with unittest.mock.patch.dict(os.environ, env, clear=False), \
                    unittest.mock.patch.object(vd, "_http", broken):
                self.assertEqual(vd.main(["ci"]), 1)


class RequiredTests(unittest.TestCase):
    """変えたファイルの場所から要る監修を決める（ユーザーの確認その 42 の 4）。"""

    def test_path_table(self):
        cases = {
            ("basilisk_cupy/time/rk.py",): ["C"],
            ("design/482_x.md",): ["C"], ("design/checks/a.py",): ["C"], ("docs/checks/268_h2.py",): ["C"],
            ("tools/derive_face_ccd.py",): ["C"],
            (".github/workflows/verdict.yml",): ["E"], ("tools/ops/merge_check.py",): ["E"], ("tests/test_vof.py",): ["E"],
            ("docs/notes/170_x.md",): ["C", "E"], ("docs/figures/a.png",): ["C", "E"],
            ("docs/operations.md",): ["C|E"], ("README.md",): ["C|E"], ("docs/development.md",): ["C|E"],
            ("prototypes/g1/run.py",): ["C", "E"], ("cases/x.py",): ["C", "E"], ("arh/deploy.py",): ["C", "E"],
            ("requirements/a.md",): ["C", "E"], ("docs/requirements.md",): ["C", "E"],
            ("basilisk_cupy/x.py", "tests/test_x.py"): ["C", "E"],
            ("docs/operations.md", "design/x.md"): ["C", "C|E"],
            ("docs/operations.md", "basilisk_cupy/a.py", "tests/b.py"): ["C", "E"],   # 両方が要れば、どちらかの枠は消える
        }
        for files, want in cases.items():
            with self.subTest(files=files):
                self.assertEqual(vd.required(list(files)), want)
        self.assertEqual(vd.required(None), ["C", "E"])                       # 分からない時は両方
        self.assertEqual(vd.required([]), ["C", "E"])

    def test_labels_body_env_only_add(self):
        pr = {"labels": [{"name": "needs:e"}, {"name": "owner:c"}], "body": "説明\n要る監修：C・E\n"}
        self.assertEqual(vd.extra_from(pr, {"ARH_VERDICT_REVIEWERS": "C"}), ("E", "C", "E", "C"))
        self.assertEqual(vd.required(["design/x.md"], vd.extra_from({"labels": [{"name": "needs:e"}]})), ["C", "E"])
        self.assertEqual(vd.required(["basilisk_cupy/x.py", "tests/y.py"], ("C",)), ["C", "E"])   # 減らせない

    def test_either_slot(self):
        pr = {"state": "open", "head": {"sha": HEAD}, "base": {"ref": "main"}, "labels": []}
        for oks, want in (([FULL_OK[0]], True), ([FULL_OK[1]], True), ([], False)):
            with self.subTest(n=len(oks)):
                ok, lines = vd.judge(pr, oks, files=["docs/operations.md"], min_len=40)
                self.assertEqual(ok, want, lines)
                self.assertIn("要る監修：C か E（どちらか 1 人）", lines)

    def test_either_slot_refuses_when_the_other_says_fix(self):
        # E の #144 の重要 2：「C か E」の枠は、もう一方の最新の判定が要修正なら通さない
        pr = {"state": "open", "head": {"sha": HEAD}, "base": {"ref": "main"}, "labels": []}
        fix = c("E", f"head `{HEAD}`：**判定：要修正**", "2026-12-02T12:00:00Z")
        ok, lines = vd.judge(pr, [FULL_OK[0], fix], files=["docs/operations.md"], min_len=40)
        self.assertFalse(ok, lines)
        old = c("E", "head `" + "9" * 40 + "`：判定：OK", "2026-12-02T12:00:00Z")     # 古い head への OK も通さない
        self.assertFalse(vd.judge(pr, [FULL_OK[0], old], files=["docs/operations.md"], min_len=40)[0])
        self.assertTrue(vd.judge(pr, [FULL_OK[0]], files=["docs/operations.md"], min_len=40)[0])   # 判定の無い担当は数えない

    def test_renamed_files_count_the_old_place(self):
        # E の #144 の重要 1：.github/ のファイルを design/ へ移しても、E が要る
        entries = [{"filename": "design/x.yml", "previous_filename": ".github/workflows/verdict.yml", "status": "renamed"}]
        self.assertEqual(vd.changed_paths(entries), ["design/x.yml", ".github/workflows/verdict.yml"])
        self.assertEqual(vd.required(vd.changed_paths(entries)), ["C", "E"])

    def test_missing_e_on_protected_change_fails(self):
        pr = {"state": "open", "head": {"sha": HEAD}, "base": {"ref": "main"}, "labels": []}
        ok, lines = vd.judge(pr, FULL_OK[:1], files=[".github/workflows/verdict.yml", "design/x.md"], min_len=40)
        self.assertFalse(ok)
        self.assertIn("E：判定のコメント（持ち主・協力者の書いた物）が無い", lines)


class HeadShapeTests(unittest.TestCase):
    def test_short_or_upper_head_is_refused(self):
        for h in ("635dcff", HEAD.upper(), HEAD + "0", ""):
            with self.subTest(head=h):
                pr = {"state": "open", "head": {"sha": h}, "base": {"ref": "main"}, "labels": []}
                ok, lines = vd.judge(pr, [c("C", f"{h} 判定：OK", "t1"), c("E", f"{h} 判定：OK", "t2")], min_len=7)
                self.assertFalse(ok)
                self.assertIn("head の完全な SHA が読めない", lines)


class WorkflowTextTests(unittest.TestCase):
    """verdict.yml の守り（PR のコードを取らない・既定の枝の定義・最小の権限）を文で固定する。"""

    def setUp(self):
        with open(os.path.join(HERE, "..", ".github", "workflows", "verdict.yml")) as f:
            self.t = f.read()

    def test_events_and_no_pr_code(self):
        self.assertIn("pull_request_target:", self.t)
        self.assertIn("types: [created, edited, deleted]", self.t)
        self.assertNotIn("\n  pull_request:", self.t)                     # PR の定義で走る出来事を使わない
        self.assertNotIn("ref:", self.t)                                   # checkout は既定の枝（PR の head を取らない）
        self.assertNotIn("github.event.pull_request.head", self.t)
        self.assertIn("sparse-checkout: |\n            /tools/ops/verdict.py\n            /tools/ops/roles.py\n            /profiles/basilisk-cupy/project.toml\n", self.t)

    def test_minimal_permissions(self):
        block = self.t.split("permissions:", 1)[1].split("concurrency:", 1)[0]
        perms = {l.split(":")[0].strip(): l.split(":")[1].strip() for l in block.strip().splitlines()}
        self.assertEqual(perms, {"contents": "read", "checks": "write", "issues": "read", "pull-requests": "read"})

    def test_actions_pinned_by_full_sha(self):
        import re
        for u in re.findall(r"uses:\s*(\S+)", self.t):
            self.assertRegex(u, r"@[0-9a-f]{40}$")


if __name__ == "__main__":
    unittest.main()
