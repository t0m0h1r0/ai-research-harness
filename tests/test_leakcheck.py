"""arh.leakcheck の単体の試験。

合成の秘密・識別の値は、このファイルにそのままの形で書かない（実行時に組み立てる）。
このファイル自身が漏えいの検査に当たらないようにするため。
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from arh import leakcheck as lk

AT = "@"
J = "".join
SYN = {
    "github-token": J(["gh", "p_", "A" * 36]),
    "github-pat": J(["github", "_pat_", "B" * 30]),
    "anthropic-key": J(["sk", "-ant-", "c" * 24]),
    "private-key": J(["-----BEGIN ", "RSA PRIVATE", " KEY-----"]),
    "email": J(["someone", AT, "example", ".org"]),
    "session-id": J(["session", "_", "0123456789abcdefABCD"]),
    "cse-id": J(["cse", "_", "0123456789abcdefABCD"]),
    "trigger-id": J(["trig", "_", "0123456789abcdefABCD"]),
    "environment-id": J(["env", "_", "0123456789abcdefABCD"]),
    "tool-use-id": J(["toolu", "_", "0123456789abcdefABCD"]),
    "uuid": J(["1234abcd", "-", "1234-5678-9abc-", "1234567890ab"]),
    "ipv4": J(["10", ".", "1.2.3"]),
    "home-path": J(["/", "home", "/alice/work"]),
    "root-path": J(["/", "root", "/work/x"]),
    "pid": J(["pid", "=", "385799"]),
    "transcript-line": J(['{"session', 'Id": "x", "parent', 'Uuid": "y", "message": {}}']),
}
EXPECT = {"github-pat": "github-token", "cse-id": "session-id", "root-path": "home-path"}
ALLOWED = [
    J(["47705521+someone", AT, "users.noreply.github.com"]),
    J(["someone", AT, "users.noreply.github.com"]),
    J(["noreply", AT, "anthropic.com"]),
    J(["noreply", AT, "github.com"]),
    "192.0.2.10", "127.0.0.1", "0.0.0.0",
    "00000000-0000-0000-0000-000000000000",
    "claude-opus-5-5 Claude Code session_short",
    "version 2.1.332", "a/home/alice-like-segment",
]


def rules():
    return lk.load_rules()


class RuleTests(unittest.TestCase):
    def test_every_rule_detects_its_synthetic_example(self):
        rs = rules()
        names = {r.name for r in rs}
        for key, value in SYN.items():
            rule = EXPECT.get(key, key)
            self.assertIn(rule, names)
            got = {f.rule for f in lk.scan_text(f"x {value} y", rs, "t")}
            self.assertIn(rule, got, key)

    def test_every_rule_in_file_has_a_synthetic_example(self):
        covered = {EXPECT.get(k, k) for k in SYN}
        self.assertEqual({r.name for r in rules()} - covered, set())

    def test_allowed_values_pass(self):
        rs = rules()
        for v in ALLOWED:
            self.assertEqual(lk.scan_text(v, rs, "t"), [], v)

    def test_output_never_contains_the_value(self):
        text = "\n".join(SYN.values())
        found = lk.scan_text(text, rules(), "t")
        out = json.dumps([f.to_dict() for f in found])
        for v in SYN.values():
            self.assertNotIn(v, out)

    def test_hostname_rule_is_contextual(self):
        r = lk.hostname_rule("myhost")
        self.assertTrue(r.hits(J(["root", AT, "myhost"])))
        self.assertTrue(r.hits("myhost.localdomain"))
        self.assertFalse(r.hits("myhost is a word"))       # 一般の語としての出現は検出しない
        self.assertFalse(r.hits("myhost-like"))
        self.assertIsNone(lk.hostname_rule("localhost"))

    def test_forbidden_values_exact_and_case_sensitive(self):
        r = lk.forbidden_rule(["SecretWork", "/srv/private-root"])
        self.assertTrue(r.hits("path SecretWork here"))
        self.assertTrue(r.hits("cd /srv/private-root/x"))
        self.assertFalse(r.hits("secretwork"))
        self.assertFalse(r.hits("SecretWorks"))
        self.assertIsNone(lk.forbidden_rule([]))

    def test_bad_rules_file_cannot_check(self):
        with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as f:
            f.write('schema_version = 1\n[[rule]]\nname = "x"\npattern = "("\n')
        self.addCleanup(os.unlink, f.name)
        with self.assertRaises(lk.CheckError):
            lk.load_rules(f.name)
        with self.assertRaises(lk.CheckError):
            lk.load_rules("/nonexistent/rules.toml")


class LocalConfigTests(unittest.TestCase):
    def test_explicit_missing_local_is_error_default_missing_is_ok(self):
        with self.assertRaises(lk.CheckError):
            lk.load_forbidden("/nonexistent/leak-local.toml")
        with mock.patch.object(lk, "DEFAULT_LOCAL", "/nonexistent/default.toml"):
            self.assertEqual(lk.load_forbidden(None), [])

    def test_local_values_loaded_and_validated(self):
        with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as f:
            f.write('forbidden = ["SecretWork", "ab"]\n')
        self.addCleanup(os.unlink, f.name)
        self.assertEqual(lk.load_forbidden(f.name), ["SecretWork"])  # 短すぎる値は使わない
        with open(f.name, "w") as g:
            g.write("forbidden = 3\n")
        with self.assertRaises(lk.CheckError):
            lk.load_forbidden(f.name)


class GitRepo:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.git("init", "-q", "-b", "main")

    def git(self, *args, env=None):
        e = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null", **(env or {}))
        return subprocess.run(["git", *args], cwd=self.dir, check=True, capture_output=True, text=True, env=e).stdout

    def commit(self, path, text, msg="msg", name="t0m0h1r0", email=None):
        email = email or J(["47705521+t0m0h1r0", AT, "users.noreply.github.com"])
        with open(os.path.join(self.dir, path), "w") as f:
            f.write(text)
        self.git("add", path)
        self.git("commit", "-q", "-m", msg, env={"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email,
                                                 "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": email})
        return self.git("rev-parse", "--short=7", "HEAD").strip()


class GitTests(unittest.TestCase):
    def setUp(self):
        self.r = GitRepo()
        self.addCleanup(self.r.tmp.cleanup)

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), \
                mock.patch.object(lk, "DEFAULT_LOCAL", "/nonexistent/default.toml"):
            code = lk.main(["--repo", self.r.dir, *args])
        return code, out.getvalue(), err.getvalue()

    def test_clean_commit_passes(self):
        self.r.commit("a.txt", "hello\n")
        code, out, _ = self.run_cli("push", "--range", "HEAD")
        self.assertEqual((code, json.loads(out)["findings"]), (0, []))

    def test_hostname_author_is_blocked(self):
        c = self.r.commit("a.txt", "hello\n", name="root", email=J(["root", AT, "myhost.localdomain"]))
        code, out, _ = self.run_cli("push", "--range", "HEAD")
        found = json.loads(out)["findings"]
        self.assertEqual(code, 1)
        self.assertIn({"where": f"commit {c}:author-email", "rule": "commit-identity"}, found)
        self.assertIn({"where": f"commit {c}:committer-email", "rule": "commit-identity"}, found)
        self.assertNotIn("myhost", out)

    def test_diff_and_message_are_checked_with_location(self):
        self.r.commit("a.txt", "line1\n")
        c = self.r.commit("a.txt", "line1\nline2 " + SYN["github-token"] + "\n", msg="fix " + SYN["email"])
        code, out, _ = self.run_cli("push", "--range", "HEAD~1..HEAD")
        found = json.loads(out)["findings"]
        self.assertIn({"where": f"commit {c}:a.txt:2", "rule": "github-token"}, found)
        self.assertIn({"where": f"commit {c}:message:1", "rule": "email"}, found)
        self.assertNotIn(SYN["github-token"], out)

    def test_removed_lines_are_not_findings(self):
        self.r.commit("a.txt", SYN["ipv4"] + "\n")
        self.r.commit("a.txt", "clean\n")
        code, out, _ = self.run_cli("push", "--range", "HEAD~1..HEAD")
        self.assertEqual(json.loads(out)["findings"], [])

    def test_default_push_scope_is_unpushed_commits(self):
        self.r.commit("a.txt", "x\n")
        code, out, _ = self.run_cli("push")  # リモートが無い = 全て未 push
        self.assertEqual(code, 0)

    def test_history_counts_only(self):
        self.r.commit("a.txt", SYN["home-path"] + "\n")
        self.r.commit("b.txt", "ok\n", email=J(["dev", AT, "corp.example.org"]))
        code, out, _ = self.run_cli("history", "--rev", "HEAD")
        doc = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual(doc["commits_checked"], 2)
        self.assertEqual(doc["commits_with_findings"], 2)
        self.assertEqual(doc["findings_by_rule"]["home-path"], 1)
        self.assertEqual(doc["findings_by_field"]["author-email"], 1)
        self.assertNotIn("where", out)

    def test_git_failure_is_cannot_check(self):
        code, _, err = self.run_cli("push", "--range", "no-such-ref")
        self.assertEqual(code, 2)
        self.assertIn("git", err)


class ReviewCasesTests(unittest.TestCase):
    """C の判定（PR #18、04cbf30）と、F の追加の要件（値を出力・例外・一時ファイルに写さない）。"""

    def setUp(self):
        self.r = GitRepo()
        self.addCleanup(self.r.tmp.cleanup)
        self.r.commit("base.txt", "base\n")

    def cli(self, *args, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), mock.patch("sys.stdin", io.StringIO(stdin)), \
                mock.patch.object(lk, "DEFAULT_LOCAL", "/nonexistent/default.toml"):
            code = lk.main(["--repo", self.r.dir, *args])
        return code, out.getvalue(), err.getvalue()

    def rules_hit(self, out):
        return {f["rule"] for f in json.loads(out)["findings"]}

    def test_binary_in_push_is_reported(self):
        with open(os.path.join(self.r.dir, "blob.bin"), "wb") as f:
            f.write(b"\0\1" + SYN["github-token"].encode())
        self.r.git("add", "blob.bin")
        self.r.git("commit", "-q", "-m", "bin", env={"GIT_AUTHOR_NAME": "t", "GIT_COMMITTER_NAME": "t",
                   "GIT_AUTHOR_EMAIL": J(["1+t", AT, "users.noreply.github.com"]),
                   "GIT_COMMITTER_EMAIL": J(["1+t", AT, "users.noreply.github.com"])})
        code, out, _ = self.cli("push", "--range", "HEAD~1..HEAD")
        self.assertEqual(code, 1)
        self.assertIn("binary-not-checked", self.rules_hit(out))

    def test_line_starting_with_plusplus_is_content(self):
        self.r.commit("a.txt", "++ " + SYN["github-token"] + "\n")
        code, out, _ = self.cli("push", "--range", "HEAD~1..HEAD")
        self.assertIn("github-token", self.rules_hit(out))

    def test_secret_shaped_file_name_is_detected_and_hidden(self):
        name = SYN["session-id"] + ".txt"
        self.r.commit(name, "clean\n")
        code, out, _ = self.cli("push", "--range", "HEAD~1..HEAD")
        self.assertEqual(code, 1)
        self.assertIn("session-id", self.rules_hit(out))
        self.assertNotIn(SYN["session-id"], out)
        self.assertIn("伏せた名前", out)

    def test_uppercase_uuid(self):
        self.assertTrue(lk.scan_text(SYN["uuid"].upper(), rules(), "t"))

    def test_no_local_list_is_stated(self):
        code, out, _ = self.cli("text", stdin="ok\n")
        self.assertIn("一覧なし", json.loads(out)["local_forbidden"])

    def zero(self):
        return "0" * 40

    def head(self):
        return self.r.git("rev-parse", "HEAD").strip()

    def test_pre_push_checks_pushed_branch_not_head(self):
        base = self.head()
        self.r.git("checkout", "-q", "-b", "side")
        self.r.commit("s.txt", SYN["anthropic-key"] + "\n")
        side = self.head()
        self.r.git("checkout", "-q", "main")
        # HEAD（main）は綺麗だが、push するのは side
        stdin = f"refs/heads/side {side} refs/heads/side {self.zero()}\n"
        code, out, _ = self.cli("pre-push", stdin=stdin)
        self.assertEqual(code, 1)
        self.assertIn("anthropic-key", self.rules_hit(out))
        stdin = f"refs/heads/side {side} refs/heads/side {base}\n"   # 既存の枝の更新の範囲
        self.assertEqual(self.cli("pre-push", stdin=stdin)[0], 1)

    def test_pre_push_annotated_tag_and_ref_names(self):
        self.r.git("tag", "-a", "v1", "-m", "release " + SYN["email"],
                   env={"GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": J(["1+t", AT, "users.noreply.github.com"])})
        tag = self.r.git("rev-parse", "v1").strip()
        code, out, _ = self.cli("pre-push", stdin=f"refs/tags/v1 {tag} refs/tags/v1 {self.zero()}\n")
        self.assertIn("email", self.rules_hit(out))
        bad_ref = "refs/heads/" + SYN["trigger-id"]
        code, out, _ = self.cli("pre-push", stdin=f"{bad_ref} {self.head()} {bad_ref} {self.head()}\n")
        self.assertIn("trigger-id", self.rules_hit(out))
        self.assertNotIn(SYN["trigger-id"], out)

    def test_pre_push_deletion_skipped_and_bad_input(self):
        self.assertEqual(self.cli("pre-push", stdin=f"(delete) {self.zero()} refs/heads/x {self.head()}\n")[0], 0)
        self.assertEqual(self.cli("pre-push", stdin="garbage line\n")[0], 2)

    def test_values_never_leave_the_tool(self):
        """全ての合成の値を、内容・ファイルの名前・メッセージ・作者・枝・タグに入れ、全てのモードの
        標準出力・標準の誤りの出力に現れないこと、一時のファイルを作らないことを確かめる。"""
        secrets = list(SYN.values())
        tok = SYN["github-token"]
        self.r.git("checkout", "-q", "-b", "leaky-" + SYN["session-id"])
        self.r.commit(SYN["trigger-id"] + ".log", "\n".join(secrets) + "\n", msg="msg " + SYN["anthropic-key"],
                      name="n " + SYN["environment-id"], email=SYN["email"])
        self.r.git("tag", "-a", "t1", "-m", tok,
                   env={"GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": SYN["email"]})
        br = self.r.git("rev-parse", "--abbrev-ref", "HEAD").strip()
        h = self.head()
        tag = self.r.git("rev-parse", "t1").strip()
        with tempfile.TemporaryDirectory() as tmpd, mock.patch.dict(os.environ, {"TMPDIR": tmpd}):
            logf = os.path.join(self.r.dir, SYN["trigger-id"] + ".log")
            runs = [self.cli("push", "--range", "HEAD~1..HEAD"),
                    self.cli("history", "--rev", "HEAD"),
                    self.cli("pre-push", stdin=f"refs/heads/{br} {h} refs/heads/{br} {self.zero()}\n"
                                               f"refs/tags/t1 {tag} refs/tags/t1 {self.zero()}\n"),
                    self.cli("text", stdin="\n".join(secrets)),
                    self.cli("files", logf),
                    self.cli("files", os.path.join(self.r.dir, "missing-" + SYN["session-id"]))]
            self.assertEqual(os.listdir(tmpd), [])
        for code, out, err in runs:
            self.assertIn(code, (1, 2))
            for v in secrets:
                self.assertNotIn(v, out + err)

    def test_unexpected_exception_message_is_not_printed(self):
        boom = ValueError("contains " + SYN["github-token"])
        with mock.patch.object(lk, "scan_text", side_effect=boom):
            code, out, err = self.cli("text", stdin="x")
        self.assertEqual(code, 2)
        self.assertNotIn(SYN["github-token"], out + err)
        self.assertIn("ValueError", err)


