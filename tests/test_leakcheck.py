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

_LOCAL_DIR = tempfile.TemporaryDirectory()
LOCAL = os.path.join(_LOCAL_DIR.name, "leak-local.toml")
with open(LOCAL, "w") as _f:
    _f.write('forbidden = ["SyntheticWorkRoot"]\n')


def tearDownModule():
    _LOCAL_DIR.cleanup()

AT = "@"
J = "".join
SYN = {
    "github-token": J(["gh", "p_", "A" * 36]),
    "github-pat": J(["github", "_pat_", "B" * 30]),
    "anthropic-key": J(["sk", "-ant-", "c" * 24]),
    "aws-access-key": J(["AK", "IA", "ABCDEFGHIJKLMNOP"]),
    "jwt": J(["ey", "J", "a" * 12, ".", "b" * 12, ".", "c" * 12]),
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
    J(["arh-role", AT, "a.service"]), J(["getty", AT, "tty1.service"]),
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

    def test_embedded_forms_are_detected(self):
        """E の Critical 1：前後に `_`・英数字があっても検出する。"""
        rs = rules()
        alnum_ok = {"github-token", "github-pat", "anthropic-key", "aws-access-key", "jwt", "private-key", "email",
                    "session-id", "cse-id", "trigger-id", "environment-id", "tool-use-id", "uuid", "ipv4",
                    "transcript-line"}
        for key, value in SYN.items():
            rule = EXPECT.get(key, key)
            forms = ["x_" + value, value + "_y", "my_" + value + "_log"]
            if key in alnum_ok:
                forms += ["ab" + value, value + "cd"]
            for form in forms:
                got = {f.rule for f in lk.scan_text(form, rs, "t")}
                self.assertIn(rule, got, (key, form.replace(value, "<v>")))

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

    def test_forbidden_values_partial_and_case_sensitive(self):
        r = lk.forbidden_rule(["SecretWork", "/srv/private-root"])
        self.assertTrue(r.hits("path SecretWork here"))
        self.assertTrue(r.hits("cd /srv/private-root/x"))
        self.assertTrue(r.hits("SecretWorks"))          # 部分の一致（前後の文字で打ち消されない）
        self.assertTrue(r.hits("my_SecretWork_log"))
        self.assertTrue(r.hits("xSecretWork"))
        self.assertFalse(r.hits("secretwork"))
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
        with redirect_stdout(out), redirect_stderr(err), mock.patch.object(lk, "DEFAULT_LOCAL", LOCAL):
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

    def test_replaced_commit_is_checked_as_sent(self):
        self.r.commit("a.txt", "base\n")
        bad = self.r.commit("a.txt", "base\n" + SYN["github-token"] + "\n")
        self.r.git("checkout", "-q", "-b", "other", "HEAD~1")
        good = self.r.commit("a.txt", "base\nclean\n")
        self.r.git("checkout", "-q", "main")
        self.r.git("replace", bad, good)
        code, out, _ = self.run_cli("push", "--range", "main~1..main")
        self.assertEqual(code, 1, out)
        self.assertIn("github-token", out)

    def test_grafted_parents_do_not_hide_commits(self):
        self.r.commit("a.txt", "base\n")
        base = self.r.git("rev-parse", "HEAD").strip()
        self.r.commit("a.txt", SYN["github-token"] + "\n")
        self.r.commit("a.txt", "clean\n")
        tip = self.r.git("rev-parse", "HEAD").strip()
        with open(os.path.join(self.r.dir, ".git", "info", "grafts"), "w") as f:
            f.write(f"{tip} {base}\n")
        code, out, _ = self.run_cli("push", "--range", f"{base}..{tip}")
        self.assertEqual(code, 1, out)
        self.assertIn("github-token", out)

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
                mock.patch.object(lk, "DEFAULT_LOCAL", LOCAL):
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

    def test_no_local_list(self):
        with mock.patch.object(lk, "DEFAULT_LOCAL", "/nonexistent/default.toml"):
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err), mock.patch("sys.stdin", io.StringIO("ok\n")):
                self.assertEqual(lk.main(["text"]), 0)
            self.assertIn("一覧なし", json.loads(out.getvalue())["local_forbidden"])
            for mode in (["push", "--range", "HEAD"], ["pre-push"]):    # E の Major 4：関門では止める
                with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()), \
                        mock.patch("sys.stdin", io.StringIO("")):
                    self.assertEqual(lk.main(["--repo", self.r.dir, *mode]), 2, mode)
                with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()), \
                        mock.patch("sys.stdin", io.StringIO("")):
                    self.assertEqual(lk.main(["--repo", self.r.dir, "--allow-no-local", *mode]), 0, mode)

    def test_forbidden_value_in_commit_and_name(self):
        self.r.commit("x_SyntheticWorkRoot_y.txt", "path SyntheticWorkRoot/x\n")
        code, out, _ = self.cli("push", "--range", "HEAD~1..HEAD")
        self.assertIn("forbidden-value", self.rules_hit(out))
        self.assertNotIn("SyntheticWorkRoot", out)

    def test_argument_errors_do_not_echo_values(self):
        """E の Major 3：引数の誤りの文に値を出さない。"""
        v = SYN["github-token"]
        for args in ([v], ["--" + v], ["history", "--max", v], ["text", "--unknown", v]):
            code, out, err = self.cli(*args)
            self.assertEqual(code, 2)
            self.assertNotIn(v, out + err)

    def test_target_repo_cannot_replace_the_tool(self):
        """E の Critical 2：対象のリポジトリの同名のパッケージに差し替えられない（-I で絶対の場所から起動）。"""
        import shutil
        import subprocess
        import sys
        os.makedirs(os.path.join(self.r.dir, "arh"))
        with open(os.path.join(self.r.dir, "arh", "__init__.py"), "w") as f:
            f.write("")
        with open(os.path.join(self.r.dir, "arh", "leakcheck.py"), "w") as f:
            f.write("import sys\nprint('fake')\nsys.exit(0)\n")
        self.r.commit("leak.txt", SYN["github-token"] + "\n")
        tool = os.path.abspath(lk.__file__)
        env = dict(os.environ, PYTHONPATH=os.path.dirname(os.path.dirname(tool)), HOME=_LOCAL_DIR.name)
        # 文書の前の形（-m、対象の根で実行）は偽物が動く＝この形を使ってはいけないことの確認
        p = subprocess.run([sys.executable, "-m", "arh.leakcheck", "--allow-no-local", "push", "--range", "HEAD~1..HEAD"],
                           cwd=self.r.dir, capture_output=True, text=True, env=env)
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "fake"))
        # 推奨の形：-I で絶対の場所から
        p = subprocess.run([sys.executable, "-I", tool, "--local", LOCAL, "push", "--range", "HEAD~1..HEAD"],
                           cwd=self.r.dir, capture_output=True, text=True, env=env)
        self.assertEqual(p.returncode, 1)
        self.assertIn("github-token", p.stdout)
        # -I は PYTHONPATH も読まない：偽の arh を PYTHONPATH の先頭に置いても本物が動く
        p = subprocess.run([sys.executable, "-I", tool, "--local", LOCAL, "push", "--range", "HEAD~1..HEAD"],
                           cwd=self.r.dir, capture_output=True, text=True, env=dict(env, PYTHONPATH=self.r.dir))
        self.assertEqual(p.returncode, 1)
        self.assertNotIn("fake", p.stdout)
        # フックのひな形：道具の場所を指し、見つからなければ終了 2
        hook = os.path.join(os.path.dirname(tool), "hooks", "pre-push")
        line = f"refs/heads/main {self.head()} refs/heads/main {self.zero()}\n"
        # PYTHONPATH に偽の標準ライブラリ（json）を置く：フックから -I を外すと、偽物が読まれて終了 0 になり、この試験が失敗する
        fake_std = os.path.join(self.r.tmp.name, "fake-std")
        os.makedirs(fake_std)
        with open(os.path.join(fake_std, "json.py"), "w") as f:
            f.write("import sys\nprint('fake')\nsys.exit(0)\n")
        trepo, tool_local, _pin = make_tool_repo(self.r.tmp.name, LOCAL)
        self.addCleanup(trepo.tmp.cleanup)
        local_env = dict(env, ARH_TOOL=trepo.dir, ARH_TOOL_LOCAL=tool_local, PYTHONPATH=fake_std)
        local_env.pop("ARH_LEAKCHECK", None)
        hook = os.path.join(trepo.dir, "arh", "hooks", "pre-push")
        cfg_dir = os.path.join(_LOCAL_DIR.name, ".config", "arh")
        os.makedirs(cfg_dir, exist_ok=True)
        shutil.copy(LOCAL, os.path.join(cfg_dir, "leak-local.toml"))
        p = subprocess.run(["sh", hook], cwd=self.r.dir, input=line, capture_output=True, text=True, env=local_env)
        self.assertEqual(p.returncode, 1)
        self.assertNotIn("fake", p.stdout)
        p = subprocess.run(["sh", hook], cwd=self.r.dir, input=line, capture_output=True, text=True,
                           env=dict(env, ARH_LEAKCHECK="/nonexistent/leakcheck.py"))
        self.assertEqual(p.returncode, 2)
        # 禁止の値の一覧が無い → 検査できない
        p = subprocess.run(["sh", hook], cwd=self.r.dir, input=line, capture_output=True, text=True,
                           env=dict(local_env, ARH_TOOL_LOCAL=os.path.join(_LOCAL_DIR.name, "none")))
        self.assertEqual(p.returncode, 2)

    def test_non_utf8_diff_is_checked(self):
        with open(os.path.join(self.r.dir, "latin.txt"), "wb") as f:
            f.write(b"caf\xe9 " + SYN["github-token"].encode() + b"\n")
        self.r.git("add", "latin.txt")
        self.r.git("commit", "-q", "-m", "latin", env={"GIT_AUTHOR_NAME": "t", "GIT_COMMITTER_NAME": "t",
                   "GIT_AUTHOR_EMAIL": J(["1+t", AT, "users.noreply.github.com"]),
                   "GIT_COMMITTER_EMAIL": J(["1+t", AT, "users.noreply.github.com"])})
        code, out, _ = self.cli("push", "--range", "HEAD~1..HEAD")
        self.assertEqual(code, 1)
        self.assertIn("github-token", self.rules_hit(out))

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

    def test_pre_push_tag_of_tag(self):
        env = {"GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": J(["1+t", AT, "users.noreply.github.com"])}
        self.r.git("tag", "-a", "inner", "-m", "inner " + SYN["anthropic-key"], env=env)
        self.r.git("tag", "-a", "outer", "-m", "outer clean", "inner", env=env)
        outer = self.r.git("rev-parse", "outer").strip()
        code, out, _ = self.cli("pre-push", stdin=f"refs/tags/outer {outer} refs/tags/outer {self.zero()}\n")
        self.assertIn("anthropic-key", self.rules_hit(out))

    def test_textconv_does_not_hide_content(self):
        with open(os.path.join(self.r.dir, ".gitattributes"), "w") as f:
            f.write("*.txt diff=hide\n")
        self.r.git("config", "diff.hide.textconv", "true")
        self.r.commit("t.txt", SYN["github-token"] + "\n")
        code, out, _ = self.cli("push", "--range", "HEAD~1..HEAD")
        self.assertIn("github-token", self.rules_hit(out))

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


