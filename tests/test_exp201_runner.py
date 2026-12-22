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


def init(tools=("Bash", "Read", "Edit", "Write", "Glob", "Grep")):
    """会話の始めの一覧（stream-json の system・init）の行。"""
    return json.dumps({"type": "system", "subtype": "init", "tools": list(tools), "mcp_servers": []}) + "\n"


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
        self.fs = os.path.join(self.root, "fs")                              # 偽の / （印・初期の写し・書ける場所）
        for d in (self.home, self.tmp, self.proc, os.path.join(self.home, ".claude"), os.path.join(self.home, "runs"),
                  self.base, os.path.join(self.fs, "etc", "skel"), os.path.join(self.fs, "var", "tmp")):
            os.makedirs(d, exist_ok=True)
        with open(os.path.join(self.fs, "etc", "arh-test-host"), "w") as f:
            f.write("test\n")
        for n in RN.SKEL:
            for d in (os.path.join(self.fs, "etc", "skel"), self.home):
                with open(os.path.join(d, n), "w") as f:
                    f.write(f"# {n}\n")
        with open(os.path.join(self.base, "proxy.pid"), "w") as f:
            f.write(f"{os.getpid()}\n")
        os.makedirs(os.path.join(self.proc, str(os.getpid())))                # 中継の処理の命令の列（偽の /proc）
        with open(os.path.join(self.proc, str(os.getpid()), "cmdline"), "wb") as f:
            f.write(b"tinyproxy\0-c\0" + os.path.join(self.base, "proxy.conf").encode() + b"\0")
        self.missing = set()                                                 # 無い命令（偽の which）
        self.unit = {"is-enabled": "disabled", "is-active": "inactive"}       # 既定の中継の unit（偽）
        self.unit_stuck = False
        self.net_ok = True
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
            tmp, proc, root = self.tmp, self.proc, self.fs

            def uid(self_):
                return 0

            def popen(self_, argv, cwd, env, user, stderr):
                w.calls.append(("popen", argv, cwd, env, user))
                w.ran = FakeProc(w.lines)
                return w.ran

            def call(self_, argv, cwd=None):
                w.calls.append(("call", argv, cwd))
                if argv[0] in ("iptables", "ip6tables") and argv[1] == "-S":
                    body = "".join(f"-A ARH201 -m owner --uid-owner {UID} -j REJECT\n" for _ in "ab")
                    return subprocess.CompletedProcess(argv, 0 if w.net_ok else 1, body if w.net_ok else "", "")
                if argv[0] in ("iptables", "ip6tables") and argv[1] == "-C":
                    return subprocess.CompletedProcess(argv, 0 if w.net_ok else 1, "", "")
                if argv[0] == "systemctl":                                     # 既定の中継の unit（偽）
                    verb = argv[1]
                    if verb in ("is-enabled", "is-active"):
                        return subprocess.CompletedProcess(argv, 0, w.unit[verb] + "\n", "")
                    if w.unit_stuck:
                        return subprocess.CompletedProcess(argv, 0, "", "")
                    w.unit.update({"stop": {"is-active": "inactive"}, "start": {"is-active": "active"},
                                   "disable": {"is-enabled": "disabled"}, "enable": {"is-enabled": "enabled"}}[verb])
                    return subprocess.CompletedProcess(argv, 0, "", "")
                if argv[0] == "setpriv" and "-c" in argv:
                    return subprocess.CompletedProcess(argv, 0, "blocked\n" if w.net_ok else "open\n", "")
                return subprocess.CompletedProcess(argv, 0, "8/8\n", "")

            def killpg(self_, pid, sig):
                w.killed.append((pid, sig))
                w.ran.rc = -15

            def kill(self_, pid, sig):
                if sig == 0:                                                   # 生きているかの問い（中継）
                    if not w.net_ok:
                        raise ProcessLookupError
                    return
                w.killed.append((pid, sig))

            def now(self_):
                return w.clock

            def wait(self_, s):
                w.clock += s

            def version(self_):
                return "9.9.9 (Claude Code)"

            def claude_src(self_):
                return w.fake_claude

            def which(self_, cmd):
                return None if cmd in w.missing else "/usr/sbin/" + cmd
        self.fake_claude = os.path.join(self.root, "fake-claude")             # 写す元も偽（本物の claude を読まない）
        with open(self.fake_claude, "w") as f:
            f.write("FAKE-CLAUDE\n")
        self.x = X()
        self.clock = 0.0
        # 書く置き場は全て一時の場所の下（#201 の G 7499897409：OPT を差し替えず、守りを外す変異で本物の /opt に写した）
        for where in (self.x.root, RN.BASE, RN.home("arh-trial"), self.x.tmp):
            self.assertTrue(where.startswith(self.root + os.sep), where)
        # 道具の作る・写す・消すは、一時の場所の外なら行う前に断る（守りを外す変異でも本物に書かない）
        self.made = []
        for mod, name in ((RN.shutil, "copyfile"), (RN.shutil, "rmtree"), (RN.os, "makedirs")):
            p = mock.patch.object(mod, name, self.inside(getattr(mod, name), name))
            p.start()
            self.addCleanup(p.stop)

    def inside(self, real, name):
        def f(*a, **k):
            for q in a[:2] if name == "copyfile" else a[:1]:
                if name == "copyfile" and q is a[0]:
                    continue                                                  # 写す元は読むだけ
                if not os.path.abspath(q).startswith(self.root + os.sep):
                    raise AssertionError(f"一時の場所の外に {name}：{q}")
            self.made.append((name, a[1] if name == "copyfile" else a[0]))
            return real(*a, **k)
        return f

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
        self.lines = [init(), asst("a", i=100, o=10), json.dumps({"type": "result"}) + "\n"]
        code, out = self.main("run", "r0123abcd", "--task", self.task, "--manifest", self.manifest, "--arm", self.arm,
                              "--model", "m", "--kind", "S")
        self.assertEqual(code, 0, out)
        res = first_json(out)
        self.assertEqual((res["capped"], res["weighted"], res["responses"]), (None, 150, 1))
        kind, argv, cwd, env, user = [c for c in self.calls if c[0] == "popen"][0]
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
        self.lines = [init(), asst("a", i=1)]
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
        self.lines = [init()] + [asst(f"m{i}", o=500_000) for i in range(3)]               # 5 × 500,000 = 2,500,000 > 2,000,000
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
        self.assertFalse([c for c in self.calls if c[0] == "popen"])
        code, out = self.main("check", env={"CLAUDECODE": "1"})
        self.assertEqual(code, 1)
        self.assertIn("Claude の会話の中では流さない", out)

    def test_leftover_process_blocks_run_and_score(self):
        self.see_proc(777, UID)
        self.assertIn("処理 777", self.main("check")[1])
        os.makedirs(os.path.join(self.base, "keep", "r00000004", "work"))
        code, out = self.main("score", "r00000004", "--tests", self.task, "--entry", "task.md")
        self.assertEqual(code, 1)
        self.assertIn("採点の前の arh-trial の処理：1（番号で読んだ）", out)
        self.assertFalse([c for c in self.calls if "unshare" in c[1]])

    def test_score_runs_without_network_with_limits_and_fresh_place(self):
        code, out = self.main("score", "r00000005", "--tests", self.task, "--entry", "task.md")
        self.assertEqual(code, 1)
        self.assertIn("clean --keep-work の後に採点する", out)
        os.makedirs(os.path.join(self.base, "keep", "r00000005", "work"))
        code, out = self.main("score", "r00000005", "--tests", self.task, "--entry", "task.md")
        self.assertEqual(code, 0, out)
        argv = [c for c in self.calls if "unshare" in c[1]][0][1]
        self.assertEqual(argv[:3], ["unshare", "-n", "--"])
        self.assertEqual(argv[argv.index("timeout") + 1], "--kill-after=30")
        self.assertIn(f"--reuid={UID}", argv)
        self.assertIn("prlimit", argv)
        for lim in RN.SCORE_LIMITS:
            self.assertIn(lim, argv)
        self.assertEqual(argv[argv.index("timeout") + 2], str(RN.SCORE_TIMEOUT))
        self.assertEqual(argv[-2:], ["hidden/task.md", "work"])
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
        self.assertEqual(allow, "^api\\.anthropic\\.com$\n^platform\\.claude\\.com$\n")
        import re
        for bad in ("claude.com", "xplatform.claude.com", "platform.claude.com.example.org", "platformXclaude.com", "claude.ai", "github.com"):
            self.assertFalse(any(re.search(p, bad) for p in allow.split()), bad)


    def test_real_hang_without_output_is_stopped_by_time(self):
        """C・E の #219 の 1・M2：出力が止まったまま固まっても、時間の上限で止める（本物の処理で）。"""
        import time
        p = subprocess.Popen(["sh", "-c", "echo hi; exec sleep 30"], stdout=subprocess.PIPE, text=True,
                             start_new_session=True)
        self.addCleanup(lambda: p.poll() is None and os.killpg(p.pid, signal.SIGKILL))
        with mock.patch.dict(RN.CAPS, {"S": (1, 10 ** 12)}):
            res = RN.supervise(p, os.path.join(self.root, "s.jsonl"), "S", time.monotonic, os.killpg, time.sleep,
                               poll=0.2)
        self.assertEqual(res["capped"], "time")
        self.assertLess(res["seconds"], 5)
        self.assertIsNotNone(p.poll())

    def test_symlink_or_hardlink_in_work_is_not_scored(self):
        """C・E の #219 の 2・M1：成果物の記号リンク・硬い連結を root で辿って写さない（本物のリンクで）。"""
        secret = os.path.join(self.root, "secret.txt")
        with open(secret, "w") as f:
            f.write("SECRET-VALUE-FOR-TEST\n")
        for kind in ("sym", "hard"):
            w = os.path.join(self.base, "keep", f"r0000000{'7' if kind == 'sym' else '8'}", "work")
            os.makedirs(w)
            (os.symlink if kind == "sym" else os.link)(secret, os.path.join(w, "leak.txt"))
            name = os.path.basename(os.path.dirname(w))
            code, out = self.main("score", name, "--tests", self.task, "--entry", "task.md")
            self.assertEqual(code, 1, kind)
            self.assertIn("リンクか通常でない物が在る（leak.txt）", out)
            self.assertNotIn("SECRET-VALUE", out)
            self.assertFalse(os.path.exists(os.path.join(self.base, "score", name)))
            self.assertFalse([c for c in self.calls if "unshare" in c[1]])
        hid = os.path.join(self.root, "hid")
        shutil.copytree(self.task, hid)
        os.symlink(secret, os.path.join(hid, "x"))
        os.makedirs(os.path.join(self.base, "keep", "r00000009", "work"))
        code, out = self.main("score", "r00000009", "--tests", hid, "--entry", "task.md")
        self.assertEqual(code, 1)
        code, out = self.main("score", "r00000009", "--tests", self.task, "--entry", "../task.md")
        self.assertIn("入口", out)

    def test_link_appearing_after_the_first_check_is_not_followed(self):
        """写す前の確かめの後にリンクが置かれても（競り合い）、写す時に辿らず、写した後の確かめで止める。"""
        secret = os.path.join(self.root, "secret2.txt")
        with open(secret, "w") as f:
            f.write("SECRET-AFTER-CHECK\n")
        w = os.path.join(self.base, "keep", "r0000000c", "work")
        os.makedirs(w)
        os.symlink(secret, os.path.join(w, "late.txt"))
        real, n = RN.plain_tree, []

        def late(root):
            n.append(root)
            if len(n) > 2:                                                     # 写す前の 2 回は、リンクが無かった形
                real(root)
        with mock.patch.object(RN, "plain_tree", late):
            code, out = self.main("score", "r0000000c", "--tests", self.task, "--entry", "task.md")
        self.assertEqual(code, 1, out)
        self.assertIn("リンクか通常でない物が在る（work/late.txt）", out)
        self.assertNotIn("SECRET-AFTER-CHECK", out)
        self.assertFalse([c for c in self.calls if "unshare" in c[1]])

    def test_run_refuses_without_network_rules(self):
        """C の #219 の 3：通信の絞りが外れている時は流さない（規則・中継・github.com への直の接続）。"""
        self.net_ok = False
        code, out = self.main("run", "r0000000a", "--task", self.task, "--manifest", self.manifest, "--arm", self.arm,
                              "--model", "m", "--kind", "S")
        self.assertEqual(code, 1)
        for word in ("iptables の ARH201 の拒みが無い", "ip6tables の OUTPUT から ARH201 へ飛ばない", "中継の処理が無い",
                     "github.com へ直に繋がる"):
            self.assertIn(word, out)
        self.assertFalse([c for c in self.calls if c[0] == "popen"])

    def test_host_guard(self):
        """C の #219 の 4：道具の側でも、試験用のホストの root でだけ動く。"""
        os.remove(os.path.join(self.fs, "etc", "arh-test-host"))
        self.assertIn("試験用のホストの印が無い", self.main("check")[1])
        with open(os.path.join(self.fs, "etc", "arh-test-host"), "w") as f:
            f.write("t\n")
        for p in ("etc/pve", "opt/arh-tool-local"):
            os.makedirs(os.path.join(self.fs, p))
            self.assertIn("研究のホストの見込み", self.main("check")[1])
            shutil.rmtree(os.path.join(self.fs, p))
        self.x.uid = lambda: 1000
        self.assertIn("root でない", self.main("setup")[1])
        self.assertFalse([c for c in self.calls if c[1][:1] == ["useradd"]])

    def test_setup_writes_only_under_the_fake_root(self):
        """setup の写しの先は偽の根の下だけ。写す元も偽（#201 の G 7499897409）。"""
        self.made.clear()
        with mock.patch.object(RN.pwd, "getpwnam", side_effect=KeyError("偽")):
            code, out = self.main("setup")
        self.assertEqual(code, 0, out)
        self.assertIn(("copyfile", os.path.join(self.fs, "opt", "arh-exp201", "claude")), self.made)
        with open(os.path.join(self.fs, "opt", "arh-exp201", "claude")) as f:
            self.assertEqual(f.read(), "FAKE-CLAUDE\n")

    def test_teardown_removes_only_under_the_fake_root(self):
        self.made.clear()
        code, out = self.main("teardown")
        self.assertEqual(code, 0, out)
        self.assertIn(("rmtree", os.path.join(self.fs, "opt", "arh-exp201")), self.made)

    def test_fake_without_a_root_stops_even_without_the_host_guard(self):
        """偽の根を渡さない偽は、ホストの確かめを外しても（変異）setup・teardown で何も書かずに止まる。"""
        w = self

        class Y(RN.Host):
            def uid(self_):
                return 0

            def call(self_, argv, cwd=None):
                w.calls.append(("call", argv, cwd))
                return subprocess.CompletedProcess(argv, 0, "", "")

            def claude_src(self_):
                return w.fake_claude
        copies = []
        for cmd in ("setup", "teardown"):
            out = io.StringIO()
            with redirect_stdout(out), mock.patch.object(RN, "host_guard", lambda x: None), \
                    mock.patch.object(RN.shutil, "copyfile", lambda *a, **k: copies.append(a)), \
                    mock.patch.object(RN.shutil, "rmtree", lambda *a, **k: copies.append(a)), \
                    mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("CLAUDECODE", None)
                self.assertEqual(RN.main([cmd], Y()), 1)
            self.assertIn("置き場の根が渡されていない", out.getvalue())
        with self.assertRaises(RN.Stop):
            RN.setup(Y())
        self.assertEqual(copies, [])
        self.assertEqual(self.calls, [])

    def test_skel_and_writable_leftovers(self):
        """C の #219 の 5：初期の写しと違う設定・誰でも書ける場所の物を、前の本の物として止め、clean で戻す・消す。"""
        with open(os.path.join(self.home, ".bashrc"), "a") as f:
            f.write("echo 前の本の書き置き\n")
        with open(os.path.join(self.fs, "var", "tmp", "note"), "w") as f:
            f.write("答え\n")
        out = self.main("check")[1]
        self.assertIn("初期の写しと違う ~/.bashrc", out)
        self.assertIn("/var/tmp の下の note", out)
        self.lines = []
        os.makedirs(os.path.join(self.base, "out", "r0000000b"))
        os.makedirs(os.path.join(self.home, "runs", "r0000000b", "work"))
        digest = self.main("pack", "r0000000b")[1].split("SHA-256 ")[1].strip()
        code, out = self.main("clean", "r0000000b", "--sha", digest)
        self.assertEqual(code, 0, out)
        with open(os.path.join(self.home, ".bashrc")) as f:
            self.assertEqual(f.read(), "# .bashrc\n")
        self.assertEqual(os.listdir(os.path.join(self.fs, "var", "tmp")), [])

    def test_net_on_failure_rolls_back(self):
        real = self.x.call

        def call(argv, cwd=None):
            if argv[0] == "iptables" and "-N" in argv:
                self.calls.append(("call", argv, cwd))
                return subprocess.CompletedProcess(argv, 1, "", "no")
            return real(argv, cwd)
        self.x.call = call
        code, out = self.main("net-on")
        self.assertEqual(code, 1)
        offs = [c[1] for c in self.calls if c[1][:1] in (["iptables"], ["ip6tables"]) and c[1][1] in ("-F", "-D", "-X")]
        self.assertEqual(len(offs), 6)                                         # 入れた物を外した
        self.assertIn((os.getpid(), signal.SIGTERM), self.killed)               # 中継も番号で止めた


    def proxy_killed(self):
        return (os.getpid(), signal.SIGTERM) in self.killed

    def test_net_on_without_a_command_starts_nothing(self):
        """#201 G 7500121543：iptables が無い時は、中継も規則も起こさずに止まる。"""
        self.missing = {"iptables"}
        code, out = self.main("net-on")
        self.assertEqual(code, 1)
        self.assertIn("命令が無い（何も起こしていない）：iptables", out)
        self.assertEqual(self.calls, [])
        self.assertFalse(self.proxy_killed())

    def test_net_on_missing_binary_midway_rolls_back_the_proxy(self):
        """命令が途中で無い（FileNotFoundError）時も、入れた規則を外し、中継を番号で止める。"""
        real = self.x.call

        def call(argv, cwd=None):
            if argv[0] == "ip6tables":
                raise FileNotFoundError(2, "No such file or directory", "ip6tables")
            return real(argv, cwd)
        self.x.call = call
        code, out = self.main("net-on")
        self.assertEqual(code, 1, out)
        self.assertTrue(self.proxy_killed())
        self.assertFalse(os.path.exists(os.path.join(self.base, "proxy.pid")))
        offs = [c[1] for c in self.calls if c[1][:1] == ["iptables"] and c[1][1] in ("-F", "-D", "-X")]
        self.assertEqual(len(offs), 3)                                          # iptables の側は外した

    def test_owner_match_not_effective_stops_and_rolls_back(self):
        """U1：規則は入ったが、入れ物の中で owner の照合が効かず直に繋がる時は、止まり、入れた物を全て外す。"""
        real = self.x.call

        def call(argv, cwd=None):
            if argv[0] == "setpriv":
                self.calls.append(("call", argv, cwd))
                return subprocess.CompletedProcess(argv, 0, "open\n", "")
            return real(argv, cwd)
        self.x.call = call
        code, out = self.main("net-on")
        self.assertEqual(code, 1)
        self.assertIn("直に繋がる", out)
        self.assertTrue(self.proxy_killed())
        offs = [c[1] for c in self.calls if c[1][:1] in (["iptables"], ["ip6tables"]) and c[1][1] in ("-F", "-D", "-X")]
        self.assertEqual(len(offs), 6)
        self.x.call = call                                                     # 本物の本も流れない
        code, out = self.main("run", "r1", "--task", self.task, "--manifest", self.manifest, "--arm", self.arm,
                              "--model", "m", "--kind", "S")
        self.assertEqual(code, 1)
        self.assertFalse([c for c in self.calls if c[0] == "popen"])

    def test_net_off_without_commands_still_stops_the_proxy(self):
        def call(argv, cwd=None):
            raise FileNotFoundError(2, "No such file or directory", argv[0])
        self.x.call = call
        code, out = self.main("net-off")
        self.assertEqual(code, 1)
        self.assertIn("中継を止めた", out)
        self.assertIn("規則の取り消しで失敗", out)
        self.assertTrue(self.proxy_killed())
        self.assertFalse(os.path.exists(os.path.join(self.base, "proxy.pid")))

    def test_mismatched_proxy_number_is_not_signalled_and_kept(self):
        """#225 の C 2・E 1：番号の処理が在って中継でなければ、送らず、番号のファイルを残して止まる。"""
        with open(os.path.join(self.proc, str(os.getpid()), "cmdline"), "wb") as f:
            f.write(b"python3\0something-else\0")
        code, out = self.main("net-off")
        self.assertEqual(code, 1, out)
        self.assertIn("命令の列が合わない", out)
        self.assertFalse(self.proxy_killed())
        self.assertTrue(os.path.exists(os.path.join(self.base, "proxy.pid")))
        code, out = self.main("teardown")                                       # 後始末も、場所を消さずに止まる
        self.assertEqual(code, 1)
        self.assertTrue(os.path.isdir(self.base))
        self.assertFalse([c for c in self.calls if c[1][:1] == ["userdel"]])

    def test_gone_proxy_number_only_removes_the_file(self):
        shutil.rmtree(os.path.join(self.proc, str(os.getpid())))
        code, out = self.main("net-off")
        self.assertEqual(code, 0, out)
        self.assertFalse(self.proxy_killed())
        self.assertFalse(os.path.exists(os.path.join(self.base, "proxy.pid")))

    def test_net_on_interrupted_rolls_back(self):
        """#225 の C 1：割り込み（KeyboardInterrupt）で途中で止まっても、入れた物を外す。"""
        real = self.x.call

        def call(argv, cwd=None):
            if argv[0] == "ip6tables" and "-N" in argv:
                raise KeyboardInterrupt
            return real(argv, cwd)
        self.x.call = call
        with self.assertRaises(KeyboardInterrupt):
            self.main("net-on")
        self.assertTrue(self.proxy_killed())
        offs = [c[1] for c in self.calls if c[1][:1] == ["iptables"] and c[1][1] in ("-F", "-D", "-X")]
        self.assertEqual(len(offs), 3)

    def setup_with(self):
        with mock.patch.object(RN.pwd, "getpwnam", side_effect=KeyError("偽")):
            return self.main("setup")

    def systemctl_verbs(self):
        return [c[1][1] for c in self.calls if c[1][:1] == ["systemctl"] and not c[1][1].startswith("is-")]

    def test_setup_quiets_the_default_proxy_and_teardown_restores_it(self):
        """F の決め（#201 7500292562 への答え）：setup は既定の中継を止めて自動の起動を外し、teardown が元に戻す。"""
        self.unit = {"is-enabled": "enabled", "is-active": "active"}
        code, out = self.setup_with()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.systemctl_verbs(), ["stop", "disable"])
        self.assertEqual(self.unit, {"is-enabled": "disabled", "is-active": "inactive"})
        with open(os.path.join(self.base, "default-unit.state")) as f:
            self.assertEqual(f.read(), "enabled active\n")
        self.calls.clear()
        self.assertEqual(self.setup_with()[0], 0)                               # 流し直しは元の記録を上書きしない
        with open(os.path.join(self.base, "default-unit.state")) as f:
            self.assertEqual(f.read(), "enabled active\n")
        self.calls.clear()
        code, out = self.main("teardown")
        self.assertEqual(code, 0, out)
        self.assertIn("元の enabled・active に戻した", out)
        self.assertEqual(self.systemctl_verbs(), ["enable", "start"])
        self.assertEqual(self.unit, {"is-enabled": "enabled", "is-active": "active"})

    def test_teardown_keeps_a_disabled_stopped_unit_as_it_was(self):
        """#226 の C 軽微 1：元が「無効・止まっていた」記録なら、戻しで enable・start を流さない。"""
        self.assertEqual(self.setup_with()[0], 0)
        with open(os.path.join(self.base, "default-unit.state")) as f:
            self.assertEqual(f.read(), "disabled inactive\n")
        self.calls.clear()
        code, out = self.main("teardown")
        self.assertEqual(code, 0, out)
        self.assertIn("元の disabled・inactive に戻した", out)
        self.assertEqual(self.systemctl_verbs(), [])
        self.assertEqual(self.unit, {"is-enabled": "disabled", "is-active": "inactive"})

    def test_setup_stops_if_the_default_proxy_stays_up(self):
        self.unit = {"is-enabled": "enabled", "is-active": "active"}
        self.unit_stuck = True
        code, out = self.setup_with()
        self.assertEqual(code, 1)
        self.assertIn("既定の tinyproxy を止められない", out)

    def test_teardown_without_a_record_leaves_the_unit_alone(self):
        code, out = self.main("teardown")
        self.assertEqual(code, 0, out)
        self.assertIn("記録なし", out)
        self.assertEqual(self.systemctl_verbs(), [])

    def test_net_on_stops_while_the_default_proxy_runs(self):
        """既定の中継が動いていれば、絞りが効いているとしない（net-on は全てを外して止まり、本は流れない）。"""
        self.unit["is-active"] = "active"
        code, out = self.main("net-on")
        self.assertEqual(code, 1)
        self.assertIn("既定の tinyproxy が動いている", out)
        self.assertTrue(self.proxy_killed())

    def test_setup_installs_missing_net_commands_on_the_test_host(self):
        """F 7500126608 (b)：setup は、試験用のホストの確かめの後に、無い tinyproxy・iptables を入れる。"""
        self.missing = {"iptables", "ip6tables"}
        real = self.x.call

        def call(argv, cwd=None):
            if argv[2:5] == ["apt-get", "install", "-y"]:
                self.missing -= {"iptables", "ip6tables"} if argv[5] == "iptables" else {argv[5]}
            return real(argv, cwd)
        self.x.call = call
        with mock.patch.object(RN.pwd, "getpwnam", side_effect=KeyError("偽")):
            code, out = self.main("setup")
        self.assertEqual(code, 0, out)
        self.assertEqual([c[1] for c in self.calls if "apt-get" in c[1]],
                         [["env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "install", "-y", "iptables"]])

    def test_setup_stops_if_a_command_is_still_missing(self):
        self.missing = {"ip6tables"}
        with mock.patch.object(RN.pwd, "getpwnam", side_effect=KeyError("偽")):
            code, out = self.main("setup")
        self.assertEqual(code, 1)
        self.assertIn("入れた後も命令が無い：ip6tables", out)
        self.assertFalse([c for c in self.calls if c[1][:1] == ["useradd"]])

    def test_setup_installs_nothing_when_the_host_guard_stops(self):
        self.missing = {"iptables", "tinyproxy"}
        os.remove(os.path.join(self.fs, "etc", "arh-test-host"))
        code, out = self.main("setup")
        self.assertEqual(code, 1)
        self.assertEqual(self.calls, [])

    def test_real_cli_passes_the_real_root(self):
        """C 7500113022 の軽微：main が本物の Host に root="" を渡す 1 行を守る（外すと根の確かめで止まる）。"""
        seen = []

        def guard(x):
            seen.append(x.root)
            raise RN.Stop("偽の確かめ：ここで止める")

        class H(RN.Host):
            pass
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(RN, "Host", H), mock.patch.object(RN, "host_guard", guard), \
                mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CLAUDECODE", None)
            self.assertEqual(RN.main(["check"]), 1)
        self.assertEqual(seen, [""], out.getvalue())

    def test_argv_limits_the_builtin_tools_to_six(self):
        """#201 段 4：--allowedTools はほかの道具を消さない。--tools で 6 つだけにし、ほかの会話に届く道具は拒みにも重ねる。"""
        argv = RN.claude_argv("claude-opus-5-5")
        self.assertEqual(argv[argv.index("--tools") + 1], "Bash,Read,Edit,Write,Glob,Grep")
        deny = RN.settings()["permissions"]["deny"]
        for t in ("RemoteTrigger", "SendMessage", "ListAgents", "CronCreate", "ScheduleWakeup", "Task", "Workflow"):
            self.assertIn(t, deny)
        self.assertFalse(set(RN.TOOLS) & set(deny))

    def run_with(self, lines):
        self.lines = lines
        return self.main("run", "r0000abcd", "--task", self.task, "--manifest", self.manifest, "--arm", self.arm,
                         "--model", "m", "--kind", "S")

    def test_run_stops_when_tools_outside_the_six_appear(self):
        """--tools が効かない時（版の替わりなど）は、結果に記録して止まる（次の本を流さない）。"""
        code, out = self.run_with([init(("Bash", "Read", "RemoteTrigger", "mcp__x__y")), asst("a", i=1)])
        self.assertEqual(code, 1)
        self.assertIn("許した 6 つの外を含む：RemoteTrigger・mcp__x__y", out)
        with open(os.path.join(self.base, "out", "r0000abcd", "result.json")) as f:
            r = json.load(f)
        self.assertEqual(r["tools_outside"], ["RemoteTrigger", "mcp__x__y"])
        self.assertEqual(r["capped"], "tools")                                  # 始めの一覧で直ちに止めた
        self.assertIn((FAKE_NUM, signal.SIGTERM), self.killed)
        self.assertEqual(r["responses"], 0)                                     # 続く応答を読む前に止めた

    def test_tool_list_of_the_wrong_shape_is_no_list(self):
        """#227 の C の要修正：tools の欄なし・null・文字列は「一覧が無い」で止める（外は無いとして通さない）。"""
        for i, d in enumerate(({}, {"tools": None}, {"tools": "Bash"}, {"tools": ["Bash", 3]})):
            line = json.dumps({"type": "system", "subtype": "init", **d}) + "\n"
            self.killed.clear()
            self.lines = [line]
            code, out = self.main("run", f"r0000ab{i:02x}", "--task", self.task, "--manifest", self.manifest,
                                  "--arm", self.arm, "--model", "m", "--kind", "S")
            self.assertEqual(code, 1, (d, out))
            self.assertIn("始めの道具の一覧が 無い", out)
            self.assertIn((FAKE_NUM, signal.SIGTERM), self.killed)
            self.main("clean", f"r0000ab{i:02x}", "--sha", self.main("pack", f"r0000ab{i:02x}")[1].split("SHA-256 ")[1].strip())

    def test_run_stops_without_the_initial_tool_list(self):
        code, out = self.run_with([asst("a", i=1)])
        self.assertEqual(code, 1)
        self.assertIn("始めの道具の一覧が 無い", out)

    def test_run_with_only_the_six_records_an_empty_list(self):
        code, out = self.run_with([init(), asst("a", i=1)])
        self.assertEqual(code, 0, out)
        with open(os.path.join(self.base, "out", "r0000abcd", "result.json")) as f:
            self.assertEqual(json.load(f)["tools_outside"], [])

    def test_default_poll_is_one_second(self):
        """E 7496072667 の試験の穴 1：本番の既定の poll（上限を見る間隔）が 1 秒である事を、既定のままの呼びで守る。"""
        import inspect
        self.assertEqual(inspect.signature(RN.supervise).parameters["poll"].default, 1.0)
        import time
        p = subprocess.Popen(["sh", "-c", "echo hi; exec sleep 30"], stdout=subprocess.PIPE, text=True,
                             start_new_session=True)
        self.addCleanup(lambda: p.poll() is None and os.killpg(p.pid, signal.SIGKILL))
        with mock.patch.dict(RN.CAPS, {"S": (1, 10 ** 12)}):
            res = RN.supervise(p, os.path.join(self.root, "d.jsonl"), "S", time.monotonic, os.killpg, time.sleep)
        self.assertEqual(res["capped"], "time")
        self.assertLess(res["seconds"], 5)

    def test_score_output_is_trimmed_and_stderr_is_kept(self):
        """E 7496072667 の試験の穴 2：採点の画面は末尾 20 行・1 行 200 字。試す会話の標準エラーは stderr.log に残る。"""
        real = self.x.call

        def call(argv, cwd=None):
            if "unshare" in argv:
                self.calls.append(("call", argv, cwd))
                body = "".join(f"行{i:03d}" + "x" * 300 + "\n" for i in range(50))
                return subprocess.CompletedProcess(argv, 0, body, "")
            return real(argv, cwd)
        self.x.call = call
        os.makedirs(os.path.join(self.base, "keep", "r0000000d", "work"))
        code, out = self.main("score", "r0000000d", "--tests", self.task, "--entry", "task.md")
        self.assertEqual(code, 0, out)
        res = first_json(out)
        self.assertEqual(len(res["out"]), 20)
        self.assertTrue(res["out"][0].startswith("行030"))
        self.assertTrue(all(len(x) <= 200 for x in res["out"]))
        seen = {}

        def popen(argv, cwd, env, user, stderr):
            seen["stderr"] = stderr.name
            stderr.write("ログインが切れた\n")
            self.ran = FakeProc([init(), asst("a", i=1)])
            return self.ran
        self.x.popen = popen
        code, out = self.main("run", "r0000000e", "--task", self.task, "--manifest", self.manifest, "--arm", self.arm,
                              "--model", "m", "--kind", "S")
        self.assertEqual(code, 0, out)
        self.assertEqual(seen["stderr"], os.path.join(self.base, "out", "r0000000e", "stderr.log"))
        with open(seen["stderr"]) as f:
            self.assertEqual(f.read(), "ログインが切れた\n")


class PhaseTwoTests(World):
    """#201 の 2 段（G 7930464654 の 3・4 節、腕 (8)）：1 段目の後に claim を足し、同じ会話を続ける。"""

    def setUp(self):
        super().setUp()
        self.p2 = os.path.join(self.root, "S1p2")
        os.makedirs(os.path.join(self.p2, "claim"))
        for n, b in (("phase2.md", "提案者の結論を読み、照合せよ\n"), ("claim/c.md", "結論\n")):
            with open(os.path.join(self.p2, n), "w") as f:
                f.write(b)
        self.manifest2 = os.path.join(self.root, "manifest2.txt")
        self.write_manifest2()
        self.batches, self.seen_at_popen = [], []
        w = self

        def popen(argv, cwd, env, user, stderr):
            w.calls.append(("popen", argv, cwd, env, user))
            w.seen_at_popen.append(sorted(os.listdir(cwd)) + sorted(os.listdir(os.path.join(cwd, "claim")))
                                   if os.path.isdir(os.path.join(cwd, "claim")) else sorted(os.listdir(cwd)))
            batch = w.batches.pop(0)
            if callable(batch):
                batch = batch(cwd)
            w.ran = FakeProc(batch)
            w.stdins.append(w.ran.stdin)
            return w.ran
        self.stdins = []
        self.x.popen = popen

    def write_manifest2(self, names=("phase2.md", "claim/c.md")):
        with open(self.manifest2, "w") as f:
            for n in names:
                with open(os.path.join(self.p2, n), "rb") as g:
                    f.write(f"{hashlib.sha256(g.read()).hexdigest()}  S1p2/{n}\n")

    def run2(self, name="r0000a001", *extra):
        self.last = self.main("run", name, "--task", self.task, "--manifest", self.manifest, "--arm", self.arm, "--model", "m",
                         "--kind", "S", "--phase2", self.p2, "--manifest2", self.manifest2, *extra)
        return self.last

    def shown2(self):
        """G だけが読む標準の出力の 2 段目の内訳。"""
        return first_json(self.last[1])["phase2"]

    def result(self, name="r0000a001"):
        with open(os.path.join(self.base, "out", name, "result.json")) as f:
            return json.load(f)

    def test_claim_arrives_only_after_phase_one_and_the_conversation_continues(self):
        self.batches = [[init(), asst("a", i=100, o=10)], [init(), asst("b", i=200, o=20)]]
        code, out = self.run2()
        self.assertEqual(code, 0, out)
        pops = [c for c in self.calls if c[0] == "popen"]
        self.assertEqual(len(pops), 2)
        self.assertNotIn("--continue", pops[0][1])
        self.assertEqual(pops[1][1], RN.claude_argv("m") + ["--continue"])
        self.assertEqual(pops[0][2], pops[1][2])                               # 同じ作業の場所
        self.assertEqual(self.seen_at_popen[0], ["note.md", "task.md"])        # 1 段目には claim も phase2.md も無い
        self.assertEqual(self.seen_at_popen[1], ["claim", "note.md", "phase2.md", "task.md", "c.md"])
        self.assertEqual(self.stdins[1].kept, "提案者の結論を読み、照合せよ\n")
        r = self.result()
        self.assertEqual((r["weighted"], r["responses"], self.shown2()["weighted"]), (450, 2, 300))
        self.assertEqual((self.shown2()["ran"], self.shown2()["capped"], self.shown2()["tools_outside"]), (True, None, []))
        self.assertEqual(sorted(os.listdir(os.path.join(self.base, "out", "r0000a001"))),
                         ["result.json", "stderr.log", "stream.jsonl"])
        with open(os.path.join(self.base, "out", "r0000a001", "stream.jsonl")) as f:
            self.assertEqual(f.read().count('"subtype": "init"'), 2)        # 2 段の出力を 1 つのファイルに

    def test_caps_count_both_phases(self):
        self.batches = [[init(), asst("a", o=300_000)], [init(), asst("b", o=200_000), asst("c", o=1)]]
        code, out = self.run2()
        r = self.result()
        self.assertEqual((self.shown2()["capped"], self.shown2()["responses"]), ("tokens", 1))   # 1 段目だけなら 1,500,000
        self.assertEqual((r["capped"], r["weighted"]), ("tokens", 2_500_000))
        self.clock = 0.0

    def test_time_cap_counts_both_phases(self):
        w = self

        def slow(cwd):
            def g():
                w.clock += 20 * 60
                yield init()
                yield asst("a", i=1)
            return g()
        self.batches = [slow, slow]
        code, out = self.run2()
        self.assertEqual((self.shown2()["capped"], self.result()["capped"]), ("time", "time"))

    def test_phase_two_does_not_run_after_a_stopped_or_bad_phase_one(self):
        cases = {
            "1 段目が上限で止まった": [[init()] + [asst(f"m{i}", o=500_000) for i in range(2)]],
            "1 段目の始めの道具の一覧が無いか 6 つの外を含む": [[asst("a", i=1)]],
        }
        for i, (why, batches) in enumerate(cases.items()):
            with self.subTest(why=why):
                shutil.rmtree(os.path.join(self.home, "runs"))
                os.makedirs(os.path.join(self.home, "runs"))
                self.batches = list(batches)
                self.calls.clear()
                name = f"r0000b00{i}"
                self.run2(name)
                self.assertEqual(self.shown2(), {"ran": False, "why": why})
                self.assertEqual(len([c for c in self.calls if c[0] == "popen"]), 1)

    def test_nonzero_exit_of_phase_one_skips_phase_two(self):
        self.batches = [[init(), asst("a", i=1)]]
        real = FakeProc.wait

        def bad_wait(self_):
            self_.rc = 3
            return 3
        with mock.patch.object(FakeProc, "wait", bad_wait):
            self.run2()
        self.assertEqual(self.shown2(), {"ran": False, "why": "1 段目の終了の値が 0 でない"})
        self.assertIs(FakeProc.wait, real)

    def test_name_made_by_phase_one_is_not_overwritten(self):
        def makes_claim(cwd):
            os.makedirs(os.path.join(cwd, "claim"))
            with open(os.path.join(cwd, "claim", "c.md"), "w") as f:
                f.write("1 段目の物\n")
            return [init(), asst("a", i=1)]
        self.batches = [makes_claim]
        self.run2()
        self.assertEqual(self.shown2(), {"ran": False, "why": "作業の場所に同じ名が在る（claim/c.md：1 段目が作った）"})
        with open(os.path.join(self.home, "runs", "r0000a001", "work", "claim", "c.md")) as f:
            self.assertEqual(f.read(), "1 段目の物\n")

    def test_links_made_by_phase_one_are_not_followed(self):
        """C 7930936286：1 段目（信用しない側）が作ったリンクを通って、作業の場所の外へ書かない。"""
        target = os.path.join(self.root, "target")
        os.makedirs(target)

        def mid_link(cwd):
            os.symlink(target, os.path.join(cwd, "claim"))
            return [init(), asst("a", i=1)]

        def last_link(cwd):
            os.makedirs(os.path.join(cwd, "claim"))
            os.symlink(os.path.join(target, "c.md"), os.path.join(cwd, "claim", "c.md"))
            return [init(), asst("a", i=1)]

        def work_link(cwd):
            os.rename(cwd, cwd + ".old")
            os.symlink(target, cwd)
            return [init(), asst("a", i=1)]

        def place_link(cwd):
            place = os.path.dirname(cwd)
            os.rename(place, place + ".old")
            os.symlink(target, place)
            return [init(), asst("a", i=1)]
        def work_gone(cwd):
            os.rename(cwd, cwd + ".old")
            return [init(), asst("a", i=1)]
        cases = [(mid_link, "作業の場所にリンクか場所でない物が在る（runs/{n}/work/claim）"),
                 (work_gone, "作業の場所が無い（runs/{n}/work）"),
                 (last_link, "作業の場所に同じ名が在る（claim/c.md：1 段目が作った）"),
                 (work_link, "作業の場所にリンクか場所でない物が在る（runs/{n}/work）"),
                 (place_link, "作業の場所にリンクか場所でない物が在る（runs/{n}）")]
        for i, (make, why) in enumerate(cases):
            with self.subTest(why=why):
                name = f"r0000e00{i}"
                self.batches = [make]
                self.calls.clear()
                code, out = self.run2(name)
                self.assertEqual(self.shown2(), {"ran": False, "why": why.format(n=name)})
                self.assertEqual(code, 1)
                self.assertIn("2 段目を流さなかった", out)
                self.assertEqual(os.listdir(target), [])                        # 外に何も書いていない
                self.assertEqual(len([c for c in self.calls if c[0] == "popen"]), 1)
                shutil.rmtree(os.path.join(self.home, "runs"))
                os.makedirs(os.path.join(self.home, "runs"))

    def test_leftover_trial_process_blocks_phase_two(self):
        w = self

        def leaves(cwd):
            w.see_proc(888, UID)
            return [init(), asst("a", i=1)]
        self.batches = [leaves]
        self.run2()
        self.assertEqual(self.shown2(), {"ran": False, "why": "1 段目の後に試す側の処理が残る（番号 888）"})

    def test_put_nofollow_refuses_links_even_after_the_check(self):
        work = os.path.join(self.root, "w")
        target = os.path.join(self.root, "t")
        os.makedirs(work)
        os.makedirs(target)
        src = os.path.join(self.p2, "claim", "c.md")
        os.symlink(target, os.path.join(work, "claim"))                          # 確かめの後に差し込まれたリンク
        with self.assertRaises(OSError):
            RN.put_nofollow(src, work, "claim/c.md", UID)
        os.remove(os.path.join(work, "claim"))
        os.makedirs(os.path.join(work, "claim"))
        os.symlink(os.path.join(target, "c.md"), os.path.join(work, "claim", "c.md"))
        with self.assertRaises(OSError):
            RN.put_nofollow(src, work, "claim/c.md", UID)
        os.symlink(target, os.path.join(self.root, "wl"))
        with self.assertRaises(OSError):
            RN.put_nofollow(src, os.path.join(self.root, "wl"), "x.md", UID)
        self.assertEqual(os.listdir(target), [])
        RN.put_nofollow(src, work, "deep/er/x.md", UID)
        with open(os.path.join(work, "deep", "er", "x.md")) as f:
            self.assertEqual(f.read(), "結論\n")
        self.assertEqual(os.stat(os.path.join(work, "deep", "er", "x.md")).st_mode & 0o777, 0o600)

    def test_materials_are_checked_before_phase_one(self):
        cases = []
        cases.append(("--phase2 と --manifest2 は両方で渡す", ("--phase2", self.p2)))
        for why, extra in cases:
            code, out = self.main("run", "r0000c001", "--task", self.task, "--manifest", self.manifest, "--arm", self.arm,
                                  "--model", "m", "--kind", "S", *extra)
            self.assertEqual(code, 1)
            self.assertIn(why, out)
        self.write_manifest2(("claim/c.md",))
        self.assertIn("phase2.md（2 段目の頼みの文）が無い", self.run2("r0000c002")[1])
        shutil.copyfile(os.path.join(self.task, "note.md"), os.path.join(self.p2, "note.md"))
        self.write_manifest2(("phase2.md", "claim/c.md", "note.md"))
        self.assertIn("1 段目と重なる：note.md", self.run2("r0000c003")[1])
        self.write_manifest2()
        with open(os.path.join(self.p2, "claim", "c.md"), "a") as f:
            f.write("替えた\n")
        self.assertIn("一覧と合わない（S1p2/claim/c.md）", self.run2("r0000c004")[1])
        self.assertFalse([c for c in self.calls if c[0] == "popen"])

    def test_materials_changed_during_phase_one_stop(self):
        w = self

        def change(cwd):
            with open(os.path.join(w.p2, "claim", "c.md"), "a") as f:
                f.write("1 段目の間に替えた\n")
            return [init(), asst("a", i=1)]
        self.batches = [change]
        code, out = self.run2()
        self.assertEqual(code, 1)
        self.assertIn("一覧と合わない（S1p2/claim/c.md）", out)
        self.assertEqual(len([c for c in self.calls if c[0] == "popen"]), 1)

    def test_tools_outside_in_phase_two_stops_the_series(self):
        self.batches = [[init(), asst("a", i=1)], [init(("Bash", "Read", "Edit", "Write", "Glob", "Grep", "SendMessage")),
                                                   asst("b", i=1)]]
        code, out = self.run2()
        self.assertEqual(code, 1)
        self.assertIn("2 段目の始めの道具の一覧が 許した 6 つの外を含む：SendMessage", out)
        self.assertEqual(self.result()["tools_outside"], ["SendMessage"])     # E に渡す物にも、止めた理由が残る
        self.batches = [[init(), asst("a", i=1)], [asst("b", i=1)]]
        shutil.rmtree(os.path.join(self.home, "runs"))
        os.makedirs(os.path.join(self.home, "runs"))
        code, out = self.run2("r0000a002")
        self.assertIn("2 段目の始めの道具の一覧が 無い", out)

    def test_one_and_two_phase_runs_give_e_the_same_keys_and_files(self):
        """E 7931162661：E に渡す物（result.json の鍵・出力のファイルの名）で、2 段の腕を見分けさせない。"""
        self.batches = [[init(), asst("a", i=1)], [init(), asst("b", i=1)], [init(), asst("c", i=1)]]
        self.assertEqual(self.run2("r0000f001")[0], 0)
        shutil.rmtree(os.path.join(self.home, "runs"))                        # 次の本の前の片づけ（clean の代わり）
        os.makedirs(os.path.join(self.home, "runs"))
        code, out = self.main("run", "r0000f002", "--task", self.task, "--manifest", self.manifest, "--arm", self.arm,
                              "--model", "m", "--kind", "S")
        self.assertEqual(code, 0, out)
        a, b = self.result("r0000f001"), self.result("r0000f002")
        self.assertEqual(set(a), set(b))
        self.assertEqual(sorted(os.listdir(os.path.join(self.base, "out", "r0000f001"))),
                         sorted(os.listdir(os.path.join(self.base, "out", "r0000f002"))))
        self.assertNotIn("phase2", first_json(out))

    def test_final_usage_line_replaces_the_streamed_undercount(self):
        """流れの途中の行の出力のトークンは応答の始めの値（2.1.337 の実物：8 と 2、終わりの行は 310）。記録は終わりの行の値。"""
        def fin(i, o, r, c):
            return json.dumps({"type": "result", "usage": {"input_tokens": i, "output_tokens": o, "cache_read_input_tokens": r,
                                                           "cache_creation_input_tokens": c}}) + "\n"
        one = [init(), asst("a", i=2, o=8, cr=1947, cc=3699), asst("a", i=2, o=8, cr=1947, cc=3699),
               asst("b", i=2, o=2, cr=5646, cc=316), fin(4, 310, 7593, 4015)]
        two = [init(), asst("c", i=2, o=3, cr=5962, cc=82), fin(2, 3, 5962, 82)]
        self.batches = [one, two]
        self.assertEqual(self.run2()[0], 0)
        r = self.result()
        self.assertAlmostEqual(r["weighted"], 7332.05 + 715.7)
        self.assertEqual(r["usage"], {"input_tokens": 6, "output_tokens": 313, "cache_read_input_tokens": 13555,
                                      "cache_creation_input_tokens": 4097})

    def test_missing_or_odd_final_usage_falls_back_to_the_stream(self):
        m = RN.Meter()
        m.feed(asst("a", i=100, o=10))
        for u in (None, {}, {"input_tokens": 1}, {k: "1" for k in RN.TOKENS}):
            m.feed(json.dumps({"type": "result", "usage": u}))
            self.assertEqual((m.final, m.usage), (150, None))
        self.batches = [[init(), asst("a", i=100)], [init(), asst("b", i=1)]]
        self.run2()
        self.assertIsNone(self.result()["usage"])

    def test_phase_two_does_not_start_when_the_true_usage_is_over_the_cap(self):
        fin = json.dumps({"type": "result", "usage": {**{k: 0 for k in RN.TOKENS}, "output_tokens": 400_000}}) + "\n"
        self.batches = [[init(), asst("a", o=1), fin]]
        code, out = self.run2()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.shown2(), {"ran": False, "why": RN.WHY_CAPPED})
        self.assertEqual((self.result()["capped"], self.result()["weighted"]), ("tokens", 2_000_000))

    def test_a_run_the_model_never_answered_stops_the_series(self):
        """段 4a（2026-12-22）：401 の本は、終了の値 1・使った量 0。失敗と数えず、次の本へ進まない。"""
        zero = {k: 0 for k in RN.TOKENS}
        fin = json.dumps({"type": "result", "is_error": True, "result": "Failed to authenticate. API Error: 401", "usage": zero}) + "\n"
        for name, kw in (("r0000a009", {}), ("r0000a00a", {"two": True})):
            with self.subTest(name=name), mock.patch.object(FakeProc, "wait", lambda s: 1):
                self.batches = [[init(), asst("a"), fin]]
                code, out = self.run2(name) if kw else self.main("run", name, "--task", self.task, "--manifest", self.manifest,
                                                                 "--arm", self.arm, "--model", "m", "--kind", "S")
                self.assertEqual(code, 1)
                self.assertIn("1 回も答えていない", out)
                self.assertEqual(self.result(name)["exit"], 1)                    # 記録は残る
            shutil.rmtree(os.path.join(self.home, "runs"))
            os.makedirs(os.path.join(self.home, "runs"))
        self.batches = [[init()]]                                                 # 答える前に時間の上限で止まった本は、打ち切りの結果として残す
        with mock.patch.object(RN, "supervise", lambda *a, **k: {"exit": -15, "capped": "time", "weighted": 0, "responses": 0,
                                                                  "seconds": 1860.0, "usage": None}), \
                mock.patch.object(RN, "tools_outside", lambda p: []):
            self.assertEqual(self.main("run", "r0000a00e", "--task", self.task, "--manifest", self.manifest, "--arm", self.arm,
                                       "--model", "m", "--kind", "S")[0], 0)
        self.assertEqual(self.result("r0000a00e")["capped"], "time")
        shutil.rmtree(os.path.join(self.home, "runs"))
        os.makedirs(os.path.join(self.home, "runs"))
        rcs = iter((0, 1))                                                        # #289 の C：1 段目は答え、2 段目だけが 401（V の腕だけに起こる形）
        with mock.patch.object(FakeProc, "wait", lambda s: next(rcs)):
            self.batches = [[init(), asst("a", i=5)], [init(), asst("b"), fin]]
            code, out = self.run2("r0000a00c")
        self.assertEqual(code, 1)
        self.assertIn("2 段目でモデルが 1 回も答えていない", out)
        self.assertTrue(self.shown2()["ran"])
        shutil.rmtree(os.path.join(self.home, "runs"))
        os.makedirs(os.path.join(self.home, "runs"))
        rcs = iter((0, 1))                                                        # 2 段目が答えた後の失敗は、普通の結果
        with mock.patch.object(FakeProc, "wait", lambda s: next(rcs)):
            self.batches = [[init(), asst("a", i=5)], [init(), asst("b", i=5)]]
            self.assertEqual(self.run2("r0000a00d")[0], 0)
        shutil.rmtree(os.path.join(self.home, "runs"))
        os.makedirs(os.path.join(self.home, "runs"))
        with mock.patch.object(FakeProc, "wait", lambda s: 1):                    # 答えた後の失敗は、今までどおり結果として残す
            self.batches = [[init(), asst("a", i=5)]]
            self.assertEqual(self.main("run", "r0000a00b", "--task", self.task, "--manifest", self.manifest, "--arm", self.arm,
                                       "--model", "m", "--kind", "S")[0], 0)

    def test_capped_phase_one_is_an_ordinary_result(self):
        self.batches = [[init()] + [asst(f"m{i}", o=500_000) for i in range(2)]]
        code, out = self.run2()
        self.assertEqual(code, 0, out)                                         # ほかの腕の止まった本と同じ扱い
        self.assertEqual(self.result()["capped"], "tokens")

    def test_without_phase_two_the_result_has_no_phase_two_keys(self):
        self.batches = [[init(), asst("a", i=1)]]
        code, out = self.main("run", "r0000d001", "--task", self.task, "--manifest", self.manifest, "--arm", self.arm,
                              "--model", "m", "--kind", "S")
        self.assertEqual(code, 0, out)
        r = self.result("r0000d001")
        self.assertFalse({"phase2", "weighted_total", "seconds_total"} & set(r))
        self.assertNotIn("phase2", first_json(out))


if __name__ == "__main__":
    unittest.main()
