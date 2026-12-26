"""運用の道具が、役割を project.toml から読む事の試験（#294 の【11】）。新しい 5 役と、移す間の前の役。"""
import base64
import importlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OPS = os.path.join(ROOT, "tools", "ops")
FIVE = os.path.join(HERE, "fixtures", "project_five.toml")
sys.path[:0] = [HERE, OPS, ROOT]
import old_team  # noqa: E402,F401
import roles  # noqa: E402
from arh import config  # noqa: E402

TOOLS = ("role", "verdict", "waits", "work", "meter", "memo", "arh_env", "restore", "check_merge_ready", "queue_status", "release_check")


def profile(d, text=None, **swap):
    text = text or open(FIVE, encoding="utf-8").read()
    for a, b in swap.values():
        assert a in text, a
        text = text.replace(a, b)
    p = os.path.join(d, "project.toml")
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    return p


CLOSED = {"accept": ("accept = true", "accept = false")}


def tools(path, *names):
    """その project.toml を読んだ道具を、ほかの試験と混ぜずに読み込む。"""
    keep, was = {n: sys.modules.pop(n, None) for n in TOOLS}, roles.PROFILE
    env = os.environ.pop("ARH_PROFILE", None)
    roles.PROFILE = path
    try:
        return [importlib.import_module(n) for n in names]
    finally:
        roles.PROFILE = was
        if env is not None:
            os.environ["ARH_PROFILE"] = env
        for n, m in keep.items():
            sys.modules.pop(n, None)
            if m is not None:
                sys.modules[n] = m


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = t.name


class TeamTests(Base):
    def test_five_roles_while_moving_and_after(self):
        t = roles.load(FIVE)
        self.assertEqual((t.current, t.past, t.active, t.known), ("ptnvk", "abcdefg", "ptnvkabcdefg", "ptnvkabcdefg"))
        self.assertEqual((t.duty("review_math"), t.duty("review_quality"), t.lead("merge"), t.heirs("c"), t.heirs("v")), ("vc", "ve", "k", "cv", "v"))
        self.assertEqual((t.start_order(), t.title("v")), ("pktnv", "V 検証"))
        t = roles.load(profile(self.d, **CLOSED))
        self.assertEqual((t.active, t.known, t.duty("merge"), t.duty("merge", t.known)), ("ptnvk", "ptnvkabcdefg", "k", "kf"))

    def test_real_profile_is_readable(self):
        self.assertEqual(config.validate(tomllib.load(open(roles.__file__.replace("tools/ops/roles.py", "profiles/basilisk-cupy/project.toml"), "rb"))), [])

    def test_bad_profiles_stop(self):
        for text in ("", "[roles.V]\ntitle='x'\n", "[roles.a]\ntitle='x'\n[former.roles.a]\ntitle='y'\n"):
            with self.assertRaises(ValueError):
                roles.load(profile(self.d, text or "x = 1\n"))
        t = roles.load(profile(self.d, "[roles.a]\ntitle='x'\n"))
        for name in ("merge", "nothing"):
            with self.assertRaises(ValueError):
                t.duty(name)

    def test_reading_follows_the_card(self):
        t = roles.load(profile(self.d))
        self.assertIn("docs/operations.md", t.reading("v"))
        os.mkdir(os.path.join(self.d, "roles"))
        open(os.path.join(self.d, "roles", "V.md"), "w").close()
        self.assertIn(os.path.join(self.d, "roles", "V.md"), t.reading("v"))
        self.assertIn("docs/operations.md", t.reading("c"))


class SchemaTests(Base):
    def test_one_reviewer_needs_the_weights(self):
        text = re.sub(r"(?ms)^\[verdicts\]\n.*?^(?=\[former\])", "", open(FIVE, encoding="utf-8").read())
        p = profile(self.d, text)
        self.assertIn("verdicts: 監修が 1 役の体制では", "\n".join(config.validate(tomllib.load(open(p, "rb")))))
        with self.assertRaises(ValueError):
            tools(p, "verdict")

    def check(self, **swap):
        return "\n".join(config.validate(tomllib.load(open(profile(self.d, **swap), "rb"))))

    def test_faults_are_named(self):
        self.assertEqual(self.check(), "")
        for a, b, word in (('former = ["c", "e"]', 'former = ["c", "z"]', "roles.v.former: z が former.roles に無い"),
                           ('duties = ["merge", "tools"]', 'duties = ["tools"]', "roles.*.duties: merge の役が居ない"),
                           ('duties = ["merge", "tools"]', 'duties = ["merge", "tool"]', "roles.k.duties"),
                           ("[former.roles.a]", "[former.roles.n]", "former.roles.n: 今の役と同じ字"),
                           ("\nopus = 4\n", "\nopus = 3\n", "subagents.opus: 役ごとの数の和が、合計を超える"),
                           ('"中" = [["独立"]]\n', "", "verdicts.中: 必須の項目が無い"),
                           ('"中" = [["独立"]]', '"中" = []', "verdicts.中"),
                           ("[subagents]\n", '[subagents]\nefforts = { opus = "deep" }\n', "subagents.efforts"),
                           ('fable = "claude-fable-5-2" }', 'fable = "fable" }', "subagents.models")):
            self.assertIn(word, self.check(x=(a, b)))


