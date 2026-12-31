"""tools/ops/codex_ask.py の試験。偽の CLI・偽の漏えいの検査・作り物のリポジトリだけ。網に出ない。"""
import fcntl
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(os.path.dirname(HERE), "tools", "ops", "codex_ask.py")

# 偽の codex：呼ばれた事と環境と受け取った字を残し、result.txt を書く。
CODEX = """#!%s
import json, os, sys
d = os.path.dirname(os.path.abspath(__file__))
json.dump(dict(argv=sys.argv[1:], env=sorted(os.environ), text=sys.stdin.read()), open(os.path.join(d, 'called'), 'w'))
if not os.path.exists(os.path.join(d, 'codex.silent')):
    open('result.txt', 'w').write('ok')
"""
# 偽の検査：置き場の leak.json を出す（無ければ落ちる）。
LEAK = """import os, sys
p = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'leak.json')
if not os.path.exists(p):
    sys.exit(2)
print(open(p).read())
"""
CLEAN = {"findings": [], "local_forbidden": "ローカルの禁止の値 3 件"}


class CodexAskTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="arh-codex-ask-")
        self.addCleanup(shutil.rmtree, self.d, True)
        self.repo = self.p("repo")
        self.env = {"PATH": "/usr/bin:/bin", "HOME": self.d, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
                    "OPENAI_API_KEY": "fake", "GH_TOKEN": "fake"}
        os.makedirs(self.repo)
        self.git("init", "-q", "-b", "main")
        self.git("remote", "add", "origin", "https://github.com/t0m0h1r0/ccd-two-phase.git")
        self.write("repo/docs/a.md", "公開の字\n")
        self.write("repo/docs/secret_table.md", "x\n")
        os.symlink("/etc/hostname", self.p("repo/link"))
        self.git("add", "-A")
        self.git("commit", "-qm", "a")
        self.commit = self.git("rev-parse", "HEAD")
        self.git("update-ref", "refs/remotes/origin/main", self.commit)
        self.write("repo/docs/b.md", "まだ main に無い\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "b")
        self.local = self.git("rev-parse", "HEAD")
        self.write("now.md", "- 読まない物｜secret_table｜決め 1｜全役\n- Codex に渡してよい票｜ccd-two-phase#1｜決め 2\n")
        self.write("decisions.md", "| 2027-01-01 | 外へ送る：Codex | 100001 |\n| 2027-01-01 | ほか | 100002 |\n")
        self.write("q.txt", "この字に誤りは在るか。\n")
        self.write("codex", CODEX % sys.executable)
        os.chmod(self.p("codex"), 0o755)
        self.write("leak.py", LEAK)
        self.write("leak.json", json.dumps(CLEAN))

    def p(self, rel):
        return os.path.join(self.d, rel)

    def write(self, rel, text):
        os.makedirs(os.path.dirname(self.p(rel)), exist_ok=True)
        with open(self.p(rel), "w", encoding="utf-8") as f:
            f.write(text)

    def git(self, *a):
        return subprocess.run(["git", "-C", self.repo, "-c", "user.name=t", "-c", "user.email=t@invalid", *a],
                              check=True, capture_output=True, text=True, env=self.env).stdout.strip()

    def call(self, *extra, **kw):
        v = dict(repo=self.repo, commit=self.commit, path="docs/a.md", question=self.p("q.txt"), ticket="ccd-two-phase#1",
                 now=self.p("now.md"), decisions=self.p("decisions.md"), approval="100001", leakcheck=self.p("leak.py"),
                 codex=self.p("codex"), state=self.p("state"))
        v.update(kw)
        args = [x for k, val in v.items() for x in (f"--{k}", val)]
        args += ["--leak-local", self.p("x.toml"), "--codex-home", self.p("chome"), *extra]
        p = subprocess.run([sys.executable, "-I", TOOL, *args], capture_output=True, text=True, timeout=60, env=self.env)
        return p.returncode, p.stdout

    def refused(self, word, **kw):
        code, out = self.call(**kw)
        self.assertEqual(code, 2, out)
        self.assertIn(word, out)
        self.assertFalse(os.path.exists(self.p("called")), out)

    def test_sends_only_what_it_reads_itself(self):
        code, out = self.call()
        self.assertEqual(code, 0, out)
        with open(self.p("called"), encoding="utf-8") as f:
            c = json.load(f)
        self.assertIn("公開の字", c["text"])
        self.assertNotIn("まだ main に無い", c["text"])
        self.assertIn("read-only", c["argv"])
        self.assertNotIn("OPENAI_API_KEY", c["env"])
        self.assertNotIn("GH_TOKEN", c["env"])
        with open(self.p("state/log.jsonl"), encoding="utf-8") as f:
            self.assertEqual([json.loads(x)["event"] for x in f], ["send", "done"])

    def test_dry_run_calls_nothing(self):
        code, out = self.call("--dry-run")
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.exists(self.p("called")))

    def test_approval_and_ticket(self):
        for n in ("100002", "999999", "x"):
            self.refused("承認の行が無い", approval=n)
        self.refused("一覧に無い", ticket="ccd-two-phase#2")
        self.write("now.md", "- Codex に渡してよい票｜ccd-two-phase#1｜決め 2\n")
        self.refused("一覧が読めない")
        os.remove(self.p("now.md"))
        self.refused("読めない")

    def test_source_limits(self):
        self.refused("merge-base", commit=self.local)
        self.refused("40 桁", commit=self.commit[:12])
        self.refused("渡せない道", path="docs/secret_table.md")
        self.refused("渡せない道", path="../now.md")
        self.refused("渡せない道", path="/etc/hostname")
        self.refused("ふつうのファイルでない", path="link")
        self.refused("ふつうのファイルでない", path="docs")
        self.git("remote", "set-url", "origin", self.repo)
        self.refused("公開のリポジトリでない")

    def test_question_limits(self):
        for bad, word in (("Secret_Table の値は", "内部の道"), ("/opt/x を見て", "内部の道"), ("a\n" * 11, "行"), ("", "行")):
            self.write("q.txt", bad)
            self.refused(word)

    def test_leak_check_must_pass(self):
        for body in (json.dumps(dict(CLEAN, findings=["x"])), json.dumps(dict(CLEAN, local_forbidden="ローカルの禁止の値 0 件")),
                     "not json"):
            self.write("leak.json", body)
            self.refused("漏えい")
        os.remove(self.p("leak.json"))
        self.refused("漏えい")

    def test_one_helper_at_a_time(self):
        self.write(".claude/projects/p/s/subagents/x.meta.json", '{"model": "sonnet"}')
        self.write(".claude/projects/p/s/subagents/x.jsonl", "")
        self.refused("Claude の副")
        shutil.rmtree(self.p(".claude"))
        os.makedirs(self.p("state"), exist_ok=True)
        with open(self.p("state/lock"), "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            self.refused("ほかの Codex")

    def test_no_answer(self):
        self.write("codex.silent", "")
        code, out = self.call()
        self.assertEqual(code, 3, out)


if __name__ == "__main__":
    unittest.main()
