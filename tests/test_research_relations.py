"""#65 の ②：既知の関係の登録簿（tools/research/relations.py）の試験。

偽の gh は gh api の実物の鍵（id・issue_url・body）の形。PATH は偽の場所だけにし、本物の gh は届かない。
"""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from fractions import Fraction
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tools", "research"))
import relations as REL  # noqa: E402

GOOD = '''[[relation]]
id = "ex.rank"
what = "例の階数"
value = "2*Nc - 1"
params = ["Nc"]
scope = "例の前提"
source = "ccd-two-phase#482/1000001"
quote = "期待される階数（31）"
status = "確定"

[[relation]]
id = "ex.half"
what = "例の有理数"
value = "1/3 + 1/6"
params = []
scope = "例の前提"
source = "t0m0h1r0/ai-research-harness#65/1000002"
quote = "半分"
status = "見込み"
'''


class Tmp(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="arh-rel-")
        self.addCleanup(shutil.rmtree, self.d)

    def write(self, text, name="relations.toml"):
        p = os.path.join(self.d, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return p

    def lint_of(self, text):
        return REL.lint(REL.load(self.write(text)))


class EvaluateTests(unittest.TestCase):
    def test_exact_rationals(self):
        self.assertEqual(REL.evaluate("1/3 + 1/6", {}), Fraction(1, 2))
        self.assertEqual(REL.evaluate("0.1 * 3", {}), Fraction(3, 10))
        self.assertEqual(REL.evaluate("2*Nc - 1", {"Nc": Fraction(16)}), 31)
        self.assertEqual(REL.evaluate("-(N**2)/4", {"N": Fraction(6)}), -9)

    def test_refuses_other_forms(self):
        for e in ("__import__('os')", "a.b", "x[0]", "1 if 1 else 2", "abs(-1)", "1 // 2", "1 % 2", "'s'", "True", "lambda: 1",
                  "2 ** 0.5", "2 ** -1", "2 ** 65", "[1]"):
            with self.subTest(e=e), self.assertRaises(REL.Bad):
                REL.evaluate(e, {"a": Fraction(1), "x": Fraction(1)})

    def test_missing_name_and_zero_division(self):
        with self.assertRaisesRegex(REL.Bad, "値が無い"):
            REL.evaluate("Nc + 1", {})
        with self.assertRaisesRegex(REL.Bad, "0 で割る"):
            REL.evaluate("1 / (Nc - Nc)", {"Nc": Fraction(2)})

    def test_non_finite_literals_are_registry_errors(self):
        """E 7931159844 の 1：1e999 は例外で落ちず、登録の誤りになる。"""
        for e in ("1e999", "-1e999", "1e999 - 1e999"):
            with self.subTest(e=e), self.assertRaisesRegex(REL.Bad, "有限でない"):
                REL.evaluate(e, {})

    def test_size_limit(self):
        with self.assertRaisesRegex(REL.Bad, "大きすぎる"):
            REL.evaluate("((10**64)**64)**64", {})


class LintTests(Tmp):
    def test_good(self):
        self.assertEqual(self.lint_of(GOOD), [])

    def test_each_defect_is_reported(self):
        cases = {
            "欄が無い": GOOD.replace('scope = "例の前提"\n', "", 1),
            "知らない欄": GOOD.replace('status = "確定"', 'status = "確定"\nnote = "x"', 1),
            "id は英数字": GOOD.replace('id = "ex.rank"', 'id = "ex rank"', 1),
            "id が重なる": GOOD.replace('id = "ex.half"', 'id = "ex.rank"', 1),
            "status は": GOOD.replace('status = "確定"', 'status = "済み"', 1),
            "source は": GOOD.replace("ccd-two-phase#482/1000001", "ccd-two-phase 482", 1),
            "式の名": GOOD.replace('params = ["Nc"]', 'params = ["N"]', 1),
            "params は": GOOD.replace('params = ["Nc"]', 'params = ["Nc", "Nc"]', 1),
            "quote は空でない": GOOD.replace('quote = "期待される階数（31）"', 'quote = " "', 1),
            "許さない形": GOOD.replace('value = "2*Nc - 1"', 'value = "abs(Nc)"', 1),
            "value は式の文": GOOD.replace('value = "2*Nc - 1"', "value = 31", 1),
            "有限でない": GOOD.replace('value = "2*Nc - 1"', 'value = "Nc * 1e999"', 1),
        }
        for want, text in cases.items():
            with self.subTest(want=want):
                bad = self.lint_of(text)
                self.assertTrue(any(want in b for b in bad), bad)

    def test_file_shape(self):
        for text in ("", "x = 1\n", "[[relation]]\nid='a'\n[other]\ny=1\n", "relation = 3\n", "[[relation\n"):
            with self.subTest(text=text), self.assertRaises(REL.Bad):
                REL.load(self.write(text))


class ValueCheckTests(Tmp):
    def setUp(self):
        super().setUp()
        self.f = self.write(GOOD)
        self.lines = []

    def chk(self, *a, **k):
        return REL.check(*a, file=self.f, out=self.lines.append, **k)

    def test_known_answer_rank(self):
        """12-21 の型：作りが 32 本と数えても、登録の 31 と照らして外れになる。"""
        self.assertFalse(self.chk("ex.rank", 32, Nc=16))
        self.assertIn("外れ", self.lines[-1])
        self.assertIn("ccd-two-phase#482/1000001", self.lines[-1])
        self.assertTrue(self.chk("ex.rank", 31, Nc=16))
        self.assertIn("合", self.lines[-1])
        self.assertTrue(self.chk("ex.rank", Fraction(31), Nc="16"))

    def test_exact_mode_refuses_floats_and_bools(self):
        for m in (31.0, True, "31", None):
            with self.subTest(m=m):
                self.assertFalse(self.chk("ex.rank", m, Nc=16))
                self.assertIn("整数か Fraction で渡す", self.lines[-1])

    def test_tolerance_mode(self):
        self.assertTrue(self.chk("ex.half", 0.5 + 1e-12, tol=1e-9, allow_unconfirmed=True))
        self.assertFalse(self.chk("ex.half", 0.5 + 1e-6, tol=1e-9, allow_unconfirmed=True))
        self.assertFalse(self.chk("ex.half", float("nan"), tol=1e-9, allow_unconfirmed=True))
        self.assertFalse(self.chk("ex.half", "x", tol=1e-9, allow_unconfirmed=True))
        self.assertFalse(self.chk("ex.half", float("inf"), tol=1e-9, allow_unconfirmed=True))
        self.assertFalse(self.chk("ex.half", 0.5, tol=-1.0, allow_unconfirmed=True))
        self.assertIn("tol は 0 か、有限の正の数", self.lines[-1])
        for t in (float("inf"), float("nan")):
            self.assertFalse(self.chk("ex.half", 12345.0, tol=t, allow_unconfirmed=True))
            self.assertIn("有限の正の数", self.lines[-1])

    def test_unconfirmed_needs_explicit_flag(self):
        self.assertFalse(self.chk("ex.half", Fraction(1, 2)))
        self.assertIn("確定でない", self.lines[-1])
        self.assertTrue(self.chk("ex.half", Fraction(1, 2), allow_unconfirmed=True))

    def test_non_finite_registry_value_is_false_not_exception(self):
        bad = self.write(GOOD.replace('value = "2*Nc - 1"', 'value = "Nc * 1e999"', 1), "inf.toml")
        self.assertFalse(REL.check("ex.rank", 31, Nc=16, file=bad, out=self.lines.append))
        self.assertIn("有限でない", self.lines[-1])

    def test_argument_and_registry_errors_are_false_not_exceptions(self):
        self.assertFalse(self.chk("ex.rank", 31))
        self.assertFalse(self.chk("ex.rank", 31, Nc=16, N=48))
        self.assertFalse(self.chk("ex.rank", 31, Nc=16.0))
        self.assertFalse(self.chk("ex.none", 31, Nc=16))
        bad = self.write(GOOD.replace('status = "確定"', 'status = "x"', 1), "bad.toml")
        self.assertFalse(REL.check("ex.rank", 31, Nc=16, file=bad, out=self.lines.append))
        self.assertIn("形が正しくない", self.lines[-1])

    def test_zero_dim_values_by_item(self):
        """numpy の 0 次元の値の形（item() を持つ）：整数だけを厳密に受ける。"""
        class Z:
            def __init__(self, v):
                self.v = v

            def item(self):
                return self.v
        self.assertTrue(self.chk("ex.rank", Z(31), Nc=16))
        self.assertFalse(self.chk("ex.rank", Z(31.0), Nc=16))
        self.assertFalse(self.chk("ex.rank", Z(True), Nc=16))

    def test_numpy_integers_if_present(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("numpy が無い")
        self.assertTrue(self.chk("ex.rank", np.int64(31), Nc=16))
        self.assertFalse(self.chk("ex.rank", np.float64(31.0), Nc=16))


class FindFileTests(Tmp):
    def test_env_then_upward_then_missing(self):
        p = self.write(GOOD, "repo/design/relations.toml")
        deep = os.path.join(self.d, "repo", "design", "checks", "x")
        os.makedirs(deep)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ARH_RELATIONS", None)
            self.assertEqual(REL.find_file(deep), p)
            with self.assertRaises(REL.Bad):
                REL.find_file(self.d)
            os.environ["ARH_RELATIONS"] = "/elsewhere.toml"
            self.assertEqual(REL.find_file(deep), "/elsewhere.toml")


def fake_gh(d, comments):
    """偽の gh（PATH は偽の場所だけ）。comments：{id: (issue番号, body)}。"""
    data = os.path.join(d, "comments.json")
    with open(data, "w", encoding="utf-8") as f:
        json.dump({str(k): v for k, v in comments.items()}, f)
    gh = os.path.join(d, "gh")
    with open(gh, "w", encoding="utf-8") as f:
        f.write(f"""#!{sys.executable}
import json, sys
a = sys.argv[1:]
if a[:1] != ["api"] or len(a) != 2:
    sys.exit(9)
path = a[1]
owner, repo, cid = path.split("/")[1], path.split("/")[2], path.rsplit("/", 1)[1]
c = json.load(open({data!r}))
if cid == "1000999":
    print("gh: Server Error (HTTP 500)", file=sys.stderr); sys.exit(1)
if cid not in c:
    print("gh: Not Found (HTTP 404)", file=sys.stderr); sys.exit(1)
num, body = c[cid]
print(json.dumps({{"id": int(cid), "issue_url": f"https://api.github.com/repos/{{owner}}/{{repo}}/issues/{{num}}", "body": body}}))
""")
    os.chmod(gh, 0o755)
    return {"PATH": d, "GH_TOKEN": "", "GH_CONFIG_DIR": os.path.join(d, "nocfg")}


class SourcesTests(Tmp):
    def test_real_gh_is_unreachable_in_fake_env(self):
        env = fake_gh(self.d, {})
        self.assertEqual(shutil.which("gh", path=env["PATH"]), os.path.join(self.d, "gh"))

    def test_gh_quote_present_missing_and_absent_comment(self):
        rows = REL.load(self.write(GOOD))
        with mock.patch.dict(os.environ, fake_gh(self.d, {1000001: (482, "前置き\n期待される階数（31）は書く"),
                                                         1000002: (65, "全く別の文")})):
            bad = REL.sources(rows, REL.fetch_gh)
        self.assertEqual(len(bad), 1)
        self.assertIn("ex.half：quote", bad[0])
        with mock.patch.dict(os.environ, fake_gh(self.d, {1000001: (482, "期待される階数（31）")})):
            bad = REL.sources(rows, REL.fetch_gh)
        self.assertTrue(any("ex.half：出所のコメントが無い" in b for b in bad), bad)

    def test_gh_wrong_issue_and_server_error_are_unreadable(self):
        rows = REL.load(self.write(GOOD.replace("1000002", "1000999")))
        with mock.patch.dict(os.environ, fake_gh(self.d, {1000001: (481, "期待される階数（31）")})):
            bad = REL.sources(rows, REL.fetch_gh)
        self.assertTrue(any("ex.rank：読めない" in b and "#482 の物でない" in b for b in bad), bad)
        self.assertTrue(any("ex.half：読めない" in b and "失敗" in b for b in bad), bad)

    def test_src_dir(self):
        rows = REL.load(self.write(GOOD))
        src = os.path.join(self.d, "src")
        os.makedirs(src)
        with open(os.path.join(src, "ccd-two-phase_482_1000001.md"), "w", encoding="utf-8") as f:
            f.write("期待される階数（31）")
        os.symlink(os.path.join(src, "ccd-two-phase_482_1000001.md"), os.path.join(src, "ai-research-harness_65_1000002.md"))
        bad = REL.sources(rows, lambda o, r, n, c: REL.fetch_dir(src, r, n, c))
        self.assertEqual(bad, ["ex.half：出所のコメントが無い（t0m0h1r0/ai-research-harness#65/1000002）"])


class CliTests(Tmp):
    def run_cli(self, *args):
        o, e = io.StringIO(), io.StringIO()
        with redirect_stdout(o), redirect_stderr(e):
            rc = REL.main(list(args))
        return rc, o.getvalue(), e.getvalue()

    def test_lint_show_sources(self):
        f = self.write(GOOD)
        self.assertEqual(self.run_cli("lint", "--file", f)[0], 0)
        rc, out, _ = self.run_cli("show", "ex.rank", "Nc=16", "--file", f)
        self.assertEqual(rc, 0)
        self.assertIn("ex.rank = 31", out)
        self.assertEqual(self.run_cli("show", "ex.half", "--file", f)[0], 1)
        self.assertEqual(self.run_cli("show", "ex.half", "--allow-unconfirmed", "--file", f)[0], 0)
        self.assertEqual(self.run_cli("show", "ex.rank", "Nc", "--file", f)[0], 1)
        src = os.path.join(self.d, "src")
        os.makedirs(src)
        rc, out, _ = self.run_cli("sources", "--file", f, "--src-dir", src)
        self.assertEqual(rc, 1)
        self.assertIn("外れ 2", out)

    def test_lint_failure_rc(self):
        f = self.write(GOOD.replace('status = "確定"', 'status = "x"', 1))
        rc, out, _ = self.run_cli("lint", "--file", f)
        self.assertEqual(rc, 1)
        self.assertIn("外れ 1", out)
        rc, _, err = self.run_cli("lint", "--file", os.path.join(self.d, "none.toml"))
        self.assertEqual(rc, 1)
        self.assertIn("読めない", err)

    def test_launch_form(self):
        """命令の形（python3 -I 道具の場所）で流す。"""
        import subprocess
        f = self.write(GOOD)
        p = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "tools", "research", "relations.py"), "show", "ex.rank",
                            "Nc=16", "--file", f], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("ex.rank = 31", p.stdout)


if __name__ == "__main__":
    unittest.main()
