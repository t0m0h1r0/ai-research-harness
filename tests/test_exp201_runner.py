"""tools/exp201/runner.py（#201 の試験用のホストの道具）の試験。利用者・iptables・claude・tinyproxy・/proc は全て偽（本物に触れない）。"""
import hashlib
import importlib.util
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("exp201_runner", os.path.join(HERE, "..", "tools", "exp201", "runner.py"))
RN = importlib.util.module_from_spec(spec)
spec.loader.exec_module(RN)
UID = os.getuid()
FAKE_NUM = 4000 + 242                                    # 偽の処理の番号


def asst(mid, i=0, o=0, cr=0, cc=0):
    return json.dumps({"type": "assistant", "message": {"id": mid, "usage": {
        "input_tokens": i, "output_tokens": o, "cache_read_input_tokens": cr, "cache_creation_input_tokens": cc}}}) + "\n"


def first_json(out):
    return json.loads([ln for ln in out.splitlines() if ln.startswith("{")][0])


class Keep(io.StringIO):
    def close(self):
        self.kept = self.getvalue()
        super().close()


class FakeProc:
    def __init__(self, lines, num=FAKE_NUM):
        self.stdout = iter(lines)
        self.stdin = Keep()
        self.pid = num
        self.rc = None

    def poll(self):
        return self.rc

    def wait(self):
        self.rc = 0 if self.rc is None else self.rc
        return self.rc


