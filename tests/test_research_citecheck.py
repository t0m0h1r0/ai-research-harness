"""#65 の ④：引用の照らし（tools/research/citecheck.py）の試験。

偽の gh は gh api の実物の鍵（id・body）の形。PATH は偽の場所だけにし、本物の gh は届かない。
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tools", "research"))
import citecheck as CC  # noqa: E402

SRC = {"1000001": "前置き\n期待される**階数**（31）は、流す前に書く。\n次の行",
       "1000002": "台帳は作らない。G の案のとおり。引用の照らしは小さい形で。"}


class CitationParseTests(unittest.TestCase):
    def test_attached_forms(self):
        t = "a 1000001「x」 b 1000002 の「y」 c 1000003：「z」 d 1000004:「w」"
        cits, loose = CC.citations(t)
        self.assertEqual([(c, q) for _, c, q in cits], [("1000001", "x"), ("1000002", "y"), ("1000003", "z"), ("1000004", "w")])
        self.assertEqual(loose, 0)

    def test_trailing_form_and_no_double_count(self):
        cits, loose = CC.citations("「x」（1000001） と 「y」(1000002) と 1000003「z」（1000003）")
        self.assertEqual([(c, q) for _, c, q in cits], [("1000003", "z"), ("1000001", "x"), ("1000002", "y")])
        self.assertEqual(loose, 0)

    def test_loose_quotes_are_counted_not_checked(self):
        cits, loose = CC.citations("1000001 の 2 節の「格子の細分」と、「M3未判定」\n「x」\n1000001 「 y")
        self.assertEqual(cits, [])
        self.assertEqual(loose, 3)

    def test_nested_and_unbalanced(self):
        cits, loose = CC.citations("1000001「外「内」外」 1000002「閉じない")
        self.assertEqual([(c, q) for _, c, q in cits], [("1000001", "外「内」外")])
        self.assertEqual(loose, 0)
        cits, loose = CC.citations("前「外「内」「内2」外」（1000003）")
        self.assertEqual([(c, q) for _, c, q in cits], [("1000003", "外「内」「内2」外")])
        self.assertEqual(loose, 0)

    def test_ids_inside_other_tokens_are_not_ids(self):
        for t in ("abc1234567「x」", "#1234567「x」", "/1234567「x」", "123456「x」", "1234567a「x」"):
            with self.subTest(t=t):
                self.assertEqual(CC.citations(t)[0], [])

    def test_fenced_code_is_not_read(self):
        t = "```\n1000001「x」\n```\n~~~\n「y」\n~~~\n1000002「z」"
        cits, loose = CC.citations(t)
        self.assertEqual([(n, c, q) for n, c, q in cits], [(7, "1000002", "z")])
        self.assertEqual(loose, 0)


class FoundTests(unittest.TestCase):
    def test_exact_markup_ellipsis(self):
        b = SRC["1000001"]
        self.assertEqual(CC.found("は、流す前に書く", b), "字のまま")
        self.assertEqual(CC.found("期待される階数（31）", b), "記法を除いて")
        self.assertEqual(CC.found("期待される…流す前に書く", b), "字のまま")
        self.assertEqual(CC.found("期待される...次の行", b), "字のまま")
        self.assertIsNone(CC.found("期待される階数（32）", b))
        self.assertIsNone(CC.found("流す前に書く…期待される", b))      # 順が逆
        self.assertIsNone(CC.found("…", b))
        self.assertIsNone(CC.found("", b))

    def test_whitespace_only_differs_in_second_stage(self):
        self.assertEqual(CC.found("前置き 期待", "前置き\n期待"), "記法を除いて")


def fake_gh(d, by_repo, fail=()):
    data = os.path.join(d, "c.json")
    with open(data, "w", encoding="utf-8") as f:
        json.dump(by_repo, f)
    calls = os.path.join(d, "calls.log")
    gh = os.path.join(d, "gh")
    with open(gh, "w", encoding="utf-8") as f:
        f.write(f"""#!{sys.executable}
import json, sys
a = sys.argv[1:]
open({calls!r}, "a").write(" ".join(a) + "\\n")
if a[:1] != ["api"] or len(a) != 2:
    sys.exit(9)
parts = a[1].split("/")
repo, cid = parts[1] + "/" + parts[2], parts[-1]
if cid in {list(fail)!r}:
    print("gh: Server Error (HTTP 502)", file=sys.stderr); sys.exit(1)
c = json.load(open({data!r})).get(repo, {{}})
if cid not in c:
    print("gh: Not Found (HTTP 404)", file=sys.stderr); sys.exit(1)