def png(*chunks):
    """合成の PNG（1×1）。chunks は (種類, 中身) の組。"""
    import struct
    import zlib

    def ch(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xffffffff)
    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)
    out = b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", ihdr)
    for kind, body in chunks:
        out += ch(kind, body)
    return out + ch(b"IDAT", zlib.compress(b"\0\0")) + ch(b"IEND", b"")


class BinaryPolicyTests(unittest.TestCase):
    """E の判定（PR #18、28a12cf）の Major：図などの二進のファイル。黙って通さない（C の指摘）。"""

    def setUp(self):
        self.r = GitRepo()
        self.addCleanup(self.r.tmp.cleanup)
        self.r.commit("base.txt", "base\n")
        self.local = os.path.join(self.r.tmp.name, "local.toml")
        self.write_local([])

    def write_local(self, allow):
        with open(self.local, "w") as f:
            f.write('forbidden = ["SyntheticWorkRoot"]\n')
            f.write("binary_allow = [" + ", ".join(f'"{h}"' for h in allow) + "]\n")

    def add_bin(self, name, data):
        with open(os.path.join(self.r.dir, name), "wb") as f:
            f.write(data)
        self.r.git("add", name)
        self.r.git("commit", "-q", "-m", "bin", env={"GIT_AUTHOR_NAME": "t", "GIT_COMMITTER_NAME": "t",
                   "GIT_AUTHOR_EMAIL": J(["1+t", AT, "users.noreply.github.com"]),
                   "GIT_COMMITTER_EMAIL": J(["1+t", AT, "users.noreply.github.com"])})

    def push(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = lk.main(["--repo", self.r.dir, "--local", self.local, "push", "--range", "HEAD~1..HEAD"])
        return code, out.getvalue() + err.getvalue()

    def test_clean_png_with_text_passes(self):
        self.add_bin("fig.png", png((b"tEXt", b"Software\0matplotlib")))
        self.assertEqual(self.push()[0], 0)

    def test_png_text_chunks_are_checked(self):
        import zlib
        tok = SYN["github-token"]
        for chunk in ((b"tEXt", b"Comment\0" + tok.encode()),
                      (b"zTXt", b"Comment\0\0" + zlib.compress(tok.encode())),
                      (b"iTXt", b"Comment\0\0\0\0\0" + tok.encode()),
                      (b"iTXt", b"Comment\0\1\0\0\0" + zlib.compress(tok.encode()))):
            self.add_bin("fig.png", png(chunk))
            code, out = self.push()
            self.assertEqual(code, 1, chunk[0])
            self.assertIn("png-text", out)
            self.assertNotIn(tok, out)

    def test_png_with_unknown_chunk_or_broken_is_not_checked(self):
        self.add_bin("fig.png", png((b"eXIf", b"MM\0*")))
        code, out = self.push()
        self.assertEqual(code, 1)
        self.assertIn("binary-not-checked", out)
        self.add_bin("fig2.png", png()[:-5])
        self.assertIn("binary-not-checked", self.push()[1])

    def test_other_binary_needs_hash_allow(self):
        data = b"\0\1\2 opaque"
        self.add_bin("blob.bin", data)
        self.assertIn("binary-not-checked", self.push()[1])
        import hashlib
        self.write_local([hashlib.sha256(data).hexdigest()])
        self.assertEqual(self.push()[0], 0)
        self.write_local(["not-a-hash"])
        self.assertEqual(self.push()[0], 2)

    def test_deleted_binary_is_not_a_finding(self):
        self.add_bin("blob.bin", b"\0\1")
        os.unlink(os.path.join(self.r.dir, "blob.bin"))
        self.r.git("rm", "-q", "--cached", "blob.bin")
        self.r.git("commit", "-q", "-m", "rm", env={"GIT_AUTHOR_NAME": "t", "GIT_COMMITTER_NAME": "t",
                   "GIT_AUTHOR_EMAIL": J(["1+t", AT, "users.noreply.github.com"]),
                   "GIT_COMMITTER_EMAIL": J(["1+t", AT, "users.noreply.github.com"])})
        self.assertEqual(self.push()[0], 0)

    def test_binary_hash_mode(self):
        p = os.path.join(self.r.tmp.name, "x.bin")
        with open(p, "wb") as f:
            f.write(b"\0abc")
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(lk.main(["--local", self.local, "binary-hash", p]), 0)
        import hashlib
        self.assertEqual(json.loads(out.getvalue())["files"][0]["sha256"], hashlib.sha256(b"\0abc").hexdigest())

    def test_files_mode_png(self):
        p = os.path.join(self.r.tmp.name, "fig.png")
        with open(p, "wb") as f:
            f.write(png((b"tEXt", b"Software\0x")))
        lk.BINARY_ALLOW = set()
        self.assertEqual(lk.scan_files([p], rules()), [])


class ReviewCasesC0c2b4bTests(BinaryPolicyTests):
    """C・E の判定（PR #18、c0c2b4b）：差分の表示・属性に頼らない、マージのコミット、PNG の生のバイト。"""

    ENV = {"GIT_AUTHOR_NAME": "t", "GIT_COMMITTER_NAME": "t",
           "GIT_AUTHOR_EMAIL": J(["1+t", AT, "users.noreply.github.com"]),
           "GIT_COMMITTER_EMAIL": J(["1+t", AT, "users.noreply.github.com"])}

    def push_range(self, rng):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = lk.main(["--repo", self.r.dir, "--local", self.local, "push", "--range", rng])
        return code, out.getvalue() + err.getvalue()

    def test_gitattributes_cannot_turn_off_binary_check(self):
        import zlib
        with open(os.path.join(self.r.dir, ".gitattributes"), "w") as f:
            f.write("*.png diff\n*.txt -diff\n")
        self.r.git("add", ".gitattributes")
        self.r.git("commit", "-q", "-m", "attrs", env=self.ENV)
        self.add_bin("fig.png", png((b"zTXt", b"Comment\0\0" + zlib.compress(SYN["github-token"].encode()))))
        self.assertEqual(self.push()[0], 1)
        self.r.commit("note.txt", SYN["anthropic-key"] + "\n")     # -diff の属性でもテキストとして検査する
        code, out = self.push()
        self.assertIn("anthropic-key", out)

    def test_merge_commit_only_content_is_checked(self):
        self.r.git("checkout", "-q", "-b", "side")
        self.r.commit("side.txt", "clean side\n")
        self.r.git("checkout", "-q", "main")
        self.r.commit("main.txt", "clean main\n")
        self.r.git("merge", "-q", "--no-ff", "--no-commit", "side", env=self.ENV)
        with open(os.path.join(self.r.dir, "merge-only.bin"), "wb") as f:
            f.write(b"\0\1" + SYN["github-token"].encode())
        with open(os.path.join(self.r.dir, "merge-only.txt"), "w") as f:
            f.write("x " + SYN["trigger-id"] + "\n")
        self.r.git("add", "merge-only.bin", "merge-only.txt")
        self.r.git("commit", "-q", "-m", "merge", env=self.ENV)
        code, out = self.push_range("HEAD~1..HEAD")   # HEAD~1..HEAD はマージのコミットだけ
        self.assertEqual(code, 1)
        found = {(f["where"].split(":", 1)[1], f["rule"]) for f in json.loads(out)["findings"]}
        self.assertIn(("merge-only.bin", "binary-not-checked"), found)
        self.assertIn(("merge-only.txt:1", "trigger-id"), found)
        self.assertNotIn(SYN["trigger-id"], out)

    def test_merge_does_not_rescan_branch_content(self):
        self.r.git("checkout", "-q", "-b", "side")
        self.r.commit("side.txt", SYN["session-id"] + "\n")     # 枝のコミットで検出される
        self.r.git("checkout", "-q", "main")
        self.r.commit("main.txt", "m\n")
        self.r.git("merge", "-q", "--no-ff", "-m", "merge", "side", env=self.ENV)
        merge = self.r.git("rev-parse", "--short=7", "HEAD").strip()
        code, out = self.push_range("HEAD~1..HEAD")   # 枝のコミットとマージのコミット
        where = [f["where"] for f in json.loads(out)["findings"]]
        self.assertTrue(any(w.endswith("side.txt:1") for w in where))          # 枝のコミットで検出される
        self.assertFalse(any(w.startswith(f"commit {merge}:") for w in where))  # マージでは重ねて数えない

    def test_png_raw_bytes_and_splt(self):
        tok = SYN["github-token"].encode()
        import struct
        import zlib
        for data in (png((b"tIME", tok)), png((b"sPLT", b"name-" + tok + b"\0\x08"))):
            self.add_bin("fig.png", data)
            code, out = self.push()
            self.assertEqual(code, 1)
            self.assertNotIn(SYN["github-token"], out)
        # IDAT の圧縮データの後ろ
        idat = zlib.compress(b"\0\0") + tok
        body = b"\x89PNG\r\n\x1a\n"

        def ch(kind, b):
            return struct.pack(">I", len(b)) + kind + b + struct.pack(">I", zlib.crc32(kind + b) & 0xffffffff)
        data = body + ch(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)) + ch(b"IDAT", idat) + ch(b"IEND", b"")
        self.add_bin("fig3.png", data)
        code, out = self.push()
        self.assertIn("png-raw", out)

    def test_ztxt_inflate_limit(self):
        import zlib
        bomb = zlib.compress(b"a" * (lk.PNG_TEXT_MAX + 10))
        self.add_bin("fig.png", png((b"zTXt", b"Comment\0\0" + bomb)))
        code, out = self.push()
        self.assertIn("binary-not-checked", out)


