"""tools/ops/codex_ask.py の試験。偽の CLI・偽の漏えいの検査・作り物のリポジトリだけ。網に出ない。

道具は呼ぶ側に元を選ばせないので、試験は道具の写しを作り、取り先と家の定数だけを作り物へ差し替えて流す。
"""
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
# 偽の検査：受けた引数を残し、隣の leak.json を出す（無ければ落ちる）。
LEAK = """import json, os, sys
d = os.path.dirname(os.path.abspath(__file__))
json.dump(sys.argv[1:], open(os.path.join(d, 'leak.args'), 'w'))
p = os.path.join(d, 'leak.json')
if not os.path.exists(p):
    sys.exit(2)
print(open(p).read())
"""
CLEAN = {"findings": [], "local_forbidden": "ローカルの禁止の値 3 件"}
ALLOW = "- Codex に渡してよい票｜ccd-two-phase#1｜docs/a.md docs/secret_table.md link docs docs/｜決め 2\n"


class CodexAskTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="arh-codex-ask-")
        self.addCleanup(shutil.rmtree, self.d, True)
        self.repo = self.p("public/ccd-two-phase")
        self.env = {"PATH": "/usr/bin:/bin", "HOME": self.d, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
                    "OPENAI_API_KEY": "fake", "GH_TOKEN": "fake"}
        os.makedirs(self.repo)
        self.git("init", "-q", "-b", "main")
        self.write("public/ccd-two-phase/docs/a.md", "公開の字\n")
        self.write("public/ccd-two-phase/docs/secret_table.md", "x\n")
        os.symlink("/dev/null", os.path.join(self.repo, "link"))
        self.publish("- 読まない物｜secret_table｜決め 1｜全役\n" + ALLOW,
                     "| 2027-01-01 | 外へ送る：Codex | 100001 |\n| 2027-01-01 | ほか | 100002 |\n")
        self.commit = self.git("rev-parse", "HEAD")
        self.write("q.txt", "この字に誤りは在るか。\n")
        self.write("codex", CODEX % sys.executable)
        os.chmod(self.p("codex"), 0o755)
        with open(TOOL, encoding="utf-8") as f:
            text = f.read()
        for old, new in (('URL = "https://github.com/t0m0h1r0/{}.git"', f"URL = {self.p('public') + '/{}'!r}"),
                         ("HOME = pwd.getpwuid(os.getuid()).pw_dir", f"HOME = {self.d!r}")):
            self.assertEqual(text.count(old), 1)
            text = text.replace(old, new)
        self.write("root/tools/ops/codex_ask.py", text)
        self.write("root/arh/leakcheck.py", LEAK)
        self.write("root/arh/leak.json", json.dumps(CLEAN))

    def p(self, rel):
        return os.path.join(self.d, rel)

    def write(self, rel, text):
        os.makedirs(os.path.dirname(self.p(rel)), exist_ok=True)
        with open(self.p(rel), "w", encoding="utf-8") as f:
            f.write(text)

    def git(self, *a):
        return subprocess.run(["git", "-C", self.repo, "-c", "user.name=t", "-c", "user.email=t@invalid", *a],
                              check=True, capture_output=True, text=True, env=self.env).stdout.strip()

    def publish(self, now=None, decisions=None):
        """作り物の公開の main を進める。"""
        if now is not None:
            self.write("public/ccd-two-phase/docs/now.md", now)
        if decisions is not None:
            self.write("public/ccd-two-phase/docs/decisions.md", decisions)
        self.git("add", "-A")
        self.git("commit", "-qm", "x")

    def call(self, *extra, paths=("docs/a.md",), **kw):
        v = {"repo": "ccd-two-phase", "commit": self.commit, "question": self.p("q.txt"), "ticket": "ccd-two-phase#1",
             "approval": "100001", "codex": self.p("codex"), "codex-home": self.p("chome")}
        v.update(kw)
        args = [x for k, val in v.items() for x in (f"--{k}", val)]
        args += [x for path in paths for x in ("--path", path)]
        p = subprocess.run([sys.executable, "-I", self.p("root/tools/ops/codex_ask.py"), *args, *extra],
                           capture_output=True, text=True, timeout=120, env=self.env)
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
        self.assertIn("read-only", c["argv"])
        self.assertNotIn("OPENAI_API_KEY", c["env"])
        self.assertNotIn("GH_TOKEN", c["env"])
        with open(self.p("root/arh/leak.args"), encoding="utf-8") as f:
            args = json.load(f)
        self.assertEqual(args[:3], ["--local", self.p("root-local/leak-local.toml"), "text"])
        with open(args[3], encoding="utf-8") as f:
            self.assertEqual(f.read(), c["text"])                          # 検査した字が、送った字
        with open(self.p(".arh-codex-ask/log.jsonl"), encoding="utf-8") as f:
            self.assertEqual([json.loads(x)["event"] for x in f], ["send", "done"])

    def test_dry_run_calls_nothing(self):
        code, out = self.call("--dry-run")
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.exists(self.p("called")))

    def test_caller_cannot_choose_the_sources(self):
        for extra in ("--now", "--decisions", "--leakcheck", "--leak-local", "--state"):
            code, _ = self.call(extra, self.p("q.txt"))
            self.assertEqual(code, 2)
        self.assertFalse(os.path.exists(self.p("called")))

    def test_approval_row(self):
        for n in ("100002", "999999", "x"):
            self.refused("承認の行が無い", approval=n)
        head = "| 2027-01-01 | 外へ送る：Codex | 100001 |\n"
        for bad in ("| 2027-01-01 | 外へ送る：Codex は認めない | 200001 |\n", "| 2027-01-01 | 外へ送る：Codex の取り消し | 200002 |\n",
                    "```\n| 2027-01-01 | 外へ送る：Codex | 200003 |\n```\n", "| 2027-01-01 | 外へ送る：Codex | 取り消し | 200004 |\n"):
            self.publish(decisions=bad)
            self.refused("承認の行が無い", approval=bad.split("|")[-2].strip() if "```" not in bad else "200003")
        self.publish(decisions=head + "| 2027-01-02 | 外へ送る：Codex を取り消す | 300001 |\n")
        self.refused("取り消された")

    def test_ticket_binds_the_paths(self):
        self.refused("一覧に無い", ticket="ccd-two-phase#2")
        self.refused("渡してよい道でない", paths=("docs/now.md",))
        self.publish(now=ALLOW)
        self.refused("一覧が読めない")

    def test_source_limits(self):
        self.write("public/ccd-two-phase/docs/a.md", "別の枝の字\n")
        self.git("checkout", "-q", "-b", "other")
        self.publish()
        other = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "main")
        self.refused("git の読みが通らない", commit=other)                    # main から届かない
        self.refused("40 桁", commit=self.commit[:12])
        self.refused("読まない物", paths=("docs/secret_table.md",))
        for path in ("link", "docs", "docs/"):                              # 末尾の区切りでも中の 1 件を送らない
            self.refused("ふつうのファイル 1 つでない", paths=(path,))

    def test_question_limits(self):
        for bad, word in (("Secret_Table の値は", "内部の道"), ("ＳＥＣＲＥＴ＿ＴＡＢＬＥ は", "内部の道"), ("/opt/x/y を見て", "内部の道"),
                          ("道は ~/x/y", "内部の道"), ("a\n" * 11, "行"), ("", "行")):
            self.write("q.txt", bad)
            self.refused(word)

    def test_leak_check_must_pass(self):
        for body in (json.dumps(dict(CLEAN, findings=["x"])), json.dumps(dict(CLEAN, local_forbidden="ローカルの禁止の値 0 件")),
                     "not json"):
            self.write("root/arh/leak.json", body)
            self.refused("漏えい")
        os.remove(self.p("root/arh/leak.json"))
        self.refused("漏えい")

    def test_one_helper_at_a_time(self):
        base = ".claude/projects/p/s/subagents/x"
        for meta in ('{"model": "sonnet"}', "{}", "not json"):              # 印の形が分からなくても、動いている扱い
            self.write(base + ".meta.json", meta)
            self.refused("Claude の副")
        self.write(base + ".meta.json", '{"finished": true}')
        self.assertEqual(self.call("--dry-run")[0], 0)
        with open(self.p(".arh-codex-ask/lock"), "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            self.refused("ほかの Codex")

    def test_no_answer(self):
        self.write("codex.silent", "")
        code, out = self.call()
        self.assertEqual(code, 3, out)


if __name__ == "__main__":
    unittest.main()