class TextAndFileTests(unittest.TestCase):
    def test_text_from_stdin(self):
        with mock.patch("sys.stdin", io.StringIO("body\n" + SYN["session-id"] + "\n")), \
                mock.patch.object(lk, "DEFAULT_LOCAL", "/nonexistent/default.toml"), \
                redirect_stdout(io.StringIO()) as out:
            code = lk.main(["text"])
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out.getvalue())["findings"], [{"where": "text:2", "rule": "session-id"}])

    def test_files_and_unreadable_and_binary(self):
        with tempfile.TemporaryDirectory() as d:
            log = os.path.join(d, "run.log")
            with open(log, "w") as f:
                f.write("ok\n" + SYN["pid"] + "\n")
            binf = os.path.join(d, "x.bin")
            with open(binf, "wb") as f:
                f.write(b"\0\1\2")
            found = lk.scan_files([log, binf], rules())
            self.assertIn(lk.Finding("run.log:2", "pid"), found)          # 外のパスは名前だけを出す
            self.assertIn(lk.Finding("x.bin", "binary-not-checked"), found)
            with self.assertRaises(lk.CheckError):
                lk.scan_files([os.path.join(d, "missing.log")], rules())

    def test_cli_cannot_check_exit_2(self):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(lk.main(["--local", "/nonexistent/x.toml", "text"]), 2)

    def test_read_only(self):
        r = GitRepo()
        self.addCleanup(r.tmp.cleanup)
        r.commit("a.txt", "x\n")
        snap = lambda: sorted((p, os.stat(os.path.join(dp, p)).st_mtime_ns)  # noqa: E731
                              for dp, _, fs in os.walk(r.dir) for p in fs)
        before = snap()
        with redirect_stdout(io.StringIO()), mock.patch.object(lk, "DEFAULT_LOCAL", "/nonexistent/d.toml"):
            lk.main(["--repo", r.dir, "history", "--rev", "HEAD"])
            lk.main(["--repo", r.dir, "push", "--range", "HEAD"])
        self.assertEqual(before, snap())


if __name__ == "__main__":
    unittest.main()