HEAD = "a" * 40
SHA = {"独立": "1" * 40, "通し": "2" * 40, "最終": "3" * 40, "一人目": "4" * 40}


def result(name, sub=None, branch=None, before="無し（結論は開いていない）"):
    n = {"独立": "dokuritsu", "通し": "tooshi", "最終": "saishu", "一人目": "hitorime"}[name]
    return f"# 結果\n- 副：{sub or 'V-885-' + n}\n- 枝：`{branch or 'v/885-' + n}`\n- 先に見た物：{before}\n"


def verdict_body(weight, *names, word="成る", head=HEAD, extra=""):
    return f"【V 検証】{weight} | 対象 {head} | {word}\n" + "".join(f"{n}：out/{n}.md {SHA[n]}\n" for n in names) + extra


def c(body, at="2026-12-27T01:00:00Z", edited=False):
    return {"body": body, "created_at": at, "updated_at": "2026-12-27T09:00:00Z" if edited else at, "author_association": "OWNER"}


class VerdictTests(Base):
    def setUp(self):
        super().setUp()
        self.files = {(f"out/{n}.md", s): result(n) for n, s in SHA.items()}
        self.status = {}
        self.V, = tools(profile(self.d, **CLOSED), "verdict")
        self.W, = tools(FIVE, "verdict")
        self.pr = {"state": "open", "base": {"ref": "main"}, "labels": [], "head": {"sha": HEAD, "ref": "t/885-lemma-n"}}

    def compare(self, base, sha):
        return self.status.get((base, sha), "diverged" if re.fullmatch("[0-9a-f]{7,40}", base) else "behind")

    def judge(self, body, V=None, files=("docs/notes/187.md",), reader=True, more=()):
        r = (lambda p, s: self.files[p, s], self.compare) if reader else None
        ok, lines = (V or self.V).judge(self.pr, [c(body), *more], files=list(files), reader=r)
        return ok, "\n".join(lines)

    def test_heavy_needs_all_three(self):
        self.assertTrue(self.judge(verdict_body("重・定理", "独立", "通し", "最終"))[0])
        self.assertTrue(self.judge(verdict_body("重・測り", "一人目", "独立"))[0])
        for names in (("独立", "通し"), ("独立",), (), ("通し", "最終"), ("一人目",), ("一人目", "独立")):      # 定理は、測りの組で通らない
            self.assertFalse(self.judge(verdict_body("重・定理", *names))[0], names)
        self.assertFalse(self.judge(verdict_body("重・測り", "独立"))[0])
        self.assertFalse(self.judge(verdict_body("重", "独立", "通し", "最終"))[0])                       # どちらか分からない重さ

    def test_middle_and_light(self):
        self.assertTrue(self.judge(verdict_body("中", "独立"))[0])
        self.assertFalse(self.judge(verdict_body("中"))[0])
        self.assertFalse(self.judge(verdict_body("中", "独立", "通し"))[0])                    # 別の重さの行が混ざる
        self.assertTrue(self.judge(verdict_body("軽"))[0])
        self.assertTrue(self.judge(verdict_body("軽"), reader=False)[0])
        for files in (["tools/ops/verdict.py"], ["docs/a.md", "arh/x.py"], ["profiles/basilisk-cupy/CLAUDE.md"], ["docs/a.sh"], []):
            self.assertFalse(self.judge(verdict_body("軽"), files=files)[0], files)            # 軽は字だけの場所だけ
        self.assertFalse(self.judge(verdict_body("重・測り", "一人目", "独立"), files=["formal/a.lean"])[0])
        self.assertTrue(self.judge(verdict_body("重・定理", "独立", "通し", "最終"), files=["formal/a.lean"])[0])
        self.assertFalse(self.judge(verdict_body("中", "独立"), reader=False)[0])          # 照らしていない物は通さない

    def test_words_and_heads(self):
        for b in (verdict_body("軽", word="要修正"), verdict_body("軽", word="言えない"), verdict_body("極", "独立"),
                  verdict_body("軽", head="b" * 40), f"【V 検証】{HEAD} **判定：OK**", f"【C 監修】{HEAD} **判定：OK**"):
            self.assertFalse(self.judge(b)[0], b)

    def test_two_results_must_be_two(self):
        full = verdict_body("重・定理", "独立", "通し", "最終")
        for change, word in ((dict(sub="v-885-DOKURITSU"), "副が同じ"), (dict(branch="v/885-dokuritsu"), "枝が同じ"),
                             (dict(before="\n次の行"), "先に見た物 の欄が無い"), (dict(branch="t/885-lemma-n"), "判定の役の副・枝の物でない"),
                             (dict(sub="T-885-check"), "判定の役の副・枝の物でない"), (dict(branch="v/x...main"), "判定の役の副・枝の物でない")):
            self.files["out/通し.md", SHA["通し"]] = result("通し", **change)
            ok, out = self.judge(full)
            self.assertFalse(ok, change)
            self.assertIn(word, out)
        self.files["out/通し.md", SHA["通し"]] = result("通し")
        self.status = {("v/885-tooshi", SHA["通し"]): "ahead"}
        self.assertIn("枝 v/885-tooshi の上に無い", self.judge(full)[1])
        for word in ("identical", "ahead", "behind"):
            self.status = {(SHA["独立"], SHA["通し"]): word}
            self.assertIn("一方が他方を含む", self.judge(full)[1])
        self.status = {}
        self.files["out/通し.md", HEAD[:12]] = self.files["out/独立.md", SHA["通し"]] = result("通し")
        self.assertIn("対象と同じ", self.judge(full.replace(SHA["通し"], HEAD[:12]))[1])
        self.assertIn("ファイルが同じ", self.judge(full.replace("out/通し.md", "out/独立.md"))[1])
        del self.files["out/最終.md", SHA["最終"]]
        self.assertIn("読めない", self.judge(full)[1])

    def test_the_writer_does_not_check(self):
        for ref in ("v/9-x", "x", "", "z/9-x"):                                                 # 判定の役が書いた・書き手が読めない
            self.pr["head"]["ref"] = ref
            self.assertFalse(self.judge(verdict_body("中", "独立"))[0], ref)

    def test_a_no_stays_until_the_same_role_takes_it_back(self):
        no = c(f"【C 監修】{HEAD[:8]} **判定：要修正**", "2026-12-27T00:00:00Z")
        ok, out = self.judge(verdict_body("中", "独立"), self.W, more=[no])
        self.assertFalse(ok)
        self.assertIn("V/C：C の、今の head への OK でない判定が残る", out)
        self.assertTrue(self.judge(verdict_body("中", "独立"), self.W, more=[no, c(f"【C 監修】{HEAD[:8]} **判定：OK**", "2026-12-27T00:30:00Z")])[0])
        self.assertTrue(self.judge(verdict_body("中", "独立"), self.W, more=[c(no["body"].replace("a", "b"), "2026-12-27T00:00:00Z")])[0])  # 前の head への否

    def test_while_moving_both_teams_count(self):
        self.assertIn("要る監修：V/C・V/E", self.judge(verdict_body("中", "独立"), self.W)[1])
        self.assertTrue(self.judge(verdict_body("中", "独立"), self.W)[0])
        old = [c(f"【{x}】{HEAD[:8]} **判定：OK**") for x in ("C 監修", "E 品質保証")]
        self.assertTrue(self.judge("連絡", self.W, more=old)[0])
        self.assertFalse(self.judge("連絡", self.W, more=old[:1])[0])
        self.assertFalse(self.judge("連絡", self.V, more=old)[0])                            # 移した後は、前の役の判定を数えない

    def test_reviewers_cannot_be_changed_by_environment(self):
        os.environ["ARH_PROFILE"], was = FIVE, os.environ["ARH_PROFILE"]
        try:
            self.assertEqual(roles.load().current, "ptnvk")
            self.assertEqual(roles.load(env=False).current, "abcdefg")
        finally:
            os.environ["ARH_PROFILE"] = was
        text = "[roles.z]\ntitle = 'Z'\nduties = ['direct', 'user', 'merge', 'tools', 'compute', 'theory', 'review_math', 'review_quality']\n[verdicts]\n'軽' = [[]]\n"
        out = subprocess.run([sys.executable, "-c", "import verdict, waits; print(verdict.DESK.team.current, waits.TEAM.current)"], cwd=OPS,
                             env=dict(os.environ, ARH_PROFILE=profile(self.d, text)), capture_output=True, text=True).stdout.split()
        self.assertEqual((out[0] != "z", out[1]), (True, "z"))

    def test_reader_uses_contents_and_compare(self):
        asked = []

        def get(path):
            asked.append(path)
            return {"status": "behind"} if "/compare/" in path else {"content": base64.b64encode("副：x".encode()).decode()}
        text, there = self.V.api_reader(get, "o/r")
        self.assertEqual((text("a b.md", "1" * 40), there("v/1-x", "1" * 40)), ("副：x", "behind"))
        self.assertEqual(asked, ["repos/o/r/contents/a%20b.md?ref=" + "1" * 40, "repos/o/r/compare/v%2F1-x..." + "1" * 40])

    def test_handed_text_needs_the_two_who_did_not_write_it(self):
        f = "f" * 64
        v, k, p = (c(verdict_body("中", "独立", extra=f + "\n")), c(f"【K 整備】承認します {HEAD[:8]}\n{f}"), c(f"【P 統括】承認します {HEAD[:8]}\n{f}"))
        reader = (lambda path, s: self.files[path, s], self.compare)
        ok = lambda cs, branch, V=self.V, r=reader: V.approvals(cs, HEAD, f, branch, ["docs/x-user-text.md"], r)[0]
        self.assertFalse(ok([c(verdict_body("軽", extra=f + "\n")), p], "k/294-text"))            # 軽・照らせない結果は数えない
        self.assertFalse(ok([v, p], "k/294-text", r=None))
        self.assertFalse(ok([c(v["body"].replace("out/独立.md", "out/無い.md")), p], "k/294-text"))
        self.assertTrue(ok([v, p], "k/294-text"))
        self.assertFalse(ok([v, k], "k/294-text"))                                           # 書いた役の OK は数えない
        self.assertTrue(ok([v, k], "p/294-text"))
        self.assertTrue(ok([k, p], "v/294-text"))
        self.assertTrue(ok([v, k], "n/294-text"))
        self.assertFalse(ok([k, p], "n/294-text"))                                            # 検証の役が見ていない
        self.assertFalse(ok([k, p], "t/294-text"))
        self.assertFalse(ok([v, p], "text"))
        self.assertFalse(ok([v, k, p], "text"))                                               # 書き手の読めない枝は、判定の根拠も照らせない
        self.assertFalse(ok([v, c(p["body"], edited=True)], "k/294-text"))
        self.assertFalse(ok([v, c(p["body"].replace(f, f[:8]))], "k/294-text"))
        self.assertFalse(ok([c(verdict_body("中", "独立")), p], "k/294-text"))                # 判定が SHA-256 を名指さない
        old = [c(f"【{x}】{HEAD[:8]} **判定：OK**\n{f}") for x in ("C 監修", "E 品質保証")] + [c(f"【F 研究執行】承認します\n{f}")]
        self.assertTrue(ok(old, "g/x", self.W))
        self.assertFalse(ok(old[:2], "g/x", self.W))
        self.assertFalse(ok(old, "g/x"))