print(json.dumps({{"id": int(cid), "body": c[cid]}}))
""")
    os.chmod(gh, 0o755)
    return {"PATH": d, "GH_TOKEN": "", "GH_CONFIG_DIR": os.path.join(d, "nocfg")}, calls


class Tmp(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="arh-cite-")
        self.addCleanup(shutil.rmtree, self.d)


class CheckTests(Tmp):
    DRAFT = ("- 1000001「期待される階数（31）」\n- 1000001 の「期待される階数（32）」\n"
             "- 「台帳は作らない」（1000002）\n- 1000009「無いコメント」\n- 語の「強調」\n")

    def test_real_gh_is_unreachable_in_fake_env(self):
        env, _ = fake_gh(self.d, {})
        self.assertEqual(shutil.which("gh", path=env["PATH"]), os.path.join(self.d, "gh"))

    def test_gh_two_repos_cache_and_results(self):
        env, calls = fake_gh(self.d, {"o/r1": {"1000001": SRC["1000001"]}, "o/r2": {"1000002": SRC["1000002"]}})
        with mock.patch.dict(os.environ, env):
            lines, bad, loose = CC.check(self.DRAFT, CC.fetch_gh(("o/r1", "o/r2")))
        self.assertEqual(bad, 2)
        self.assertEqual(loose, 1)
        self.assertIn("合（記法を除いて）", lines[0])
        self.assertIn("外れ：出所の本文にそのまま無い", lines[1])
        self.assertIn("合（字のまま）", lines[2])
        self.assertIn("外れ：出所のコメントが無い", lines[3])
        with open(calls) as f:
            got = f.read().split("\n")
        self.assertEqual(sum("/1000001" in g for g in got), 1)          # 2 回目は覚えた物
        self.assertEqual(sum("/1000009" in g for g in got), 2)          # 両方のリポジトリを引いて無い

    def test_gh_other_failure_is_unreadable(self):
        env, _ = fake_gh(self.d, {"o/r1": {"1000001": SRC["1000001"]}}, fail=("1000001",))
        with mock.patch.dict(os.environ, env):
            lines, bad, _ = CC.check("1000001「期待」", CC.fetch_gh(("o/r1",)))
        self.assertEqual(bad, 1)
        self.assertIn("読めない", lines[0])

    def test_src_dir(self):
        src = os.path.join(self.d, "src")
        os.makedirs(src)
        with open(os.path.join(src, "ccd-two-phase_482_1000001.md"), "w", encoding="utf-8") as f:
            f.write(SRC["1000001"])
        with open(os.path.join(src, "x_1000002.md"), "w", encoding="utf-8") as f:     # 名の形が違う：使わない
            f.write(SRC["1000002"])
        os.symlink(os.path.join(src, "ccd-two-phase_482_1000001.md"), os.path.join(src, "r_1_1000003.md"))
        lines, bad, _ = CC.check("1000001「階数（31）」\n1000002「台帳」\n1000003「階数」", CC.fetch_dir(src))
        self.assertEqual(bad, 2)
        self.assertIn("合", lines[0])
        self.assertIn("出所のコメントが無い", lines[1])
        self.assertIn("出所のコメントが無い", lines[2])
        with open(os.path.join(src, "other_9_1000001.md"), "w", encoding="utf-8") as f:
            f.write("x")
        lines, bad, _ = CC.check("1000001「階数」", CC.fetch_dir(src))
        self.assertEqual(bad, 1)
        self.assertIn("複数", lines[0])


class CliTests(Tmp):
    def run_cli(self, *args):
        o, e = io.StringIO(), io.StringIO()
        with redirect_stdout(o), redirect_stderr(e):
            rc = CC.main(list(args))
        return rc, o.getvalue(), e.getvalue()

    def draft(self, text):
        p = os.path.join(self.d, "draft.md")
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return p

    def test_rc_and_summary(self):
        src = os.path.join(self.d, "src")
        os.makedirs(src)
        with open(os.path.join(src, "r_1_1000001.md"), "w", encoding="utf-8") as f:
            f.write(SRC["1000001"])
        rc, out, _ = self.run_cli(self.draft("1000001「流す前に書く」\n「x」"), "--src-dir", src)
        self.assertEqual(rc, 0)
        self.assertIn("照らした引用 1・外れと読めない 0・照らさない引用（ID と離れたかぎ括弧）1", out)
        rc, out, _ = self.run_cli(self.draft("1000001「流す後に書く」"), "--src-dir", src)
        self.assertEqual(rc, 1)
        rc, out, _ = self.run_cli(self.draft("引用なし"), "--src-dir", src)
        self.assertEqual(rc, 0)
        rc, _, err = self.run_cli(os.path.join(self.d, "none.md"), "--src-dir", src)
        self.assertEqual(rc, 1)
        self.assertIn("読めない", err)

    def test_launch_form(self):
        src = os.path.join(self.d, "src")
        os.makedirs(src)
        with open(os.path.join(src, "r_1_1000001.md"), "w", encoding="utf-8") as f:
            f.write(SRC["1000001"])
        p = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "tools", "research", "citecheck.py"),
                            self.draft("1000001「流す前に書く」"), "--src-dir", src], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("合（字のまま）", p.stdout)


if __name__ == "__main__":
    unittest.main()