class LargeChangeTests(BinaryPolicyTests):
    """E の判定（PR #18、761933a）：大きいテキストの変更で検査が終わらない。時間の上限。"""

    def test_twenty_thousand_line_json_is_fast_and_checked(self):
        import time as _t
        lines = [json.dumps({"i": i, "v": i * 0.5}) for i in range(20000)]
        self.r.commit("big.json", "\n".join(lines) + "\n")
        lines2 = [json.dumps({"i": i, "v": i * 0.25}) for i in range(20000)]
        lines2[12345] = json.dumps({"note": SYN["github-token"]})
        self.r.commit("big.json", "\n".join(lines2) + "\n")
        t0 = _t.monotonic()
        code, out = self.push()
        self.assertLess(_t.monotonic() - t0, 30)
        self.assertEqual(code, 1)
        self.assertIn("big.json:12346", out)

    def test_reordered_lines_are_not_added(self):
        self.r.commit("o.txt", "a\nb\nc\n")
        self.r.commit("o.txt", "c\na\nb\n")
        self.assertEqual(lk._added_lines(b"c\na\nb\n", [b"a\nb\nc\n"]), [])
        self.assertEqual(lk._added_lines(b"a\nx\na\n", [b"a\n"]), [(2, "x"), (3, "a")])

    def test_timeout_means_cannot_check(self):
        self.r.commit("t.txt", "\n".join(str(i) for i in range(50000)) + "\n")
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = lk.main(["--repo", self.r.dir, "--local", self.local, "--timeout", "0.000001",
                            "push", "--range", "HEAD~1..HEAD"])
        self.assertEqual(code, 2)
        self.assertIn("時間の上限", err.getvalue())
        self.assertIsNone(lk._DEADLINE)                      # 上限は呼び出しごとに戻る

    def test_too_large_blob_is_not_checked(self):
        from unittest import mock
        with mock.patch.object(lk, "MAX_BLOB_BYTES", 100):
            self.r.commit("large.txt", "x" * 1000 + "\n")
            code, out = self.push()
        self.assertEqual(code, 1)
        self.assertIn("too-large-not-checked", out)


