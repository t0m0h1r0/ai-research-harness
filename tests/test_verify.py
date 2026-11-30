"""arh/verify.py（R-DEP-9 の (d)(e)(f)、#57）の試験。**既定が偽物**：試験の全体で、命令の実行（subprocess.run）を
「呼ばれたら失敗」に差し替える。試験は記録するだけの偽物の Runner と、一時の場所を指す Paths を渡す。"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from unittest import mock

from arh import config
from arh import verify as vf

HERE = os.path.dirname(os.path.abspath(__file__))
PROFILE = os.path.join(HERE, "..", "profiles", "basilisk-cupy", "project.toml")
MODEL = "claude-opus-5-5"
_nets = []


def setUpModule():
    def no_run(*a, **k):
        raise AssertionError("本物の命令に届いた（試験は偽物の Runner を渡す）")
    no_run.net = True
    n = mock.patch.object(vf.subprocess, "run", no_run)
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


class FakeRunner(vf.Runner):
    def __init__(self, fn):
        super().__init__()
        self.fn, self.calls = fn, []

    def as_role(self, r, argv, cwd, timeout):
        self.calls.append({"role": r, "argv": argv, "cwd": cwd, "timeout": timeout})
        return self.fn(r, argv, cwd)


def done(code=0, out=""):
    return subprocess.CompletedProcess([], code, out, "")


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


class NetTests(Base):
    def test_default_runner_hits_the_net(self):
        self.assertTrue(getattr(vf.subprocess.run, "net", False))
        with self.assertRaises(AssertionError):
            vf.Runner(home=lambda r: None).as_role("a", ["true"], None, 1)

    def test_role_process_gets_an_empty_environment(self):
        # root の環境の変数（認証情報の変数を含む）を役割の利用者のプロセスに渡さない（E の判定 PR #62 の M1、R-SEC-5）
        seen = []

        def run(argv, **kw):
            seen.append((argv, kw))
            return done(0)
        caller = os.path.join(self.tmp.name, "caller-only")            # 呼んだ側だけの場所（合成。実行時に作る）
        fake = {"CLAUDE_CODE_OAUTH_TOKEN": "fake-oauth", "ANTHROPIC_API_KEY": "fake-key", "GH_TOKEN": "fake-gh",
                "PATH": caller + "/bin:/usr/bin", "PYTHONPATH": caller + "/lib", "CLAUDE_CONFIG_DIR": caller + "/cfg"}
        role_home = os.path.join(self.tmp.name, "role-home-")
        with mock.patch.dict(os.environ, fake):
            vf.Runner(run=run, home=lambda r: role_home + r).as_role("a", ["claude", "-p", "x"], None, 5)
        argv, kw = seen[0]
        self.assertEqual(argv[:4], ["runuser", "-u", "arh-a", "--"])
        self.assertEqual(kw["env"], {"PATH": vf.SYSTEM_PATH, "HOME": role_home + "a", "USER": "arh-a", "LOGNAME": "arh-a",
                                     "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"})
        self.assertFalse(any(v.startswith("fake") or caller in v for v in kw["env"].values()))
        self.assertEqual(kw["cwd"], role_home + "a")           # 呼んだ場所でなく、役割のホーム
        vf.Runner(run=run, home=lambda r: "/h").as_role("e", ["python", "-V"], "/clone", 5)
        self.assertEqual(seen[1][1]["cwd"], "/clone")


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
        self.assertEqual(a[-2:], ["--max-turns", "1"])
        self.assertNotIn("--resume", a)                     # 会話の続きを使わない・書かない
        self.assertEqual(fr.calls[0]["timeout"], 120)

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
        self.assertEqual(vf.check_research_tests(self.cfg, fr, self.paths), (vf.PASS, "終了 0"))
        c = fr.calls[0]
        self.assertEqual((c["role"], c["cwd"], c["argv"][0], c["timeout"]), ("e", self.clone, self.py, 1200))

    def test_fail_timeout_and_not_run(self):
        self.assertEqual(vf.check_research_tests(self.cfg, FakeRunner(lambda *a: done(1)), self.paths)[0], vf.FAIL)

        def slow(r, argv, cwd):
            raise subprocess.TimeoutExpired(argv, 1)
        self.assertEqual(vf.check_research_tests(self.cfg, FakeRunner(slow), self.paths), (vf.FAIL, "時間切れ"))
        self.have_clone = False                              # 取得・実行の環境が無い（G-14 の前）
        fr = FakeRunner(lambda *a: done(0))
        res, why = vf.check_research_tests(self.cfg, fr, self.paths)
        self.assertEqual(res, vf.NOT_RUN)
        self.assertIn("G-14", why)
        self.assertEqual(fr.calls, [])
        self.have_clone = True
        os.unlink(self.py)                                   # 場所は決まったが、解釈系が無い
        self.assertEqual(vf.check_research_tests(self.cfg, fr, self.paths)[0], vf.NOT_RUN)
        self.assertEqual(fr.calls, [])

    def test_default_paths_are_not_run_until_g14(self):
        res, why = vf.check_research_tests(self.cfg, FakeRunner(lambda *a: done(0)), vf.Paths(home=lambda r: None))
        self.assertEqual(res, vf.NOT_RUN)
        self.assertIn("未実装", why)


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
        self.cfg["verification"]["reproduction"]["expect_sha256"] = "0" * 64    # 参照の値を変えると FAIL（R-DEP-9）
        self.assertEqual(vf.check_reproduction(self.cfg, fr, self.paths, self.outdir)[0], vf.FAIL)

    def test_one_bit_difference_fails(self):
        fr = FakeRunner(self.writer(b"1.0 2.0 3.1\n"))
        res, detail = vf.check_reproduction(self.cfg, fr, self.paths, self.outdir)
        self.assertEqual(res, vf.FAIL)
        self.assertIn("sha256 が違う", detail)

    def test_nonzero_missing_output_and_link(self):
        self.assertEqual(vf.check_reproduction(self.cfg, FakeRunner(self.writer(self.data, 3)), self.paths,
                                               self.outdir), (vf.FAIL, "終了 3"))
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
