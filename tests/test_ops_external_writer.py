"""外の書き手（codex/ の枝）のマージの点検（#361）。今の体制の正本を読む。偽の PR・コメント・結果のファイルだけで、gh に届かない。"""
import importlib.util
import os
import tomllib
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
OPS = os.path.join(HERE, "..", "tools", "ops")
PROFILE = os.path.join(HERE, "..", "profiles", "basilisk-cupy", "project.toml")
_spec = importlib.util.spec_from_file_location("verdict_external", os.path.join(OPS, "verdict.py"))
V = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(V)
with open(PROFILE, "rb") as f:                      # ほかの試験が前の役の固定を読ませていても、今の正本で照らす
    V.DESK = V.Desk(V._roles.Team(tomllib.load(f)))

HEAD = "a" * 40
SHA = "b" * 40
FILE = "副：v-1\n枝：v/1-check\n先に見た物：無し\n"
READER = (lambda path, sha: FILE, lambda base, sha: "identical")


def pr(branch):
    return {"state": "open", "base": {"ref": "main"}, "head": {"sha": HEAD, "ref": branch}, "labels": []}


def c(head, mark="成る", t="2027-01-01T00:00:00Z"):
    return {"body": f"【{head}】中 | 対象 {HEAD} | {mark}\n\n独立：design/checks/x.md {SHA}\n", "created_at": t, "updated_at": t,
            "author_association": "OWNER"}


def judge(branch, comments):
    # 2 つの枠（V/C・V/E）の両方が要る変え方。「【Codex」の頭は V/C の側に当たる
    return V.judge(pr(branch), comments, files=["tools/ops/x.py", "design/x.py"], reader=READER)


class ExternalWriterTests(unittest.TestCase):
    def test_codex_branch_passes_with_the_reviewer(self):
        ok, lines = judge("codex/lab", [c("V 検証")])
        self.assertTrue(ok, lines)

    def test_codex_branch_without_a_verdict_stops(self):
        self.assertFalse(judge("codex/lab", [])[0])

    def test_codex_named_verdict_does_not_count(self):
        # 設計だけを変える PR（枠は V/C の 1 つ）で見る：守りを外すと通ってしまう形
        one = lambda comment: V.judge(pr("codex/lab"), [comment], files=["design/x.py"], reader=READER)[0]      # noqa: E731
        self.assertTrue(one(c("V 検証")))
        for head in ("Codex 検証", "codex V", "CODEX"):
            with self.subTest(head=head):
                self.assertFalse(one(c(head)))
                old = {"body": f"【{head}】head `{HEAD[:7]}`：判定：OK", "created_at": "t1", "author_association": "OWNER"}
                self.assertFalse(one(old))
        for head in ("V Codex", "V 検証（Codex）"):
            with self.subTest(head=head):
                self.assertFalse(judge("codex/lab", [c(head)])[0])

    def test_result_file_naming_the_writer_does_not_count(self):
        for text in (FILE.replace("v-1", "v-codex-1"), FILE.replace("v/1-check", "v/codex-check")):
            with self.subTest(text=text):
                reader = (lambda path, sha, text=text: text, READER[1])
                self.assertFalse(V.judge(pr("codex/lab"), [c("V 検証")], files=["design/x.py"], reader=reader)[0])

    def test_without_the_field_the_outside_branch_stops(self):
        with mock.patch.object(V.DESK.team, "external", ""):
            ok, lines = judge("codex/lab", [c("V 検証")])
            old = {"body": f"【C 監修】head `{HEAD[:7]}`：判定：OK", "created_at": "t1", "author_association": "OWNER"}
            self.assertFalse(V.judge(pr("codex/lab"), [old], files=["design/x.py"], reader=READER)[0])
        self.assertFalse(ok, lines)

    def test_unknown_branch_head_stops(self):
        for branch in ("claude/lab", "codex2/lab", "codex-x/lab", "codex", "x/codex/lab", ""):
            with self.subTest(branch=branch):
                self.assertFalse(judge(branch, [c("V 検証")])[0])

    def test_codex_named_fix_request_still_blocks(self):
        later = c("Codex 検証", "要修正", "2027-01-01T01:00:00Z")
        self.assertFalse(judge("codex/lab", [c("V 検証"), later])[0])

    def test_user_text_approval_is_not_widened(self):
        good, why = V.results_ok(c("V 検証")["body"], pr("codex/lab"), ["tools/ops/x.py"], READER)
        self.assertFalse(good, why)

    def test_name_cannot_be_a_role_letter(self):
        self.assertEqual(V.DESK.team.external, "codex")
        self.assertNotIn(V.DESK.team.external, tuple(V.DESK.team.known))


if __name__ == "__main__":
    unittest.main()