class WaitsTests(Base):
    AT = "2026-12-27T01:00:00Z"

    def main(self, path, *args, comments=()):
        W, = tools(path, "waits")
        import datetime

        def run(argv, **kw):
            data = {"state": "open"} if "comments" not in argv[-1] else list(comments)
            return subprocess.CompletedProcess(argv, 0, json.dumps([] if "labels" in argv[-1] or "state=open" in argv[-1] else data), "")
        out = io.StringIO()
        code = W.main(["--work", self.d, *args], run=run, out=out, env={}, home=self.d,
                      now=lambda: datetime.datetime(2026, 12, 27, 0, 0, tzinfo=datetime.timezone.utc))
        return code, out.getvalue()

    def test_new_letters_and_default_reviewer(self):
        self.assertEqual(self.main(FIVE, "set", "n", "verdict", "ccd-two-phase#5")[0], 0)
        self.assertEqual(json.load(open(os.path.join(self.d, ".arh-waits", "n.json")))["by"], "v")
        body = c(f"【V 検証】軽 | 対象 {HEAD} | 成る", self.AT)
        self.assertIn("済み", self.main(FIVE, "table", "n", comments=[body])[1])
        self.assertIn("まだ", self.main(FIVE, "table", "n", comments=[c("【K 整備】判定：OK " + HEAD, self.AT)])[1])

    def test_the_heir_answers_for_the_former_role(self):
        self.assertEqual(self.main(FIVE, "set", "a", "verdict", "ccd-two-phase#5", "--by", "c,e")[0], 0)
        self.assertIn("済み", self.main(FIVE, "table", "a", comments=[c(f"【V 検証】軽 | 対象 {HEAD} | 成る", self.AT)])[1])
        self.assertEqual(self.main(FIVE, "set", "a", "ask", "ccd-two-phase#5", "--by", "f")[0], 0)
        self.assertIn("済み", self.main(FIVE, "table", "a", comments=[c("【K 整備】答え", self.AT)])[1])

    def test_former_letters_stop_after_the_move(self):
        p = profile(self.d, **CLOSED)
        for args in (("set", "a", "merge", "ccd-two-phase#5"), ("set", "n", "verdict", "ccd-two-phase#5", "--by", "c"),
                     ("set", "n", "ask", "ccd-two-phase#5", "--by", "f"), ("table", "g")):
            code, out = self.main(p, *args)
            self.assertEqual(code, 1, args)
            self.assertIn("p・t・n・v・k" if "--by" not in args or args[2] == "ask" else "--by は v", out)

    def test_a_new_role_needs_only_the_profile(self):
        text = open(FIVE, encoding="utf-8").read()
        block = re.search(r"\[roles\.t\].*?(?=\n\[roles\.n\])", text, re.S)[0].replace("[roles.t]", "[roles.w]").replace(
            'workdir = "t"', 'workdir = "w"').replace('former = ["d"]\n', "").replace("subagents = { opus = 2, sonnet = 1 }\n", "").replace("T 理論", "W 執筆")
        p = profile(self.d, text + "\n" + block + "\n")
        self.assertEqual(config.validate(tomllib.load(open(p, "rb"))), [])
        self.assertEqual(self.main(p, "set", "w", "verdict", "ccd-two-phase#5")[0], 0)
        self.assertEqual(self.main(FIVE, "set", "w", "verdict", "ccd-two-phase#5")[0], 1)


