"""tools/ops/launch_approved.py（研究用の計算の起動だけを通す道具。ユーザーの判断その 61 の 3）の試験。
本物の git で、偽の遠隔と作業の場所を作る。起動は偽の run で受け、何も流さない。"""
import contextlib
import importlib.util
import io
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("launch_approved", os.path.join(HERE, "..", "tools", "ops", "launch_approved.py"))
la = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(la)


def g(cwd, *a):
    return subprocess.run(["git", "-C", cwd, *a], check=True, capture_output=True, text=True).stdout.strip()


class LaunchApproved(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        bare = os.path.join(self.root, "remote", "t0m0h1r0", "basilisk-cupy.git")
        os.makedirs(bare)
        g(bare, "init", "-q", "--bare", "-b", "main")
        self.wt = os.path.join(self.root, "work", "wt")
        os.makedirs(self.wt)
        g(self.wt, "init", "-q", "-b", "main")
        g(self.wt, "config", "user.email", "t")
        g(self.wt, "config", "user.name", "t")
        for p, text in (("tools/ops/job_state.py", "# job_state\n"), ("prototypes/g1/run.py", "print(1)\n"),
                        ("prototypes/__init__.py", ""), ("prototypes/g1/__init__.py", ""), (".gitignore", "*.pyc\n")):
            os.makedirs(os.path.dirname(os.path.join(self.wt, p)) or self.wt, exist_ok=True)
            with open(os.path.join(self.wt, p), "w") as f:
                f.write(text)
        g(self.wt, "add", "-A")
        g(self.wt, "commit", "-qm", "base")
        g(self.wt, "remote", "add", "origin", bare)
        g(self.wt, "push", "-q", "origin", "main")
        g(self.wt, "fetch", "-q", "origin")
        self.c = g(self.wt, "rev-parse", "HEAD")
        self.job = os.path.join(self.root, "work", "jobs", "j1")
        os.makedirs(os.path.dirname(self.job))
        self.roots = [os.path.join(self.root, "work")]
        self.calls = []

    def run_(self, argv):
        def fake(cmd, cwd=None, env=None):
            self.calls.append((cmd, cwd, {k: env[k] for k in la.ENV_NAMES if k in env}))
            return subprocess.CompletedProcess(cmd, 0)
        return la.main(argv, roots=self.roots, run=fake)

    def base(self, cmd=None, scripts=("prototypes/g1/run.py",), env=(), commit=None, job=None, cwd=None):
        a = ["--cwd", cwd or self.wt, "--job", job or self.job, "--commit", commit or self.c]
        for s in scripts:
            a += ["--script", s]
        for e in env:
            a += ["--env", e]
        return a + ["--"] + (cmd or ["python3", "-m", "prototypes.g1.run", "out.json"])

    def test_positive_forms(self):
        self.assertEqual(self.run_(self.base(env=("OMP_NUM_THREADS=1", "WORKERS=4"))), 0)
        cmd, cwd, env = self.calls[-1]
        self.assertEqual(cmd[:4], ["python3", "-I", "tools/ops/job_state.py", "launch"])
        self.assertEqual(cmd[cmd.index("--") + 1:], ["python3", "-m", "prototypes.g1.run", "out.json"])
        self.assertIn("--commit", cmd)
        self.assertEqual((cwd, env), (self.wt, {"OMP_NUM_THREADS": "1", "WORKERS": "4"}))
        venv = os.path.join(self.root, "work", "clone", ".venv", "bin", "python")
        self.assertEqual(self.run_(self.base(cmd=[venv, "prototypes/g1/run.py"])), 0)

    def refused(self, argv, why):
        """why: the reason text that must be in the refusal (which check refused it)."""
        n = len(self.calls)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = self.run_(argv)
        self.assertEqual(code, 2, why)
        self.assertEqual(len(self.calls), n, why)                # 何も流さない
        self.assertIn(why, err.getvalue())

    def test_negative_forms(self):
        cases = [
            (self.base(cmd=["sh", "-c", "touch x"]), "(e) python でない：sh"),
            (self.base(cmd=["python3", "-c", "import os"]), "(e) 命令は"),
            (self.base(cmd=["python3", "-m", "http.server"]), "(e) -m のモジュールが --script に無い：http.server"),
            (self.base(cmd=["python3", "other.py"]), "(e) 命令は"),
            (self.base(cmd=["/tmp/x/bin/python", "prototypes/g1/run.py"]), "(e) python でない"),
            (self.base(env=("LD_PRELOAD=1",)), "(f) 許していない環境の変数：LD_PRELOAD"),
            (self.base(env=("WORKERS=4;rm",)), "(f) 許していない環境の変数：WORKERS=4;rm"),
            (self.base(job="/etc/arh-job"), "(g) 仕事の置き場が許した場所の下でない"),
            (self.base(commit="abc"), "(b) --commit は 40 桁"),
            (self.base(commit="1" * 40), "(b) 作業の場所の HEAD"),
            (self.base(scripts=("prototypes/g1/nope.py",)), "(c) 台本がコミットに無い"),
            (self.base(scripts=("../x.py",)), "(c) 台本の形が違う"),
            (self.base(scripts=()), "--script が無い"),
            (self.base(cwd=os.path.join(self.root)), "(a) 作業の場所が無いか、許した場所の下でない"),
            (self.base()[:-4], "-- の後ろに命令が無い"),
            ([x for x in self.base() if x != "--"], "命令は -- の後ろに置く"),
            (["--cwd", self.wt] + self.base(), "--cwd が 2 回"),
        ]
        for argv, frag in cases:
            self.refused(argv, frag)

    def test_state_of_the_working_place(self):
        with open(os.path.join(self.wt, "json.py"), "w") as f:      # 追跡していない差し替え
            f.write("x = 1\n")
        self.refused(self.base(), "(c2)")
        os.remove(os.path.join(self.wt, "json.py"))
        with open(os.path.join(self.wt, "json.pyc"), "w") as f:     # 無視された差し替え
            f.write("x")
        self.refused(self.base(), "(c2)")
        os.remove(os.path.join(self.wt, "json.pyc"))
        os.makedirs(os.path.join(self.wt, "prototypes", "g1", "__pycache__"))
        with open(os.path.join(self.wt, "prototypes", "g1", "__pycache__", "run.cpython-313.pyc"), "w") as f:
            f.write("x")
        self.assertEqual(self.run_(self.base()), 0)                 # __pycache__ の下は通す
        with open(os.path.join(self.wt, "prototypes", "g1", "run.py"), "a") as f:
            f.write("print(2)\n")
        self.refused(self.base(), "(c) 台本が作業の場所で変わっている")
        g(self.wt, "checkout", "--", "prototypes/g1/run.py")
        with open(os.path.join(self.wt, "tools", "ops", "job_state.py"), "a") as f:
            f.write("# local change\n")
        self.refused(self.base(), "(d) 作業の場所の job_state.py がコミットと違う")
        g(self.wt, "checkout", "--", "tools/ops/job_state.py")
        os.makedirs(self.job)
        with open(os.path.join(self.job, "log"), "w") as f:
            f.write("old")
        self.refused(self.base(), "(g) 仕事の置き場が既に使われている")

    def test_commit_must_be_pushed_and_job_state_from_main(self):
        with open(os.path.join(self.wt, "prototypes", "g1", "run.py"), "a") as f:
            f.write("print(3)\n")
        g(self.wt, "commit", "-qam", "local")
        c2 = g(self.wt, "rev-parse", "HEAD")
        self.refused(self.base(commit=c2), "(b) --commit が遠隔の枝から辿れない")
        g(self.wt, "push", "-q", "origin", "HEAD:refs/heads/pr")
        g(self.wt, "fetch", "-q", "origin")
        self.assertEqual(self.run_(self.base(commit=c2)), 0)        # push 済みの PR の枝のコミットは通る
        with open(os.path.join(self.wt, "tools", "ops", "job_state.py"), "a") as f:
            f.write("# changed\n")
        g(self.wt, "commit", "-qam", "job_state changed")
        g(self.wt, "push", "-q", "origin", "HEAD:refs/heads/pr2")
        g(self.wt, "fetch", "-q", "origin")
        self.refused(self.base(commit=g(self.wt, "rev-parse", "HEAD")), "(d) コミットの job_state.py が origin/main と違う")

    def test_not_the_research_repository(self):
        g(self.wt, "remote", "set-url", "origin", "https://example.invalid/other/repo.git")
        self.refused(self.base(), "(a) 作業の場所が研究のリポジトリでない")


if __name__ == "__main__":
    unittest.main()