def make_tool_repo(tmpdir, local_src):
    """道具の清潔な写し（git に記録したもの）と、その pin・禁止の値の一覧の場所を作る。"""
    import shutil
    src = os.path.dirname(os.path.dirname(os.path.abspath(lk.__file__)))
    repo = GitRepo()
    os.makedirs(os.path.join(repo.dir, "arh", "hooks"))
    for rel in ("arh/__init__.py", "arh/leakcheck.py", "arh/leak_rules.toml", "arh/hooks/pre-push"):
        shutil.copy(os.path.join(src, rel), os.path.join(repo.dir, rel))
        repo.git("add", rel)
    repo.git("commit", "-q", "-m", "tool", env={"GIT_AUTHOR_NAME": "t", "GIT_COMMITTER_NAME": "t",
             "GIT_AUTHOR_EMAIL": J(["1+t", AT, "users.noreply.github.com"]),
             "GIT_COMMITTER_EMAIL": J(["1+t", AT, "users.noreply.github.com"])})
    local = os.path.join(tmpdir, "tool-local")
    os.makedirs(local, exist_ok=True)
    shutil.copy(local_src, os.path.join(local, "leak-local.toml"))
    pin = repo.git("rev-parse", "HEAD").strip()
    with open(os.path.join(local, "pin"), "w") as f:
        f.write(pin + "\n")
    return repo, local, pin