class World(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="arh-exp201-test-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.home = os.path.join(self.root, "home")
        self.tmp = os.path.join(self.root, "tmp")
        self.proc = os.path.join(self.root, "proc")
        self.base = os.path.join(self.root, "base")
        for d in (self.home, self.tmp, self.proc, os.path.join(self.home, ".claude"), os.path.join(self.home, "runs")):
            os.makedirs(d, exist_ok=True)
        with open(os.path.join(self.home, ".claude", ".credentials.json"), "w") as f:
            f.write("{}")                                                   # ログインの印の形（中身は偽）
        for k, v in (("home", lambda u: self.home), ("uid_of", lambda u: UID), ("BASE", self.base)):
            p = mock.patch.object(RN, k, v)
            p.start()
            self.addCleanup(p.stop)
        self.calls, self.killed, self.lines = [], [], []
        self.task = os.path.join(self.root, "S1")
        os.makedirs(self.task)
        for n, b in (("task.md", "課題の文\n"), ("note.md", "資材\n")):
            with open(os.path.join(self.task, n), "w") as f:
                f.write(b)
        self.manifest = os.path.join(self.root, "manifest.txt")
        with open(self.manifest, "w") as f:
            for n in ("task.md", "note.md"):
                with open(os.path.join(self.task, n), "rb") as g:
                    f.write(f"{hashlib.sha256(g.read()).hexdigest()}  S1/{n}\n")
        self.arm = os.path.join(self.root, "armA.md")
        with open(self.arm, "w") as f:
            f.write("# 腕の指示\n")
        w = self

        class X(RN.Host):
            tmp, proc = self.tmp, self.proc

            def popen(self_, argv, cwd, env, user):
                w.calls.append(("popen", argv, cwd, env, user))
                w.ran = FakeProc(w.lines)
                return w.ran

            def call(self_, argv, cwd=None):
                w.calls.append(("call", argv, cwd))
                return subprocess.CompletedProcess(argv, 0, "8/8\n", "")

            def killpg(self_, pid, sig):
                w.killed.append((pid, sig))
                w.ran.rc = -15

            def kill(self_, pid, sig):
                w.killed.append((pid, sig))

            def now(self_):
                return w.clock

            def wait(self_, s):
                w.clock += s

            def version(self_):
                return "9.9.9 (Claude Code)"
        self.x = X()
        self.clock = 0.0

    def main(self, *args, env=None):
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.dict(os.environ, env or {}, clear=False):
            if env is None:
                os.environ.pop("CLAUDECODE", None)
            code = RN.main(list(args), self.x)
        return code, out.getvalue()

    def see_proc(self, pid, uid):
        d = os.path.join(self.proc, str(pid))
        os.makedirs(d)
        with open(os.path.join(d, "status"), "w") as f:
            f.write(f"Name:\tx\nUid:\t{uid}\t{uid}\t{uid}\t{uid}\n")


class RunnerTests(World):
    def test_weighted_and_meter_dedupe(self):
        self.assertEqual(RN.weighted({"input_tokens": 10, "output_tokens": 2, "cache_read_input_tokens": 100,
                                      "cache_creation_input_tokens": 8}), 10 + 10 + 10 + 10)
        m = RN.Meter()
        for ln in (asst("a", i=10), asst("a", i=10), asst("b", o=1), "{壊れ", json.dumps({"type": "user"})):
            m.feed(ln)
        self.assertEqual((m.total, len(m.seen)), (15, 2))                     # 同じ応答は 1 回だけ

    def test_argv_has_no_mcp_and_same_tools(self):
        argv = RN.claude_argv("claude-opus-5-5")
        self.assertEqual(argv[:len(RN.TRIAL_LIMITS) + 2], ["prlimit", *RN.TRIAL_LIMITS, "--"])
        i = argv.index("--mcp-config")
        self.assertIn("--strict-mcp-config", argv)
        self.assertEqual(json.loads(argv[i + 1]), {"mcpServers": {}})
        self.assertEqual(argv[argv.index("--allowedTools") + 1], RN.ALLOWED_TOOLS)
        s = RN.settings()
        for d in ("WebFetch", "WebSearch", "Bash(curl:*)", "Bash(git:*)", "Bash(pip:*)"):
            self.assertIn(d, s["permissions"]["deny"])
        env = RN.trial_env("/h", "/h/runs/x/tmp")
        self.assertEqual((env["TMPDIR"], env["HTTPS_PROXY"]), ("/h/runs/x/tmp", f"http://127.0.0.1:{RN.PROXY_PORT}"))
        self.assertNotIn("GH_TOKEN", env)

    def test_whole_run_pack_clean(self):
        self.lines = [asst("a", i=100, o=10), json.dumps({"type": "result"}) + "\n"]
        code, out = self.main("run", "r0123abcd", "--task", self.task, "--manifest", self.manifest, "--arm", self.arm,
                              "--model", "m", "--kind", "S")
        self.assertEqual(code, 0, out)
        res = first_json(out)
        self.assertEqual((res["capped"], res["weighted"], res["responses"]), (None, 150, 1))
        kind, argv, cwd, env, user = self.calls[0]
        self.assertEqual((user, cwd), (RN.TRIAL, os.path.join(self.home, "runs", "r0123abcd", "work")))
        self.assertEqual(self.ran.stdin.kept, "課題の文\n")              # 課題の文を標準の入力で
        self.assertEqual(sorted(os.listdir(cwd)), ["note.md", "task.md"])
        with open(os.path.join(self.home, ".claude", "CLAUDE.md")) as f:
            self.assertEqual(f.read(), "# 腕の指示\n")
        with open(os.path.join(self.base, "out", "r0123abcd", "result.json")) as f:
            r = json.load(f)
        self.assertFalse([k for k in r if "arm" in k])                          # 回収して E に渡す物に腕を入れない
        self.assertIn(hashlib.sha256("# 腕の指示\n".encode()).hexdigest(), out)
        # 前の本の物が在る間は、次の本を流さない
        code, out = self.main("run", "r0123abce", "--task", self.task, "--manifest", self.manifest, "--arm", self.arm,
                              "--model", "m", "--kind", "S")
        self.assertEqual(code, 1)
        self.assertIn("前の本の物が在る", out)
        os.makedirs(os.path.join(self.home, ".claude", "projects", "-x"))       # 会話の記録の形
        with open(os.path.join(self.home, ".claude", "projects", "-x", "t.jsonl"), "w") as f:
            f.write("{}\n")
        with open(os.path.join(self.home, ".claude.json"), "w") as f:
            json.dump({"projects": {"/w": {"history": ["答え"]}}, "userID": "fake-user-for-tests"}, f)
        with open(os.path.join(self.tmp, "trialtmp"), "w") as f:
            f.write("x")
        os.makedirs(os.path.join(self.home, ".cache"))
        code, out = self.main("pack", "r0123abcd")
        self.assertEqual(code, 0, out)
        digest = out.split("SHA-256 ")[1].strip()
        code, out = self.main("clean", "r0123abcd", "--sha", "0" * 64)          # 合わない SHA-256 では消さない
        self.assertEqual(code, 1)
        self.assertTrue(os.path.isdir(os.path.join(self.home, "runs", "r0123abcd")))
        code, out = self.main("clean", "r0123abcd", "--sha", digest)
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(os.listdir(os.path.join(self.home, ".claude"))), [".credentials.json", "CLAUDE.md",
                                                                                   "settings.json"])
        with open(os.path.join(self.home, ".claude.json")) as f:
            self.assertEqual(json.load(f), {"userID": "fake-user-for-tests"})   # projects だけを消す
        self.assertEqual((os.listdir(self.tmp), os.path.exists(os.path.join(self.home, ".cache"))), ([], False))
        self.assertEqual(self.main("check")[0], 0)

    def test_keep_work_for_l_until_scoring(self):
        self.lines = [asst("a", i=1)]
        self.main("run", "r00000006", "--task", self.task, "--manifest", self.manifest, "--arm", self.arm,
                  "--model", "m", "--kind", "L")
        with open(os.path.join(self.home, "runs", "r00000006", "work", "sol.py"), "w") as f:
            f.write("print(1)\n")
        digest = self.main("pack", "r00000006")[1].split("SHA-256 ")[1].strip()
        code, out = self.main("clean", "r00000006", "--sha", digest, "--keep-work")
        self.assertEqual(code, 0, out)
        self.assertTrue(os.path.isfile(os.path.join(self.base, "keep", "r00000006", "work", "sol.py")))
        self.assertEqual(os.stat(os.path.join(self.base, "keep")).st_mode & 0o777, 0o700)
        self.assertEqual(self.main("check")[0], 0)                               # 次の本は流せる

    def test_caps_stop_the_group_by_number(self):
        self.lines = [asst(f"m{i}", o=500_000) for i in range(3)]               # 5 × 500,000 = 2,500,000 > 2,000,000
        code, out = self.main("run", "r00000001", "--task", self.task, "--manifest", self.manifest, "--arm", self.arm,
                              "--model", "m", "--kind", "S")
        self.assertEqual(code, 0, out)
        res = first_json(out)
        self.assertEqual((res["capped"], res["responses"]), ("tokens", 1))      # 超えた最初の応答の後で止める
        self.assertEqual(self.killed, [(FAKE_NUM, signal.SIGTERM)])

    def test_time_cap_and_sigkill_after_30s(self):
        w = self

        def lines():
            w.clock = 31 * 60
            yield asst("a", i=1)
        self.lines = lines()
        real = self.x.killpg

        def stubborn(pid, sig):
            w.killed.append((pid, sig))                                        # 止まらない
        self.x.killpg = stubborn
        code, out = self.main("run", "r00000002", "--task", self.task, "--manifest", self.manifest, "--arm", self.arm,
                              "--model", "m", "--kind", "S")
        self.assertEqual(first_json(out)["capped"], "time")
        self.assertEqual(self.killed, [(FAKE_NUM, signal.SIGTERM), (FAKE_NUM, signal.SIGKILL)])
        self.x.killpg = real

    def test_bad_name_manifest_and_session(self):
        for name in ("armA-1", "r0123", "R0123ABCD"):
            code, out = self.main("run", name, "--task", self.task, "--manifest", self.manifest, "--arm", self.arm,
                                  "--model", "m", "--kind", "S")
            self.assertEqual(code, 1, name)
            self.assertIn("腕の名を含めない", out)
        with open(os.path.join(self.task, "note.md"), "a") as f:
            f.write("変えた\n")
        code, out = self.main("run", "r00000003", "--task", self.task, "--manifest", self.manifest, "--arm", self.arm,
                              "--model", "m", "--kind", "S")
        self.assertIn("一覧と合わない（S1/note.md）", out)
        self.assertEqual(self.calls, [])
        code, out = self.main("check", env={"CLAUDECODE": "1"})
        self.assertEqual(code, 1)
        self.assertIn("Claude の会話の中では流さない", out)

    def test_leftover_process_blocks_run_and_score(self):
        self.see_proc(777, UID)
        self.assertIn("処理 777", self.main("check")[1])
        os.makedirs(os.path.join(self.base, "keep", "r00000004", "work"))
        code, out = self.main("score", "r00000004", "--tests", self.task)
        self.assertEqual(code, 1)
        self.assertIn("採点の前の arh-trial の処理：1（番号で読んだ）", out)
        self.assertEqual(self.calls, [])

    def test_score_runs_without_network_with_limits_and_fresh_place(self):
        code, out = self.main("score", "r00000005", "--tests", self.task)
        self.assertEqual(code, 1)
        self.assertIn("clean --keep-work の後に採点する", out)
        os.makedirs(os.path.join(self.base, "keep", "r00000005", "work"))
        code, out = self.main("score", "r00000005", "--tests", self.task)
        self.assertEqual(code, 0, out)
        argv = self.calls[0][1]
        self.assertEqual(argv[:3], ["unshare", "-n", "--"])
        self.assertIn(f"--reuid={UID}", argv)
        self.assertIn("prlimit", argv)
        for lim in RN.SCORE_LIMITS:
            self.assertIn(lim, argv)
        self.assertEqual(argv[argv.index("timeout") + 1], str(RN.SCORE_TIMEOUT))
        self.assertFalse(os.path.exists(os.path.join(self.base, "score", "r00000005")))   # 採点の後に消す
        self.assertFalse(os.path.exists(os.path.join(self.base, "keep", "r00000005")))
        self.assertIn('"score_left": []', out)

    def test_net_rules(self):
        on = RN.net_rules(True)
        accept = [r for r in on if "ACCEPT" in r]
        self.assertEqual(len(accept), 1)
        self.assertIn(RN.TRIAL, accept[0])
        self.assertEqual(accept[0][accept[0].index("--dport") + 1], str(RN.PROXY_PORT))
        rejects = [(r[0], r[r.index("--uid-owner") + 1]) for r in on if "REJECT" in r]
        self.assertEqual(sorted(rejects), sorted((t, u) for t in ("iptables", "ip6tables") for u in (RN.TRIAL, RN.SCORE)))
        self.assertTrue(all(r[0] != "ip6tables" or "ACCEPT" not in r for r in on))   # IPv6 は全て拒む
        off = RN.net_rules(False)
        self.assertEqual([r[1] for r in off], ["-F", "-F", "-D", "-D", "-X", "-X"])
        conf, allow = RN.proxy_conf()
        self.assertIn("FilterDefaultDeny Yes", conf)
        self.assertIn("Listen 127.0.0.1", conf)
        self.assertEqual(allow, "^api\\.anthropic\\.com$\n")


if __name__ == "__main__":
    unittest.main()