class WorkTests(Base):
    def test_who_may_write_the_lines(self):
        K, = tools(FIVE, "work")
        line = "[作業] n 主 READY G4 requires= 完了=x 止め=y"

        def run(argv, **kw):
            return subprocess.CompletedProcess(argv, 0, json.dumps(self.cs), "")
        for head, good in (("【P 統括】", 1), ("【K 整備】", 1), ("【N 計算】", 1), ("【T 理論】", 0), ("【B 総監督】", 1), ("【Z 誰か】", 0)):
            self.cs = [dict(c(head + "\n" + line), id=1)]
            items, _, bad = K.collect(run, ["ccd-two-phase#1"])
            self.assertEqual((len(items), len(bad)), (good, 1 - good), head)


class ReleaseCheckTests(Base):
    def test_heads_follow_the_profile_and_the_lone_copy_agrees(self):
        import importlib.util
        import shutil
        for real in (FIVE,):
            rc, = tools(real, "release_check")
            roles.PROFILE, was = real, roles.PROFILE
            try:
                self.assertEqual(rc.heads(), ("【K", "【F"))
            finally:
                roles.PROFILE = was
        self.assertEqual(rc.heads(), ("【F",))
        p = shutil.copy(os.path.join(OPS, "release_check.py"), self.d)                       # 1 つだけを取って流す形（空のホスト）
        out = subprocess.run([sys.executable, "-I", "-c", "import importlib.util as u, sys; s = u.spec_from_file_location('r', sys.argv[1]); "
                              "m = u.module_from_spec(s); s.loader.exec_module(m); print(m.heads())", p], capture_output=True, text=True)
        self.assertEqual(out.stdout.strip(), "('【K', '【F')", out.stderr)


class NoLettersTests(unittest.TestCase):
    OLD = ("rehearsal_", "measure_hook", "through.py", "launch_approved.py", "deploy_entry")        # 終わった試し・承認の版で固定した起動の道具

    def test_no_role_letters_in_the_tools(self):
        bad = re.compile(r"\[a-g\]|\[A-G\]|a〜g|A〜G|[\"'(](?:abcdefg|ABCDEFG|cefg|bfacdeg)[\"')]|(?:owner|needs):[a-g]\b|\{\"[a-g]\"(?:, \"[a-g]\")+\}|"
                         r"startswith\(\"【[A-Z]|= \"【[A-Z]")
        for d, _, fs in os.walk(OPS):
            for f in fs:
                if f.endswith((".py", ".sh")) and not f.startswith(self.OLD):
                    for i, line in enumerate(open(os.path.join(d, f), encoding="utf-8"), 1):
                        self.assertIsNone(bad.search(line.split("  #")[0]), f"{f}:{i} {line.strip()[:100]}")


if __name__ == "__main__":
    unittest.main()