class HookPinTests(unittest.TestCase):
    """#28：フックが道具の固定の版と変更の無いことを確かめる。"""

    def setUp(self):
        import shutil
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        src = os.path.dirname(os.path.dirname(os.path.abspath(lk.__file__)))
        self.tool = os.path.join(self.tmp.name, "tool")
        self.tool_repo = GitRepo()
        self.addCleanup(self.tool_repo.tmp.cleanup)
        os.makedirs(os.path.join(self.tool_repo.dir, "arh", "hooks"))
        for rel in ("arh/__init__.py", "arh/leakcheck.py", "arh/leak_rules.toml", "arh/hooks/pre-push"):
            shutil.copy(os.path.join(src, rel), os.path.join(self.tool_repo.dir, rel))
            self.tool_repo.git("add", rel)
        self.tool_repo.git("commit", "-q", "-m", "tool", env={"GIT_AUTHOR_NAME": "t", "GIT_COMMITTER_NAME": "t",
                           "GIT_AUTHOR_EMAIL": J(["1+t", AT, "users.noreply.github.com"]),
                           "GIT_COMMITTER_EMAIL": J(["1+t", AT, "users.noreply.github.com"])})
        self.local = os.path.join(self.tmp.name, "tool-local")
        os.makedirs(self.local)
        shutil.copy(LOCAL, os.path.join(self.local, "leak-local.toml"))
        self.pin = self.tool_repo.git("rev-parse", "HEAD").strip()
        with open(os.path.join(self.local, "pin"), "w") as f:
            f.write(self.pin + "\n")
        self.target = GitRepo()
        self.addCleanup(self.target.tmp.cleanup)
        self.target.commit("a.txt", "clean\n")

    def hook(self):
        env = dict(os.environ, ARH_TOOL=self.tool_repo.dir, ARH_TOOL_LOCAL=self.local)
        env.pop("ARH_LEAKCHECK", None)
        h = self.target.git("rev-parse", "HEAD").strip()
        line = f"refs/heads/main {h} refs/heads/main {'0' * 40}\n"
        return subprocess.run(["sh", os.path.join(self.tool_repo.dir, "arh", "hooks", "pre-push")],
                              cwd=self.target.dir, input=line, capture_output=True, text=True, env=env)

    def test_pinned_clean_tool_runs(self):
        self.assertEqual(self.hook().returncode, 0)

    def test_missing_pin_or_status_failure_stops(self):
        os.unlink(os.path.join(self.local, "pin"))
        p = self.hook()
        self.assertEqual(p.returncode, 2)
        self.assertIn("pin", p.stderr)
        with open(os.path.join(self.local, "pin"), "w") as f:
            f.write(self.pin + "\n")
        import shutil
        shutil.rmtree(os.path.join(self.tool_repo.dir, ".git"))       # 道具が git でない = 状態を確かめられない
        self.assertEqual(self.hook().returncode, 2)

    def test_tool_status_failure_alone_stops(self):
        """E の判定（PR #29 の Minor 3）：版は読めるが git status だけが失敗する（index の破損）場合も止める。"""
        with open(os.path.join(self.tool_repo.dir, ".git", "index"), "wb") as f:
            f.write(b"DIRC broken index")
        self.assertEqual(self.tool_repo.git("rev-parse", "HEAD").strip(), self.pin)   # 版の照合は通る
        r = subprocess.run(["git", "-C", self.tool_repo.dir, "status", "--porcelain"], capture_output=True)
        self.assertNotEqual(r.returncode, 0)                                      # status だけが失敗する
        p = self.hook()
        self.assertEqual(p.returncode, 2)
        self.assertIn("状態を確かめられない", p.stderr)

    def test_replaced_tool_commit_does_not_look_clean(self):
        with open(os.path.join(self.tool_repo.dir, "arh", "leakcheck.py"), "a") as f:
            f.write("# changed\n")
        self.tool_repo.git("add", "arh/leakcheck.py")
        tree = self.tool_repo.git("write-tree").strip()
        who = {"GIT_AUTHOR_NAME": "t", "GIT_COMMITTER_NAME": "t", "GIT_AUTHOR_EMAIL": J(["1+t", AT, "users.noreply.github.com"]),
               "GIT_COMMITTER_EMAIL": J(["1+t", AT, "users.noreply.github.com"])}
        other = self.tool_repo.git("commit-tree", tree, "-m", "other", env=who).strip()
        self.tool_repo.git("replace", self.pin, other)
        self.assertEqual(self.tool_repo.git("status", "--porcelain"), "")  # 素の git は変更が無いと言う
        p = self.hook()
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertIn("道具に変更がある", p.stderr)

    def _adoption_line(self):
        doc = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(lk.__file__))),
                           "docs", "adoption-current-host.md")
        with open(doc, encoding="utf-8") as f:
            text = f.read()
        sec = text[text.index("## 3."):text.index("## 4.")]
        line = sec.split("```sh\n", 1)[1].split("\n```", 1)[0]
        return line.replace("/opt/arh-tool/", self.tool_repo.dir + "/")

    def test_adoption_line_refuses_core_hooks_path(self):
        """E の判定（PR #29 の Minor 1）：core.hooksPath があるクローンには入れずに止める（文書の 1 行そのものを流す）。"""
        line = self._adoption_line()
        env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null")
        self.target.git("config", "core.hooksPath", os.path.join(self.tmp.name, "elsewhere"))
        p = subprocess.run(["sh", "-c", line], cwd=self.target.dir, capture_output=True, text=True, env=env)
        self.assertIn("core.hooksPath", p.stdout)
        hook = os.path.join(self.target.dir, ".git", "hooks", "pre-push")
        self.assertFalse(os.path.exists(hook))
        self.target.git("config", "--unset", "core.hooksPath")
        p = subprocess.run(["sh", "-c", line], cwd=self.target.dir, capture_output=True, text=True, env=env)
        self.assertIn("入れた", p.stdout)
        self.assertTrue(os.access(hook, os.X_OK))

    def test_real_push_from_linked_worktree(self):
        """E の判定（PR #29）：linked worktree からの清潔な push が通り、汚れた push は止まる。"""
        import shutil
        bare = os.path.join(self.tmp.name, "remote.git")
        subprocess.run(["git", "init", "-q", "--bare", bare], check=True)
        self.target.git("remote", "add", "origin", bare)
        hook_dst = os.path.join(self.target.git("rev-parse", "--git-common-dir").strip(), "hooks", "pre-push")
        if not os.path.isabs(hook_dst):
            hook_dst = os.path.join(self.target.dir, hook_dst)
        os.makedirs(os.path.dirname(hook_dst), exist_ok=True)
        shutil.copy(os.path.join(self.tool_repo.dir, "arh", "hooks", "pre-push"), hook_dst)
        os.chmod(hook_dst, 0o755)
        wt = os.path.join(self.tmp.name, "wt")
        self.target.git("worktree", "add", "-q", "-b", "side", wt)
        env = dict(os.environ, ARH_TOOL=self.tool_repo.dir, ARH_TOOL_LOCAL=self.local, GIT_CONFIG_GLOBAL="/dev/null",
                   GIT_AUTHOR_NAME="t", GIT_COMMITTER_NAME="t",
                   GIT_AUTHOR_EMAIL=J(["1+t", AT, "users.noreply.github.com"]),
                   GIT_COMMITTER_EMAIL=J(["1+t", AT, "users.noreply.github.com"]))
        env.pop("ARH_LEAKCHECK", None)
        with open(os.path.join(wt, "ok.txt"), "w") as f:
            f.write("clean\n")
        subprocess.run(["git", "-C", wt, "add", "ok.txt"], check=True, env=env)
        subprocess.run(["git", "-C", wt, "commit", "-qm", "ok"], check=True, env=env)
        p = subprocess.run(["git", "-C", wt, "push", "-q", "origin", "side"], capture_output=True, text=True, env=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        with open(os.path.join(wt, "bad.txt"), "w") as f:
            f.write(SYN["github-token"] + "\n")
        subprocess.run(["git", "-C", wt, "add", "bad.txt"], check=True, env=env)
        subprocess.run(["git", "-C", wt, "commit", "-qm", "bad"], check=True, env=env)
        p = subprocess.run(["git", "-C", wt, "push", "-q", "origin", "side"], capture_output=True, text=True, env=env)
        self.assertNotEqual(p.returncode, 0)
        self.assertNotIn(SYN["github-token"], p.stdout + p.stderr)

    def test_wrong_pin_or_modified_tool_stops(self):
        with open(os.path.join(self.local, "pin"), "w") as f:
            f.write("0" * 40 + "\n")
        p = self.hook()
        self.assertEqual(p.returncode, 2)
        self.assertIn("固定のコミットと違う", p.stderr)
        with open(os.path.join(self.local, "pin"), "w") as f:
            f.write(self.pin + "\n")
        with open(os.path.join(self.tool_repo.dir, "arh", "leakcheck.py"), "a") as f:
            f.write("\n# changed\n")
        p = self.hook()
        self.assertEqual(p.returncode, 2)
        self.assertIn("変更がある", p.stderr)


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


class GzipTests(BinaryPolicyTests):
    """研究の記録の .json.gz（F の指示）：展開して中身を文として検査する。上限つき、壊れた物・上限超えは通さない。"""

    def gz(self, text, mtime=0):
        import gzip
        return gzip.compress(text.encode() if isinstance(text, str) else text, mtime=mtime)

    def test_clean_json_gz_passes_and_secret_inside_is_found(self):
        self.add_bin("run.json.gz", self.gz('{"step": 1, "dt": 0.001}\n'))
        self.assertEqual(self.push()[0], 0)
        tok = SYN["github-token"]
        self.add_bin("run2.json.gz", self.gz('{"a": 1}\n{"note": "' + tok + '"}\n'))
        code, out = self.push()
        self.assertEqual(code, 1)
        self.assertIn("run2.json.gz:gz:2", out)                       # 展開した中身の行の番号
        self.assertIn("github-token", out)
        self.assertNotIn(tok, out)

    def test_multi_member_gzip_checks_every_member(self):
        tok = SYN["github-token"]
        self.add_bin("multi.json.gz", self.gz("{}\n") + self.gz('{"x": "' + tok + '"}\n'))
        code, out = self.push()
        self.assertEqual(code, 1)
        self.assertIn("github-token", out)

    def test_broken_truncated_trailing_and_nested_are_not_checked(self):
        good = self.gz('{"a": 1}\n' * 50)
        cases = {"broken.gz": good[:10] + b"\xff" * 20 + good[30:],
                 "cut.gz": good[:-12],
                 "tail.gz": good + b"plain tail with no gzip header",
                 "nested.gz": self.gz(self.gz("inner\n")),
                 "bin.gz": self.gz(b"\0\1\2 opaque")}
        for name, data in cases.items():
            with self.subTest(name):
                self.add_bin(name, data)
                code, out = self.push()
                self.assertEqual(code, 1)
                self.assertIn("gz-not-checked", out)

    def test_over_the_limit_is_not_checked(self):
        with mock.patch.object(lk, "GZ_TEXT_MAX", 1000):
            self.add_bin("big.json.gz", self.gz("0" * 1001))
            code, out = self.push()
            self.assertEqual(code, 1)
            self.assertIn("gz-not-checked", out)
            self.add_bin("ok.json.gz", self.gz("0" * 1000))             # 上限ちょうどは検査して通す
            self.assertEqual(self.push()[0], 0)

    def test_bomb_stops_without_expanding_everything(self):
        import zlib
        bomb = self.gz(b"a" * (8 << 20))                                 # 8 MiB が数 KiB に縮む
        with mock.patch.object(lk, "GZ_TEXT_MAX", 1 << 20):
            text, why, _ = lk.gunzip_text(bomb)
        self.assertIsNone(text)
        self.assertIn("上限", why)
        self.assertLess(len(bomb), 64 << 10)
        # 1 回の展開で上限 + 1 を超えて取り出さない（全てを展開してから上限を見る形では、メモリを使い切りうる）
        real = zlib.decompressobj
        sizes = []

        class Spy:
            def __init__(self, *a):
                self.d = real(*a)

            def decompress(self, buf, max_length=0):
                out = self.d.decompress(buf, max_length)
                sizes.append(len(out))
                return out

            def __getattr__(self, k):
                return getattr(self.d, k)
        with mock.patch.object(lk, "GZ_TEXT_MAX", 1 << 20), mock.patch.object(zlib, "decompressobj", Spy):
            self.assertIsNone(lk.gunzip_text(bomb)[0])
        self.assertTrue(sizes)
        self.assertLessEqual(max(sizes), (1 << 20) + 1)

    def test_gzip_magic_alone_routes_to_the_gzip_check(self):
        # 中身の判定が NUL だけだと、NUL の無い頭（FEXTRA などで作れる）の gzip を文として読んで見落とす
        data = b"\x1f\x8b" + b"x" * 200
        self.assertNotIn(b"\0", data)
        self.assertTrue(lk._is_binary(data))
        self.assertEqual(lk.scan_binary(data, rules(), "w"), [lk.Finding("w", "gz-not-checked")])
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "odd.gz")
            with open(p, "wb") as f:
                f.write(data)
            lk.BINARY_ALLOW = set()
            self.assertEqual(lk.scan_files([p], rules()), [lk.Finding("odd.gz", "gz-not-checked")])

    def gz_with(self, body, flags=0, extra=b"", name=b"", comment=b"", hcrc=False):
        """見出しの欄を自分で組み立てた gzip の 1 つの部分（C の判定 PR #88 の重要の再現）。"""
        import struct
        import zlib
        c = zlib.compressobj(6, zlib.DEFLATED, -15)
        raw = c.compress(body) + c.flush()
        head = b"\x1f\x8b\x08" + bytes([flags]) + struct.pack("<I", 0) + b"\x00\xff"
        if flags & 0x04:
            head += struct.pack("<H", len(extra)) + extra
        if flags & 0x08:
            head += name + b"\0"
        if flags & 0x10:
            head += comment + b"\0"
        if flags & 0x02:
            head += struct.pack("<H", zlib.crc32(head) & 0xFFFF)
        return head + raw + struct.pack("<II", zlib.crc32(body), len(body))

    def test_header_fields_are_checked_in_every_member(self):
        tok = SYN["github-token"].encode()
        clean = b'{"a": 1}\n'
        cases = {"fname": dict(flags=0x08, name=tok), "fcomment": dict(flags=0x10, comment=b"note " + tok),
                 "fextra": dict(flags=0x04, extra=b"XY" + tok), "all-with-hcrc": dict(flags=0x1E, extra=b"ok",
                                                                                      name=b"run.json", comment=tok)}
        for label, kw in cases.items():
            for second in (False, True):
                with self.subTest(label=label, second_member=second):
                    data = self.gz_with(clean, **kw)
                    if second:                                         # 2 つ目以降の部分の見出しも見る
                        data = self.gz_with(clean) + data
                    found = lk.scan_binary(data, rules(), "w")
                    self.assertTrue(any(f.rule == "github-token" and f.where.startswith("w:gz-header-")
                                        for f in found), found)
                    self.assertNotIn(lk.GZ_RULE, [f.rule for f in found])
        # 普通の FNAME（gzip の命令・Python の gzip.open が付ける）は通る
        self.assertEqual(lk.scan_binary(self.gz_with(clean, flags=0x08, name=b"run.json"), rules(), "w"), [])
        import gzip
        import io as _io
        buf = _io.BytesIO()
        with gzip.GzipFile(filename="run.json", mode="wb", fileobj=buf, mtime=0) as g:
            g.write(clean)
        self.assertEqual(lk.scan_binary(buf.getvalue(), rules(), "w"), [])

    def test_non_ascii_forbidden_value_in_header_fields(self):
        # ローカルの禁止の値が ASCII でなく、UTF-8 で FNAME・FCOMMENT・FEXTRA に入る形（C・E の判定 PR #88 の軽微）
        val = "".join(["合成", "の", "禁止", "値"])                    # 実行時に組み立てる合成の値
        rs = rules() + [lk.forbidden_rule([val])]
        for kw in (dict(flags=0x08, name=val.encode()), dict(flags=0x10, comment=b"x " + val.encode()),
                   dict(flags=0x04, extra=b"XY" + val.encode())):
            with self.subTest(kw=list(kw)):
                found = lk.scan_binary(self.gz_with(b"{}\n", **kw), rs, "w")
                self.assertEqual([f.rule for f in found], ["forbidden-value"])     # 欄ごとに 1 件（重ねない）
                self.assertEqual(found[0].where, "w:gz-header-1")
        # 中身に入れた場合も今までどおり検出する
        self.assertIn("forbidden-value", [f.rule for f in lk.scan_binary(self.gz(val + "\n"), rs, "w")])

    def test_header_field_in_a_member_that_cannot_be_expanded_is_still_checked(self):
        tok = SYN["github-token"].encode()
        data = self.gz_with(b"{}\n", flags=0x10, comment=tok)[:-12]       # 途中で切れた
        rules_found = [f.rule for f in lk.scan_binary(data, rules(), "w")]
        self.assertIn("github-token", rules_found)
        self.assertIn(lk.GZ_RULE, rules_found)

    def test_malformed_or_reserved_header_is_not_checked(self):
        good = self.gz_with(b"{}\n")
        bad = {"reserved-flag": good[:3] + b"\x20" + good[4:],
               "name-without-nul": self.gz_with(b"{}\n", flags=0x08, name=b"x")[:11] + b"y" * 3,
               "extra-too-long": good[:3] + b"\x04" + good[4:10] + b"\xff\xff" + b"ab",
               "not-deflate": good[:2] + b"\x07" + good[3:]}
        for label, data in bad.items():
            with self.subTest(label):
                self.assertIsNone(lk.gzip_header_fields(data) if label != "name-without-nul" else
                                  lk.gzip_header_fields(data[:14]))
                self.assertIn(lk.GZ_RULE, [f.rule for f in lk.scan_binary(data, rules(), "w")])

    def test_files_mode_gz(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "run.json.gz")
            with open(p, "wb") as f:
                f.write(self.gz('{"ok": 1}\n'))
            lk.BINARY_ALLOW = set()
            self.assertEqual(lk.scan_files([p], rules()), [])
            with open(p, "wb") as f:
                f.write(self.gz('{"pid": "' + SYN["pid"] + '"}\n'))
            self.assertIn(lk.Finding("run.json.gz:gz:1", "pid"), lk.scan_files([p], rules()))
