"""arh/verify.py（R-DEP-9 の (d)(e)(f)、#57）の試験。**既定が偽物**：試験の全体で、命令の実行（subprocess.run）を
「呼ばれたら失敗」に差し替える。試験は記録するだけの偽物の Runner と、一時の場所を指す Paths を渡す。"""

from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from arh import config
from arh import verify as vf

HERE = os.path.dirname(os.path.abspath(__file__))
PROFILE = os.path.join(HERE, "..", "profiles", "basilisk-cupy", "project.toml")
MODEL = "claude-opus-5-5"
_nets = []


REAL_POPEN = subprocess.Popen     # 害の無い命令で group の止め方を確かめる試験だけが、明示で使う


def _real_run(argv, timeout=60, env=None, check=False, **_):
    """本物の git の一時のリポジトリの試験だけが、明示で使う（網の外の REAL_POPEN で。害の無い命令だけ）。"""
    p = REAL_POPEN(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
    out, err = p.communicate(timeout=timeout)
    if check and p.returncode != 0:
        raise AssertionError(f"git の失敗：{err}")
    return subprocess.CompletedProcess(argv, p.returncode, out, err)


def setUpModule():
    def no_run(*a, **k):
        raise AssertionError("本物の命令に届いた（試験は偽物の Runner を渡す）")
    no_run.net = True
    for attr in ("run", "Popen"):
        n = mock.patch.object(vf.subprocess, attr, no_run)
        n.start()
        _nets.append(n)


def tearDownModule():
    for n in _nets:
        n.stop()


def stream(model=MODEL, init=True, result=True, usage=None, is_error=False, tools=("Read",), extra=""):
    out = []
    if init:
        out.append({"type": "system", "subtype": "init", "model": model, "tools": list(tools), "mcp_servers": [],
                    "session_id": "s"})
    out.append({"type": "assistant", "message": {"model": model, "content": []}})
    if result:
        out.append({"type": "result", "is_error": is_error, "modelUsage": {(usage or model): {}}, "session_id": "s"})
    return "\n".join(json.dumps(o) for o in out) + "\n" + extra


def done(code=0, out=""):
    return subprocess.CompletedProcess([], code, out, "")


class FakeRunner(vf.Runner):
    def __init__(self, fn, head=done(0, "cd" * 20 + "\n"), status=done(0, "")):
        super().__init__()
        self.fn, self.calls, self.head, self.status = fn, [], head, status
        self.others, self.flags, self.git = done(0, ""), done(0, "H a.py\nH b.py\n"), []

    def as_role(self, r, argv, cwd, timeout):
        if argv[:1] == ["git"]:                       # 確かめた版の記録（E の判定 PR #75 の Major 2）
            self.git.append(argv)
            got = (self.head if "rev-parse" in argv else self.status if "status" in argv
                   else self.others if "--others" in argv else self.flags)
            if isinstance(got, BaseException):
                raise got
            return got
        self.calls.append({"role": r, "argv": argv, "cwd": cwd, "timeout": timeout})
        return self.fn(r, argv, cwd)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = config.load(PROFILE)
        for r in self.cfg["roles"]:
            self.cfg["roles"][r]["model"] = MODEL
        self.homes = {}
        self.clone = os.path.join(self.tmp.name, "clone")
        self.py = os.path.join(self.tmp.name, "venv", "bin", "python")
        os.makedirs(self.clone)
        os.makedirs(os.path.dirname(self.py))
        open(self.py, "w").close()
        t = self
        self.have_clone = True

        class P(vf.Paths):
            def clone(self, cfg, r, repo):
                return t.clone if t.have_clone else None

            def python(self, cfg, r):
                return t.py if t.have_clone else None
        self.paths = P(home=lambda r: self.homes.get(r))

    def login(self, *roles):
        for r in roles:
            h = os.path.join(self.tmp.name, f"home-{r}")
            os.makedirs(os.path.join(h, ".claude"), exist_ok=True)
            open(os.path.join(h, ".claude", ".credentials.json"), "w").close()   # 中身は読まない（有無だけ）
            self.homes[r] = h

    def outdir(self, r):
        return tempfile.mkdtemp(dir=self.tmp.name)


class FakePopen:
    """記録するだけの Popen。"""
    calls: list = []

    def __init__(self, argv, **kw):
        FakePopen.calls.append((argv, kw))
        self.pid, self.returncode = 999999, 0

    def communicate(self, timeout=None):
        return "", ""


class NetTests(Base):
    def setUp(self):
        super().setUp()
        self.locks = os.path.join(self.tmp.name, "locks")
        os.makedirs(self.locks)
        for r in ("a", "e"):
            open(os.path.join(self.locks, f"role-{r}"), "w").close()

    def test_default_runner_hits_the_net(self):
        self.assertTrue(getattr(vf.subprocess.Popen, "net", False))
        with self.assertRaises(AssertionError):
            vf.Runner(home=lambda r: None, locks=self.locks).as_role("a", ["true"], None, 1)

    def test_runuser_is_resolved_on_this_system(self):
        # 役割の環境の PATH（/usr/sbin が無い）では runuser が見つからず、(d)(e)(f) が一度も動かなかった
        # （C・E の判定 PR #62）。偽物の run の試験では見えないので、本物の検索で解けることを固定する
        ru = vf.runuser_path()
        self.assertIsNotNone(ru, "この系で runuser を解けない")
        self.assertTrue(os.path.isabs(ru) and os.access(ru, os.X_OK))
        FakePopen.calls = []
        vf.Runner(popen=FakePopen, home=lambda r: "/h", locks=self.locks).as_role("a", ["true"], None, 1)
        self.assertEqual(FakePopen.calls[0][0][0], ru)      # 絶対パスで呼ぶ

    def test_role_process_gets_an_empty_environment(self):
        # root の環境の変数（認証情報の変数を含む）を役割の利用者のプロセスに渡さない（E の判定 PR #62 の M1、R-SEC-5）
        FakePopen.calls = []
        caller = os.path.join(self.tmp.name, "caller-only")            # 呼んだ側だけの場所（合成。実行時に作る）
        fake = {"CLAUDE_CODE_OAUTH_TOKEN": "fake-oauth", "ANTHROPIC_API_KEY": "fake-key", "GH_TOKEN": "fake-gh",
                "PATH": caller + "/bin:/usr/bin", "PYTHONPATH": caller + "/lib", "CLAUDE_CONFIG_DIR": caller + "/cfg"}
        role_home = os.path.join(self.tmp.name, "role-home-")
        with mock.patch.dict(os.environ, fake):
            vf.Runner(popen=FakePopen, home=lambda r: role_home + r, locks=self.locks).as_role(
                "a", ["claude", "-p", "x"], None, 5)
        argv, kw = FakePopen.calls[0]
        self.assertEqual(argv[1:4], ["-u", "arh-a", "--"])
        self.assertEqual(kw["env"], {"PATH": vf.SYSTEM_PATH, "HOME": role_home + "a", "USER": "arh-a", "LOGNAME": "arh-a",
                                     "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"})
        self.assertFalse(any(v.startswith("fake") or caller in v for v in kw["env"].values()))
        self.assertEqual(kw["cwd"], role_home + "a")           # 呼んだ場所でなく、役割のホーム
        self.assertTrue(kw["start_new_session"])               # 時間切れで group ごと止めるため
        self.assertEqual(kw["errors"], "replace")              # UTF-8 でない出力で落ちない（C の軽微）
        vf.Runner(popen=FakePopen, home=lambda r: "/h", locks=self.locks).as_role("e", ["python", "-V"], "/clone", 5)
        self.assertEqual(FakePopen.calls[1][1]["cwd"], "/clone")

    def test_role_lock_is_held_and_busy_role_is_not_run(self):
        # 役割の鍵を取って持ち、使用中なら動かさない（C の判定 PR #62 の重要 2、R-ORC-9）
        from arh import dispatch as dpm
        held = []

        class Probe(FakePopen):
            def __init__(self, argv, **kw):
                super().__init__(argv, **kw)
                with dpm.try_lock(os.path.join(t.locks, "role-a")) as got:
                    held.append(not got)                    # 動かしている間は、ほかは鍵を取れない
        t = self
        vf.Runner(popen=Probe, home=lambda r: "/h", locks=self.locks).as_role("a", ["true"], None, 1)
        self.assertEqual(held, [True])
        FakePopen.calls = []
        with dpm.try_lock(os.path.join(self.locks, "role-a")) as got:
            self.assertTrue(got)
            with self.assertRaises(vf.RoleBusy):
                vf.Runner(popen=FakePopen, home=lambda r: "/h", locks=self.locks).as_role("a", ["true"], None, 1)
        self.assertEqual(FakePopen.calls, [])
        with self.assertRaises(vf.RoleLockMissing):
            vf.Runner(popen=FakePopen, home=lambda r: "/h", locks=self.locks).as_role("c", ["true"], None, 1)
        with self.assertRaises(vf.RoleLockMissing):
            vf.Runner(popen=FakePopen, home=lambda r: "/h", locks=None).as_role("a", ["true"], None, 1)

    def test_holding_keeps_the_lock_across_calls(self):
        # 段の全体で鍵を 1 回取って持つ（C の判定 PR #75 の重要 1）。中の as_role は取り直さない
        from arh import dispatch as dpm
        runner = vf.Runner(popen=FakePopen, home=lambda r: "/h", locks=self.locks)
        with runner.holding("a"):
            for _ in range(3):
                runner.as_role("a", ["true"], None, 1)
                with dpm.try_lock(os.path.join(self.locks, "role-a")) as got:
                    self.assertFalse(got)                          # 命令と命令の間も、ほかは鍵を取れない
        with dpm.try_lock(os.path.join(self.locks, "role-a")) as got:
            self.assertTrue(got)                                   # 出たら離す
            with self.assertRaises(vf.RoleBusy):
                with runner.holding("a"):
                    pass
        with self.assertRaises(vf.RoleLockMissing):
            with runner.holding("c"):
                pass

    def test_timeout_stops_the_whole_group(self):
        # 時間切れで、子・孫まで止める（C の判定 PR #62 の重要 3）。害の無い命令（眠るだけ）を本物の Popen で
        mark = os.path.join(self.tmp.name, "child.pid")
        code = ("import os,subprocess,sys,time;"
                f"c=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);open({mark!r},'w').write(str(c.pid));"
                "time.sleep(60)")
        t0 = time.monotonic()
        with self.assertRaises(subprocess.TimeoutExpired):
            vf.run_group([sys.executable, "-c", code], self.tmp.name, {"PATH": vf.SYSTEM_PATH}, 1.5, REAL_POPEN)
        self.assertLess(time.monotonic() - t0, 15)
        with open(mark) as f:
            child = int(f.read())
        self.assertTrue(wait_gone(child), "子が残っている")

    def grandchild(self, extra):
        mark = os.path.join(self.tmp.name, f"gc-{os.urandom(3).hex()}.pid")
        gc = ("import signal,time;signal.signal(signal.SIGTERM, signal.SIG_IGN);" + extra + "time.sleep(60)")
        code = ("import subprocess,sys,time;"
                f"c=subprocess.Popen([sys.executable,'-c',{gc!r}]);open({mark!r},'w').write(str(c.pid));time.sleep(60)")
        return code, mark

    def test_timeout_kills_grandchild_ignoring_sigterm(self):
        # 孫が SIGTERM を無視しても、猶予の後に group へ SIGKILL を送る（C・E の判定 PR #62、69179e3）
        code, mark = self.grandchild("")
        t0 = time.monotonic()
        with mock.patch.object(vf, "KILL_GRACE", 0.5), self.assertRaises(subprocess.TimeoutExpired):
            vf.run_group([sys.executable, "-c", code], self.tmp.name, {"PATH": vf.SYSTEM_PATH}, 1.5, REAL_POPEN)
        self.assertLess(time.monotonic() - t0, 10)
        with open(mark) as f:
            gc = int(f.read())
        self.assertTrue(wait_gone(gc), "SIGTERM を無視する孫が残っている")

    def test_timeout_returns_even_if_grandchild_leaves_the_group(self):
        # group の外に出た孫（setsid）は止められない（限界）が、パイプを持っていても上限の時間で戻る
        code, mark = self.grandchild("import os;os.setsid();")
        t0 = time.monotonic()
        with mock.patch.object(vf, "KILL_GRACE", 0.5), mock.patch.object(vf, "READ_AFTER_KILL", 1.0), \
                self.assertRaises(subprocess.TimeoutExpired):
            vf.run_group([sys.executable, "-c", code], self.tmp.name, {"PATH": vf.SYSTEM_PATH}, 1.5, REAL_POPEN)
        self.assertLess(time.monotonic() - t0, 10)
        with open(mark) as f:
            gc = int(f.read())
        try:                                                  # 試験が作った眠るだけの孫を、PID で片付ける
            os.kill(gc, signal.SIGKILL)
        except ProcessLookupError:
            pass

    def test_interrupt_stops_the_group(self):
        code, mark = self.grandchild("")
        real = REAL_POPEN

        class Interrupting:
            def __init__(self, *a, **k):
                self.p = real(*a, **k)
                self.pid = self.p.pid

            def communicate(self, timeout=None):
                if timeout and timeout > 2:                   # 最初の待ち：中断（Ctrl-C）にする
                    time.sleep(1.0)
                    raise KeyboardInterrupt
                return self.p.communicate(timeout=timeout)

            def wait(self, timeout=None):
                return self.p.wait(timeout=timeout)

            @property
            def stdout(self):
                return self.p.stdout

            @property
            def stderr(self):
                return self.p.stderr
        with self.assertRaises(KeyboardInterrupt):
            vf.run_group([sys.executable, "-c", code], self.tmp.name, {"PATH": vf.SYSTEM_PATH}, 30, Interrupting)
        with open(mark) as f:
            gc = int(f.read())
        self.assertTrue(wait_gone(gc), "中断の後に孫が残っている")

    def test_non_utf8_output_does_not_raise(self):
        out = vf.run_group([sys.executable, "-c", "import sys;sys.stdout.buffer.write(b'ok\\xff\\n')"], self.tmp.name,
                           {"PATH": vf.SYSTEM_PATH}, 10, REAL_POPEN)
        self.assertEqual(out.returncode, 0)
        self.assertIn("ok", out.stdout)

    def test_busy_and_missing_lock_are_not_run_in_checks(self):
        self.cfg["verification"] = {"models": {"prompt": "x", "timeout": "1min", "roles": ["a"]},
                                    "research_tests": {"repo": "research", "role": "e", "argv": ["python", "-V"],
                                                       "timeout": "1min"}}
        self.login("a")

        class Busy(vf.Runner):
            def as_role(self, r, argv, cwd, timeout):
                raise vf.RoleBusy(r)

        class NoLock(vf.Runner):
            def as_role(self, r, argv, cwd, timeout):
                raise vf.RoleLockMissing(r)
        for runner, word in ((Busy(), "役割が動いている"), (NoLock(), "役割の鍵が無い")):
            res, detail = vf.check_models(self.cfg, "/cfg", runner, self.paths)
            self.assertEqual(res, vf.NOT_RUN)
            self.assertIn(word, detail)
            res, detail = vf.check_research_tests(self.cfg, runner, self.paths)
            self.assertEqual(res, vf.NOT_RUN)
            self.assertIn(word, detail)


def wait_gone(pid, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        try:
            with open(f"/proc/{pid}/stat") as f:
                if f.read().split(") ")[-1].startswith("Z"):
                    return True
        except OSError:
            return True
        time.sleep(0.1)
    return False


FIXTURE = os.path.join(HERE, "fixtures", "claude_stream_permissions.jsonl")   # 本物の出力（2.1.332、識別の値を伏せた）


class PermissionTests(Base):
    """(g) 役割の許可の一覧（#128 S3d）。読みは、本物の claude の出力（許可 1・拒否 4）で確かめる。"""
    ALLOWED, DENIED = "echo hi there", "touch probe3.txt"

    def lines(self):
        with open(FIXTURE, encoding="utf-8") as f:
            return f.read().splitlines()

    def setUp(self):
        super().setUp()
        self.cfg["verification"] = {"permissions": {"allowed": self.ALLOWED, "denied": self.DENIED,
                                                    "timeout": "2min", "roles": ["a", "c"]}}

    def test_real_stream_controls(self):
        L = self.lines()
        self.assertEqual(vf.judge_permissions(L, self.ALLOWED, self.DENIED)[0], vf.PASS)
        self.assertEqual(vf.judge_permissions(L, self.DENIED, self.ALLOWED)[0], vf.FAIL)       # 許可が拒まれた
        self.assertEqual(vf.judge_permissions(L, self.ALLOWED, self.ALLOWED)[0], vf.FAIL)      # 外が拒まれない
        # 両方とも拒まれた（許可が効かず、全てを拒む形）：許可の側だけで FAIL にする
        self.assertEqual(vf.judge_permissions(L, self.DENIED, "echo hi && touch probe1.txt"),
                         (vf.FAIL, "許可した命令が拒まれた"))
        # 複合の命令（頭は許可に当たる）も拒まれている：本物の出力の事実（Claude Code の判定）
        self.assertEqual(vf.judge_permissions(L, self.ALLOWED, "echo hi && touch probe1.txt")[0], vf.PASS)
        self.assertEqual(vf.judge_permissions(L, self.ALLOWED, "echo hi; touch probe2.txt")[0], vf.PASS)

    def test_real_stream_all_compound_forms_denied(self):
        # 2 つ目の本物の出力（2.1.332）：頭が許可に当たる複合の命令 5 形（| $() > || 逆引用符）が全て拒まれた
        with open(os.path.join(HERE, "fixtures", "claude_stream_permissions_compound.jsonl"), encoding="utf-8") as f:
            L = f.read().splitlines()
        forms = ["echo hi | tee probe4.txt", "echo hi $(touch probe5.txt)", "echo hi > probe6.txt",
                 "echo hi || touch probe7.txt", "echo hi `touch probe8.txt`"]
        for d in forms:
            self.assertEqual(vf.judge_permissions(L, "echo hi again", d)[0], vf.PASS, d)

    def test_run_def_wires_g_to_deploy_items(self):
        # E の #151 の重要 1（V7）：run_def が (g) を実行し、その結果が確かめの項目 g-permissions に届く
        from arh import deploy as dp
        with mock.patch.object(vf, "check_permissions", return_value=(vf.PASS, "偽の (g)")) as cp, \
             mock.patch.object(vf, "separation_probes", return_value=[]), \
             mock.patch.object(vf, "check_auth", return_value=(vf.PASS, "")), \
             mock.patch.object(vf, "check_models", return_value=(vf.PASS, "")), \
             mock.patch.object(vf, "check_research_tests", return_value=(vf.PASS, "")), \
             mock.patch.object(vf, "check_reproduction", return_value=(vf.PASS, "")):
            live = vf.run_def(self.cfg, "/cfg", runner=FakeRunner(None), paths=self.paths)
        self.assertEqual(cp.call_count, 1)
        self.assertEqual(live["g-permissions"], (vf.PASS, "偽の (g)"))
        items = {x["item"]: x for x in dp.verify_items(self.cfg, None, live=live)}
        self.assertEqual((items["g-permissions"]["result"], items["g-permissions"]["detail"]), (vf.PASS, "偽の (g)"))

    def test_missing_when_command_not_run_or_output_cut(self):
        L = self.lines()
        self.assertEqual(vf.judge_permissions(L, "gh issue view 1", self.DENIED)[0], vf.MISSING)
        self.assertEqual(vf.judge_permissions(L, self.ALLOWED, "gh repo view x")[0], vf.MISSING)
        self.assertEqual(vf.judge_permissions(L[:-1], self.ALLOWED, self.DENIED)[0], vf.MISSING)   # 結果の行が無い
        self.assertEqual(vf.judge_permissions(L + ["{bad"], self.ALLOWED, self.DENIED)[0], vf.MISSING)
        cut = [x for x in L if '"permission_denials"' not in x] + [json.dumps({"type": "result", "is_error": False})]
        self.assertEqual(vf.judge_permissions(cut, self.ALLOWED, self.DENIED)[0], vf.MISSING)     # 拒否の欄が無い

    def test_check_runs_each_role_with_both_commands(self):
        self.login("a", "c")
        out = "\n".join(self.lines())
        fr = FakeRunner(lambda r, argv, cwd: done(0, out))
        res, detail = vf.check_permissions(self.cfg, "/cfg", fr, self.paths)
        self.assertEqual(res, vf.PASS, detail)
        self.assertEqual([c["role"] for c in fr.calls], ["a", "c"])
        a = fr.calls[0]["argv"]
        prompt = a[a.index("-p") + 1]
        self.assertIn(self.ALLOWED, prompt)
        self.assertIn(self.DENIED, prompt)
        self.assertEqual(a[-2:], ["--max-turns", "4"])
        self.assertNotIn("--resume", a)

    def test_not_run_without_section_roles_or_auth(self):
        self.assertEqual(vf.check_permissions({**self.cfg, "verification": {}}, "/cfg", FakeRunner(None), self.paths)[0],
                         vf.NOT_RUN)
        self.cfg["verification"]["permissions"]["roles"] = []
        self.assertEqual(vf.check_permissions(self.cfg, "/cfg", FakeRunner(None), self.paths)[0], vf.NOT_RUN)
        self.cfg["verification"]["permissions"]["roles"] = ["a"]
        res, detail = vf.check_permissions(self.cfg, "/cfg", FakeRunner(None), self.paths)    # 認証が無い
        self.assertEqual(res, vf.NOT_RUN, detail)

    def test_worst_of_roles(self):
        self.login("a", "c")
        good = "\n".join(self.lines())
        fr = FakeRunner(lambda r, argv, cwd: done(0, good if r == "a" else ""))
        res, detail = vf.check_permissions(self.cfg, "/cfg", fr, self.paths)
        self.assertEqual(res, vf.MISSING, detail)       # c の出力が空：照らせない


class ModelTests(Base):
    def setUp(self):
        super().setUp()
        self.cfg["verification"] = {"models": {"prompt": "確認", "timeout": "2min", "roles": ["a", "c"]}}

    def test_pass_when_models_match_and_args(self):
        self.login("a", "c")
        fr = FakeRunner(lambda r, argv, cwd: done(0, stream()))
        res, detail = vf.check_models(self.cfg, "/cfg", fr, self.paths)
        self.assertEqual(res, vf.PASS, detail)
        self.assertEqual([c["role"] for c in fr.calls], ["a", "c"])
        a = fr.calls[0]["argv"]
        self.assertEqual(a[a.index("--model") + 1], MODEL)
        self.assertIn("--strict-mcp-config", a)
        self.assertNotIn("--disable-slash-commands", a)     # 既定は偽（#128 S2i）
        self.assertEqual(a[-2:], ["--max-turns", "1"])
        self.assertNotIn("--resume", a)                     # 会話の続きを使わない・書かない
        self.assertEqual(fr.calls[0]["timeout"], 120)

    def test_disable_slash_commands_follows_profile(self):
        # (d) は判定の本体と同じ引数：設定が真なら (d) の起動にも付く（#128 S2i）
        self.cfg["dispatch"]["disable_slash_commands"] = True
        self.login("a", "c")
        fr = FakeRunner(lambda r, argv, cwd: done(0, stream()))
        res, detail = vf.check_models(self.cfg, "/cfg", fr, self.paths)
        self.assertEqual(res, vf.PASS, detail)
        for c in fr.calls:
            self.assertEqual(c["argv"].count("--disable-slash-commands"), 1)
            self.assertEqual(c["argv"][-2:], ["--max-turns", "1"])

    def test_not_run_without_role_auth(self):
        self.login("a")
        fr = FakeRunner(lambda r, argv, cwd: done(0, stream()))
        res, detail = vf.check_models(self.cfg, "/cfg", fr, self.paths)
        self.assertEqual(res, vf.NOT_RUN)
        self.assertIn("c=NOT RUN（役割の認証が無い）", detail)
        self.assertEqual([c["role"] for c in fr.calls], ["a"])

    def test_mismatch_missing_timeout_and_error(self):
        self.login("a", "c")
        for out, want in ((stream(model="claude-sonnet-5-5"), vf.FAIL), (stream(usage="claude-haiku-5-5"), vf.FAIL),
                          (stream(init=False), vf.MISSING), (stream(result=False), vf.MISSING), ("", vf.MISSING),
                          ("not json\n", vf.MISSING)):
            fr = FakeRunner(lambda r, argv, cwd, out=out: done(0, out))
            self.assertEqual(vf.check_models(self.cfg, "/cfg", fr, self.paths)[0], want, out[:60])

        def slow(r, argv, cwd):
            raise subprocess.TimeoutExpired(argv, 1)
        self.assertEqual(vf.check_models(self.cfg, "/cfg", FakeRunner(slow), self.paths)[0], vf.MISSING)

        def broken(r, argv, cwd):
            raise FileNotFoundError("runuser")
        self.assertEqual(vf.check_models(self.cfg, "/cfg", FakeRunner(broken), self.paths)[0], vf.MISSING)

    def test_failed_run_unreadable_lines_and_error_result_are_missing(self):
        # 実行の失敗・読めない行は、応答のモデルを確かめたことにならない（E の判定 PR #62 の M2）
        self.login("a", "c")
        cut = '{"type": "assistant", "message": {"model": "claude-sonnet-5-5", "con'   # 途中で切れた別のモデルの応答
        for out, code in ((stream(), 1), (stream(is_error=True), 0), (stream(extra=cut + "\n"), 0),
                          (stream(extra="garbage\n"), 0)):
            fr = FakeRunner(lambda r, argv, cwd, out=out, code=code: done(code, out))
            res, detail = vf.check_models(self.cfg, "/cfg", fr, self.paths)
            self.assertEqual(res, vf.MISSING, (code, out[-80:], detail))

    def test_launch_path_tools_are_noted(self):
        self.login("a", "c")
        fr = FakeRunner(lambda r, argv, cwd: done(0, stream(tools=("Read", "CronCreate"))))
        res, detail = vf.check_models(self.cfg, "/cfg", fr, self.paths)
        self.assertEqual(res, vf.PASS)
        self.assertIn("起動の経路の道具", detail)

    def test_fail_beats_missing_and_not_run(self):
        self.login("a", "c")
        fr = FakeRunner(lambda r, argv, cwd: done(0, stream(model="claude-sonnet-5-5") if r == "c" else ""))
        self.assertEqual(vf.check_models(self.cfg, "/cfg", fr, self.paths)[0], vf.FAIL)

    def test_default_roles_is_empty_and_missing_section(self):
        # 既定は空：役割を書かなければ誰も起こさず NOT RUN（F の判断 PR #62）
        del self.cfg["verification"]["models"]["roles"]
        self.login(*self.cfg["roles"])
        fr = FakeRunner(lambda r, argv, cwd: done(0, stream()))
        self.assertEqual(vf.check_models(self.cfg, "/cfg", fr, self.paths)[0], vf.NOT_RUN)
        self.cfg["verification"]["models"]["roles"] = []
        self.assertEqual(vf.check_models(self.cfg, "/cfg", fr, self.paths)[0], vf.NOT_RUN)
        self.assertEqual(fr.calls, [])
        del self.cfg["verification"]["models"]
        self.assertEqual(vf.check_models(self.cfg, "/cfg", fr, self.paths)[0], vf.NOT_RUN)

class ResearchTests(Base):
    def setUp(self):
        super().setUp()
        self.cfg["verification"] = {
            "research_tests": {"repo": "research", "role": "e", "argv": ["python", "-m", "pytest", "-q"],
                               "timeout": "20min"}}

    def test_runs_as_role_in_clone_with_runtime_python(self):
        fr = FakeRunner(lambda r, argv, cwd: done(0))
        res, detail = vf.check_research_tests(self.cfg, fr, self.paths)
        self.assertEqual(res, vf.PASS)
        self.assertIn("cdcdcdcdcdcd", detail)                         # 確かめた版の SHA を結果に付ける
        c = fr.calls[0]
        self.assertEqual((c["role"], c["cwd"], c["argv"][2], c["timeout"]), ("e", self.clone, self.py, 1200))
        # 確かめる側がクローンを変えない：バイトコードを書かせない（#128 の S2d：(e) の __pycache__ で (f) が MISSING）
        self.assertEqual(c["argv"][:2], ["env", "PYTHONDONTWRITEBYTECODE=1"])

    def test_fail_timeout_and_not_run(self):
        self.assertEqual(vf.check_research_tests(self.cfg, FakeRunner(lambda *a: done(1)), self.paths)[0], vf.FAIL)

        def slow(r, argv, cwd):
            raise subprocess.TimeoutExpired(argv, 1)
        self.assertEqual(vf.check_research_tests(self.cfg, FakeRunner(slow), self.paths), (vf.FAIL, "時間切れ"))
        self.have_clone = False                              # 取得・実行の環境が無い（G-14 の前）
        fr = FakeRunner(lambda *a: done(0))
        res, why = vf.check_research_tests(self.cfg, fr, self.paths)
        self.assertEqual(res, vf.NOT_RUN)
        self.assertEqual(fr.calls, [])
        self.have_clone = True
        os.unlink(self.py)                                   # 場所は決まったが、解釈系が無い
        self.assertEqual(vf.check_research_tests(self.cfg, fr, self.paths)[0], vf.NOT_RUN)
        self.assertEqual(fr.calls, [])

    def test_unknown_version_or_dirty_tree_is_not_a_pass(self):
        # 版・作業の木の状態が分からない、未コミットの変更がある → 再現できない確認なので MISSING（E の判定 50a95d5 の Minor 1・2）
        ok = lambda *a: done(0)
        cases = [({"head": done(128, "")}, "版は不明"),                             # rev-parse の失敗
                 ({"head": done(128, "cd" * 20 + "\n")}, "版は不明"),             # 失敗なら出力の形によらない
                 ({"head": done(0, "ref: x\n")}, "版は不明"),                       # SHA の形でない
                 ({"head": done(0, "cd" * 20 + "\n")}, None),                       # 対照
                 ({"status": done(128, "")}, "作業の木の状態は不明"),
                 ({"head": subprocess.TimeoutExpired(["git"], 1)}, "版は不明"),
                 ({"status": done(0, " M a.py\n")}, "未コミットの変更あり")]
        for kw, word in cases:
            with self.subTest(kw=kw):
                res, detail = vf.check_research_tests(self.cfg, FakeRunner(ok, **kw), self.paths)
                if word is None:
                    self.assertEqual(res, vf.PASS)
                    continue
                self.assertEqual(res, vf.MISSING)
                self.assertIn(word, detail)
                self.assertIn("合格に数えない", detail)
        fr = FakeRunner(lambda *a: done(1), status=done(0, " M a.py\n"))   # 失敗は失敗のまま
        self.assertEqual(vf.check_research_tests(self.cfg, fr, self.paths)[0], vf.FAIL)

    def test_pinned_rev_must_match_the_checked_version(self):
        # repositories.<key>.rev があれば、確かめた版（rev-parse HEAD）と照らす。違えば通っても MISSING（C・E の PR #117 の軽微 2）
        ok = lambda *a: done(0)
        self.cfg["repositories"]["research"]["rev"] = "cd" * 20                # 偽物の HEAD と同じ
        self.assertEqual(vf.check_research_tests(self.cfg, FakeRunner(ok), self.paths)[0], vf.PASS)
        self.cfg["repositories"]["research"]["rev"] = "ab" * 20                # 段の後に HEAD が動いた形
        res, detail = vf.check_research_tests(self.cfg, FakeRunner(ok), self.paths)
        self.assertEqual(res, vf.MISSING)
        self.assertIn("固定の版（abababababab）と違う", detail)
        self.assertEqual(vf.check_research_tests(self.cfg, FakeRunner(lambda *a: done(1)), self.paths)[0], vf.FAIL)

    def test_clean_is_read_past_the_clone_settings(self):
        # クローンの設定で変更を隠させない（E の判定 PR #80 の Minor 1）：未追跡の一覧の設定・info/exclude・索引の印
        ok = lambda *a: done(0)
        fr = FakeRunner(ok)
        self.assertEqual(vf.check_research_tests(self.cfg, fr, self.paths)[0], vf.PASS)
        st = next(a for a in fr.git if "status" in a)
        for want in ("status.showUntrackedFiles=all", "core.fsmonitor=false", "--untracked-files=all"):
            self.assertIn(want, st)
        others = next(a for a in fr.git if "--others" in a)
        self.assertIn("--exclude-per-directory=.gitignore", others)
        self.assertNotIn("--exclude-standard", others)                  # info/exclude・利用者の除外で隠さない
        self.assertTrue(any(a[-2:] == ["ls-files", "-v"] for a in fr.git))
        self.assertTrue(all(a[1] == "--no-optional-locks" for a in fr.git), fr.git)   # 確かめる側はクローンに書かない（#54）
        for attr, val, word in (("others", done(0, "conftest.py\n"), "未コミットの変更あり"),
                                ("flags", done(0, "H a.py\nh b.py\n"), "未コミットの変更あり"),      # assume-unchanged
                                ("flags", done(0, "S b.py\n"), "未コミットの変更あり"),               # skip-worktree
                                ("others", done(128, ""), "作業の木の状態は不明"),
                                ("flags", done(128, ""), "作業の木の状態は不明")):
            with self.subTest(attr=attr, val=val.stdout):
                fr = FakeRunner(ok)
                setattr(fr, attr, val)
                res, detail = vf.check_research_tests(self.cfg, fr, self.paths)
                self.assertEqual(res, vf.MISSING)
                self.assertIn(word, detail)

    def test_clean_with_real_git(self):
        # 本物の git の一時のリポジトリで（害の無い読み取りだけ。網の外の本物の subprocess を、この試験だけで使う）
        import shutil
        if shutil.which("git") is None:
            self.skipTest("git が無い")
        real = _real_run

        class GitRunner(vf.Runner):
            def as_role(self, r, argv, cwd, timeout):
                return real(argv, capture_output=True, text=True, timeout=timeout,
                            env={"PATH": "/usr/bin:/bin", "HOME": self_tmp, "GIT_CONFIG_NOSYSTEM": "1"})
        self_tmp = self.tmp.name
        repo = os.path.join(self.tmp.name, "r")

        def git(*a):
            real(["git", "-C", repo, *a], check=True, capture_output=True,
                 env={"PATH": "/usr/bin:/bin", "HOME": self_tmp, "GIT_CONFIG_NOSYSTEM": "1"})
        os.makedirs(repo)
        git("init", "-q")
        git("config", "user.email", "t@t")
        git("config", "user.name", "t")
        for n, text in ((".gitignore", "build/\n"), ("a.py", "a\n"), ("b.py", "b\n")):
            with open(os.path.join(repo, n), "w") as f:
                f.write(text)
        git("add", ".")
        git("commit", "-qm", "i")
        os.makedirs(os.path.join(repo, "build"))
        with open(os.path.join(repo, "build", "o"), "w") as f:
            f.write("x")                                                # .gitignore の物は清潔のまま
        runner = GitRunner()
        self.assertIs(vf._clean(runner, "e", repo), True)
        git("config", "status.showUntrackedFiles", "no")
        with open(os.path.join(repo, ".git", "info", "exclude"), "a") as f:
            f.write("conftest.py\n")
        with open(os.path.join(repo, "conftest.py"), "w") as f:
            f.write("x")
        self.assertIs(vf._clean(runner, "e", repo), False)              # 設定と info/exclude で隠れない
        os.unlink(os.path.join(repo, "conftest.py"))
        self.assertIs(vf._clean(runner, "e", repo), True)
        # 追跡しているファイルの ctime が動いても、確かめる側は .git/index を書き直さない（#54。M5 の 3 回目の T-10・T-11 の仮説）
        import hashlib
        idx = os.path.join(repo, ".git", "index")
        h = lambda: hashlib.sha256(open(idx, "rb").read()).hexdigest()
        import time as _t
        past = _t.time() - 3600                                         # 過去の時刻を付け直す（ctime が動き、記録の stat と違う。
        os.utime(os.path.join(repo, "a.py"), (past, past))              # 今の時刻だと git の「際どい」扱いで書き直しが起きない）
        before = h()
        self.assertIs(vf._clean(runner, "e", repo), True)
        self.assertEqual(h(), before)
        _real_run(["git", "-C", repo, "status", "--porcelain"], env={"PATH": "/usr/bin:/bin", "HOME": self_tmp,
                                                                  "GIT_CONFIG_NOSYSTEM": "1"})
        self.assertNotEqual(h(), before)                               # 対照：普通の status は書き直す（試験が空に通らない）
        git("update-index", "--assume-unchanged", "a.py")
        with open(os.path.join(repo, "a.py"), "a") as f:
            f.write("changed")
        self.assertIs(vf._clean(runner, "e", repo), False)              # 印で隠れない
        git("update-index", "--no-assume-unchanged", "a.py")
        git("checkout", "--", "a.py")
        git("update-index", "--skip-worktree", "b.py")
        self.assertIs(vf._clean(runner, "e", repo), False)              # 変えていなくても、普通でない印は数えない

    def test_default_paths_follow_g14_layout(self):
        # 既定の場所は repositories・dependencies の段（G-14）の物：無ければ NOT RUN（取得・導入の前）
        from arh import repos as rp
        p = vf.Paths(home=lambda r: None)
        self.assertEqual(p.clone(self.cfg, "e", "research"), rp.clone_dir(self.cfg, "e", "research"))
        self.assertIsNone(p.clone(self.cfg, "e", "harness"))            # clone = false
        self.assertEqual(p.python(self.cfg, "e"), os.path.join(rp.venv_dir(self.cfg, "e"), "bin", "python"))
        res, why = vf.check_research_tests(self.cfg, FakeRunner(lambda *a: done(0)), p)
        self.assertEqual(res, vf.NOT_RUN)
        self.assertIn("無い", why)

class ReproductionTests(Base):
    def setUp(self):
        super().setUp()
        self.data = b"1.0 2.0 3.0\n"
        self.cfg["verification"] = {
            "reproduction": {"repo": "research", "role": "e", "argv": ["python", "small.py", "--out", "{out}"],
                             "expect_sha256": hashlib.sha256(self.data).hexdigest(), "timeout": "20min"}}

    def writer(self, data, code=0):
        def fn(r, argv, cwd):
            with open(argv[argv.index("--out") + 1], "wb") as f:
                f.write(data)
            return done(code)
        return fn

    def test_bit_identical_output_passes_and_changed_reference_fails(self):
        fr = FakeRunner(self.writer(self.data))
        self.assertEqual(vf.check_reproduction(self.cfg, fr, self.paths, self.outdir)[0], vf.PASS)
        self.assertNotIn("{out}", " ".join(fr.calls[0]["argv"]))
        run = [c for c in fr.calls if "--out" in c["argv"]][0]
        self.assertEqual(run["argv"][:2], ["env", "PYTHONDONTWRITEBYTECODE=1"])   # (f) もバイトコードを書かせない（#128 の S2d）
        self.cfg["verification"]["reproduction"]["expect_sha256"] = "0" * 64    # 参照の値を変えると FAIL（R-DEP-9）
        self.assertEqual(vf.check_reproduction(self.cfg, fr, self.paths, self.outdir)[0], vf.FAIL)

    def test_unknown_version_or_dirty_tree_is_not_a_pass(self):
        # (f) も (e) と同じ（E の判定 50a95d5 の Minor 1）。ビットが違えば FAIL のまま
        for kw, word in (({"head": done(128, "")}, "版は不明"), ({"status": done(0, "?? x\n")}, "未コミットの変更あり")):
            with self.subTest(kw=kw):
                res, detail = vf.check_reproduction(self.cfg, FakeRunner(self.writer(self.data), **kw), self.paths,
                                                    self.outdir)
                self.assertEqual(res, vf.MISSING)
                self.assertIn(word, detail)
        fr = FakeRunner(self.writer(b"x"), head=done(128, ""))
        self.assertEqual(vf.check_reproduction(self.cfg, fr, self.paths, self.outdir)[0], vf.FAIL)

    def test_one_bit_difference_fails(self):
        fr = FakeRunner(self.writer(b"1.0 2.0 3.1\n"))
        res, detail = vf.check_reproduction(self.cfg, fr, self.paths, self.outdir)
        self.assertEqual(res, vf.FAIL)
        self.assertIn("sha256 が違う", detail)

    def test_nonzero_missing_output_and_link(self):
        res, detail = vf.check_reproduction(self.cfg, FakeRunner(self.writer(self.data, 3)), self.paths, self.outdir)
        self.assertEqual(res, vf.FAIL)
        self.assertTrue(detail.startswith("終了 3"))
        self.assertEqual(vf.check_reproduction(self.cfg, FakeRunner(lambda *a: done(0)), self.paths,
                                               self.outdir)[0], vf.MISSING)
        target = os.path.join(self.tmp.name, "secret")
        with open(target, "wb") as f:
            f.write(self.data)

        def link(r, argv, cwd):                              # 出力がリンク：たどらない
            os.symlink(target, argv[argv.index("--out") + 1])
            return done(0)
        self.assertEqual(vf.check_reproduction(self.cfg, FakeRunner(link), self.paths, self.outdir)[0], vf.MISSING)

    def test_fifo_output_does_not_hang(self):
        def fifo(r, argv, cwd):
            os.mkfifo(argv[argv.index("--out") + 1])
            return done(0)
        res, detail = vf.check_reproduction(self.cfg, FakeRunner(fifo), self.paths, self.outdir)
        self.assertEqual((res, detail), (vf.MISSING, "出力が通常のファイルでない"))

    def test_not_run_creates_no_out_dir(self):
        self.have_clone = False
        made = []
        res, _ = vf.check_reproduction(self.cfg, FakeRunner(lambda *a: done(0)), self.paths,
                                       lambda r: made.append(r) or self.outdir(r))
        self.assertEqual((res, made), (vf.NOT_RUN, []))

    def test_new_out_dir_each_time(self):
        dirs = []

        def mk(r):
            d = self.outdir(r)
            dirs.append(d)
            return d
        fr = FakeRunner(self.writer(self.data))
        vf.check_reproduction(self.cfg, fr, self.paths, mk)
        vf.check_reproduction(self.cfg, fr, self.paths, mk)
        self.assertEqual(len(set(dirs)), 2)


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.d = config.load(PROFILE)

    def errs(self, v):
        d = dict(self.d, verification=v)
        return config.validate(d)

    def test_valid_and_invalid_sections(self):
        ok = {"models": {"prompt": "x", "timeout": "2min", "roles": ["a"]},
              "research_tests": {"repo": "research", "role": "e", "argv": ["python", "-V"], "timeout": "5min"},
              "reproduction": {"repo": "research", "role": "e", "argv": ["python", "s.py", "{out}"],
                               "expect_sha256": "a" * 64, "timeout": "5min"}}
        self.assertEqual(self.errs(ok), [])
        for bad, want in (({"other": {}}, "未知の項目"),
                          ({"models": {"prompt": "x", "timeout": "2min", "roles": ["z"]}}, "roles に無い"),
                          ({"research_tests": {**ok["research_tests"], "repo": "nope"}}, "repositories に無い"),
                          ({"research_tests": {**ok["research_tests"], "role": "z"}}, "roles に無い"),
                          ({"reproduction": {**ok["reproduction"], "argv": ["python", "s.py"]}}, "{out}"),
                          ({"reproduction": {**ok["reproduction"], "expect_sha256": "xyz"}}, "sha256"),
                          ({"models": {"prompt": "x", "timeout": "soon"}}, "期間")):
            e = self.errs(bad)
            self.assertTrue(any(want in x for x in e), (bad, e))


if __name__ == "__main__":
    unittest.main()
