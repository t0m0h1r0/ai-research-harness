"""tools/ops/release_check.py（承認済みのリリースの検証：#1 B 7528598112 の S3、F の決め直し）の試験。
GitHub の API と git ls-remote は偽（届かない）。"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import old_team  # noqa: E402,F401  前の役の文字の試験
import base64
import importlib.util
import io
import os
import subprocess
import unittest
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("release_check", os.path.join(HERE, "..", "tools", "ops", "release_check.py"))
RC = importlib.util.module_from_spec(spec)
spec.loader.exec_module(RC)
C1 = "b558bff" + "1" * 33
C2 = "aaaaaaa" + "2" * 33
REL = {"tag_name": "v0.6.0", "draft": False, "prerelease": False, "published_at": "2026-12-10T12:00:00Z"}


def f_ok(tag, sha, t="2026-12-10T12:05:00Z", assoc="OWNER", cid=11, edited=None):
    d = {"id": cid, "body": f"【F 研究執行】**{tag} のリリースの承認。** 行：v0.6。タグ `{tag}` を `{sha}` に打ち、…\n本文",
         "author_association": assoc, "created_at": t, "updated_at": edited or t}
    return d


class Fake:
    def __init__(self, rel=REL, comments=None, refs=None, ls_code=0):
        self.rel, self.comments = rel, comments if comments is not None else [f_ok("v0.6.0", C1)]
        self.refs = refs if refs is not None else {"refs/tags/v0.6.0": C1}
        self.ls_code, self.paths = ls_code, []

    def get(self, path):
        self.paths.append(path)
        if "/releases/" in path:
            if self.rel is None:
                raise urllib.error.HTTPError(path, 404, "Not Found", {}, None)
            return self.rel
        return self.comments

    def run(self, argv, **kw):
        assert argv[:2] == ["git", "ls-remote"] and "GH_TOKEN" not in (kw.get("env") or {})
        out = "".join(f"{sha}\t{ref}\n" for ref, sha in self.refs.items())
        return subprocess.CompletedProcess(argv, self.ls_code, out, "")


def run_main(fake, *args):
    out = io.StringIO()
    code = RC.main(list(args), get=fake.get, run=fake.run, out=out)
    return code, out.getvalue()


class ReleaseCheckTests(unittest.TestCase):
    def test_latest_release_with_its_approval(self):
        f = Fake()
        code, out = run_main(f)
        self.assertEqual(code, 0, out)
        self.assertIn("== 流す版：v0.6.0（b558bff）、承認：#1 のコメント 11", out)
        self.assertEqual(out.strip().splitlines()[-1], C1)                       # 最後の行は commit の 40 桁だけ
        self.assertIn("releases/latest", f.paths[0])
        self.assertIn("since=2026-12-08T12:00:00Z", f.paths[1])                 # 出した時刻の 2 日前から読む

    def test_annotated_tag_uses_the_peeled_commit(self):
        f = Fake(refs={"refs/tags/v0.6.0": "f" * 40, "refs/tags/v0.6.0^{}": C1})
        self.assertEqual(run_main(f)[0], 0)

    def test_stops(self):
        cases = {
            "リリースが無い": Fake(rel=None),
            "下書き": Fake(rel=dict(REL, draft=True)),
            "試しのリリース": Fake(rel=dict(REL, prerelease=True)),
            "タグの形が違う": Fake(rel=dict(REL, tag_name="main")),
            "タグが無い": Fake(refs={}),
            "ls-remote の失敗": Fake(ls_code=128),
            "承認が無い": Fake(comments=[]),
            "1 行目の形が違う": Fake(comments=[dict(f_ok("v0.6.0", C1), body=f"【F 研究執行】承認します v0.6.0 {C1}")]),
            "承認の語が 2 行目": Fake(comments=[dict(f_ok("v0.6.0", C1), body=f"【F 研究執行】メモ\n**v0.6.0 のリリースの承認。** {C1}")]),
            "書き手が持ち主でない": Fake(comments=[f_ok("v0.6.0", C1, assoc="NONE")]),
            "編集された": Fake(comments=[f_ok("v0.6.0", C1, edited="2026-12-10T13:00:00Z")]),
            "タグを動かした（承認と違う commit）": Fake(refs={"refs/tags/v0.6.0": C2}),
            "承認が 2 つで commit が違う": Fake(comments=[f_ok("v0.6.0", C1), f_ok("v0.6.0", C2, t="2026-12-10T14:00:00Z", cid=12)]),
            "別のタグの承認だけ": Fake(comments=[f_ok("v0.5.0", C1)]),
            "古い承認が違う commit（新しい方は合う）": Fake(comments=[f_ok("v0.6.0", C2, t="2026-12-10T11:00:00Z", cid=10),
                                                               f_ok("v0.6.0", C1)]),
        }
        for name, f in cases.items():
            with self.subTest(name):
                code, out = run_main(f)
                self.assertEqual(code, 1, out)
                self.assertIn("=== RELEASE STOP：", out)
                self.assertNotIn("== 流す版", out)

    def test_named_tag(self):
        f = Fake(rel=dict(REL, tag_name="v0.5.0"), comments=[f_ok("v0.5.0", C1)], refs={"refs/tags/v0.5.0": C1})
        code, out = run_main(f, "--tag", "v0.5.0")
        self.assertEqual(code, 0, out)
        self.assertIn("releases/tags/v0.5.0", f.paths[0])
        f = Fake(rel=dict(REL, tag_name="v0.5.0"))
        self.assertEqual(run_main(f, "--tag", "v0.6.0")[0], 1)                  # 頼んだタグと違うリリース

    def test_unreadable_api_stops(self):
        class Boom(Fake):
            def get(self, path):
                raise urllib.error.URLError("届かない")
        code, out = run_main(Boom())
        self.assertEqual(code, 1)
        self.assertIn("読めない（URLError）", out)


if __name__ == "__main__":
    unittest.main()


class VersionTagTests(unittest.TestCase):
    """#328：v0.8.3 から、タグの commit の arh/__init__.py の字がタグと同じでなければ止まる。"""
    def fake(self, text):
        class F(Fake):
            def get(self, path):
                if "/contents/" in path:
                    assert path.endswith("arh/__init__.py?ref=" + C1)
                    return {"content": base64.encodebytes(text.encode()).decode()}
                return super().get(path)
        return F(rel=dict(REL, tag_name="v0.8.3"), comments=[f_ok("v0.8.3", C1)], refs={"refs/tags/v0.8.3": C1})

    def test_same(self):
        code, out = run_main(self.fake('"""x"""\n__version__ = "0.8.3"\n'))
        self.assertEqual(code, 0, out)

    def test_different_or_missing(self):
        for text in ('__version__ = "0.0.1"\n', "x = 1\n"):
            code, out = run_main(self.fake(text))
            self.assertEqual(code, 1, out)
            self.assertIn("版の字とタグが違う", out)

    def test_the_tree_has_one_version_string_and_the_readme_none(self):
        root = os.path.dirname(HERE)
        with open(os.path.join(root, "arh", "__init__.py"), encoding="utf-8") as f:
            self.assertRegex(f.read(), r'(?m)^__version__ = "\d+\.\d+\.\d+"$')
        with open(os.path.join(root, "README.md"), encoding="utf-8") as f:
            self.assertNotRegex(f.read(), r"最新のリリースは ?v\d")


class HttpCodeTests(unittest.TestCase):
    def test_http_code_is_shown(self):
        class Limited(Fake):
            def get(self, path):
                raise urllib.error.HTTPError(path, 403, "rate limit", {}, None)
        code, out = run_main(Limited())
        self.assertEqual(code, 1)
        self.assertIn("読めない（HTTP 403：回数の上限の見込み。時間を置いて流し直す）", out)
