"""tools/ops/launch_approved.py（研究用の計算の起動だけを通す道具。ユーザーの判断その 61 の 3）の試験。
GitHub は偽の API（木と許可のコメント）で受け、作業の場所は普通のファイルで作る。git も実の gh も使わない。
起動は偽の run で受け、何も流さない。"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import old_team  # noqa: E402,F401  前の役の文字の試験
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import shutil
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("launch_approved", os.path.join(HERE, "..", "tools", "ops", "launch_approved.py"))
la = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(la)

C = "7f4b1227782df8a53acd5fdec8e72f3d23325431"
FILES = {"tools/ops/job_state.py": b"# job_state\n", "prototypes/g1/run.py": b"print(1)\n",
         "prototypes/__init__.py": b"", "prototypes/g1/__init__.py": b"", ".gitignore": b"*.pyc\n"}
OK_BODY = ("【F 研究執行】柱 1 の主の読み。CPU 4 コア。\n承認：流してよい commit=%s script=prototypes/g1/run.py\n" % C)


class LaunchApproved(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        self.roots = [os.path.join(self.root, "session-a")]
        self.wt = os.path.join(self.roots[0], "wt-x")
        for p, data in FILES.items():
            os.makedirs(os.path.dirname(os.path.join(self.wt, p)), exist_ok=True)
            with open(os.path.join(self.wt, p), "wb") as f:
                f.write(data)
        with open(os.path.join(self.wt, ".git"), "w") as f:                    # 作業の木の .git（ファイル）は見ない
            f.write("gitdir: elsewhere\n")
        self.job = os.path.join(self.roots[0], "jobs", "j1")
        os.makedirs(os.path.dirname(self.job))
        self.venv = os.path.join(self.root, "clone", ".venv", "bin", "python")
        self.pythons = (self.venv, "/usr/bin/python3")
        self.tree = {"sha": C, "truncated": False,
                     "tree": [{"path": p, "type": "blob", "sha": la.blob_sha(d)} for p, d in FILES.items()]
                     + [{"path": d, "type": "tree", "sha": "x"} for d in ("prototypes", "prototypes/g1", "tools", "tools/ops")]}
        self.comment = {"body": OK_BODY, "author_association": "MEMBER", "issue_url": "https://api.github.com/repos/t0m0h1r0/ccd-two-phase/issues/145"}
        self.calls = []
        self._sha = la.JOB_STATE_SHA256
        la.JOB_STATE_SHA256 = hashlib.sha256(FILES["tools/ops/job_state.py"]).hexdigest()
        self.addCleanup(setattr, la, "JOB_STATE_SHA256", self._sha)

    def api(self, path):
        if path == "repos/%s/issues/comments/123" % la.REPO:
            return self.comment
        if path == "repos/%s/git/trees/%s?recursive=1" % (la.REPO, C):
            return self.tree
        return None

    def run_(self, argv):
        def fake(cmd, cwd=None, env=None):
            self.calls.append((cmd, cwd, env))
            jd = cmd[cmd.index("launch") + 1]
            os.makedirs(jd, exist_ok=True)
            with open(os.path.join(jd, "job.json"), "w") as f:          # job_state が書く記録（形だけ）
                json.dump({"cmd": cmd[cmd.index("--") + 1:], "pid": 1}, f)
            return la.subprocess.CompletedProcess(cmd, 0)
        return la.main(argv, api=self.api, roots=self.roots, pythons=self.pythons, run=fake)

    def base(self, cmd=None, scripts=("prototypes/g1/run.py",), env=(), commit=C, job=None, cwd=None, approval="123"):
        a = ["--approval", approval, "--cwd", cwd or self.wt, "--job", job or self.job, "--commit", commit]
        for s in scripts:
            a += ["--script", s]
        for e in env:
            a += ["--env", e]
        return a + ["--"] + (cmd or [self.venv, "-m", "prototypes.g1.run", "out.json"])

    def refused(self, argv, why):
        n = len(self.calls)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = self.run_(argv)
        self.assertEqual(code, 2, why)
        self.assertEqual(len(self.calls), n, why)                # 何も流さない
        self.assertIn(why, err.getvalue())

    def test_positive(self):
        os.environ["PYTHONPATH"] = "/evil"
        self.addCleanup(os.environ.pop, "PYTHONPATH", None)
        self.assertEqual(self.run_(self.base(env=("OMP_NUM_THREADS=1", "WORKERS=4"))), 0)
        cmd, cwd, env = self.calls[-1]
        self.assertEqual(cmd[:5], ["/usr/bin/python3", "-I", "-B", "tools/ops/job_state.py", "launch"])
        self.assertNotIn("--commit", cmd)                         # job_state に git を走らせない
        self.assertEqual(cmd[cmd.index("--") + 1:], [self.venv, "-B", "-E", "-s", "-m", "prototypes.g1.run", "out.json"])
        self.assertEqual(cwd, self.wt)
        self.assertEqual((env["OMP_NUM_THREADS"], env["WORKERS"], env["PYTHONDONTWRITEBYTECODE"]), ("1", "4", "1"))
        self.assertNotIn("PYTHONPATH", env)                       # 呼び手の PYTHON* は外す
        with open(os.path.join(self.job, "job.json")) as f:
            rec = json.load(f)
        self.assertEqual((rec["launch_approved"]["approval_comment"], rec["launch_approved"]["commit"], rec["pid"]),
                         (123, C, 1))                                  # job_state の記録を保ち、許可の番号を足す
        self.assertEqual(self.run_(self.base(cmd=["/usr/bin/python3", "prototypes/g1/run.py"],
                                             job=os.path.join(self.roots[0], "jobs", "j2"))), 0)

    def test_negative_arguments(self):
        cases = [
            (self.base(cmd=["sh", "-c", "touch x"]), "(e) 許した python でない：sh"),
            (self.base(cmd=[os.path.join(self.root, "evil", ".venv", "bin", "python"), "-m", "prototypes.g1.run"]),
             "(e) 許した python でない"),                                         # C・E 重要 1：別の .venv
            (self.base(cmd=["python3", "-m", "prototypes.g1.run"]), "(e) 許した python でない：python3"),
            (self.base(cmd=[self.venv, "-c", "import os"]), "(e) 命令は"),
            (self.base(cmd=[self.venv, "-m", "http.server"]), "(e) -m のモジュールが --script に無い"),
            (self.base(cmd=[self.venv, "other.py"]), "(e) 命令は"),
            (self.base(env=("LD_PRELOAD=1",)), "(f) 許していない環境の変数：LD_PRELOAD"),
            (self.base(env=("WORKERS=4;rm",)), "(f) 許していない環境の変数：WORKERS=4;rm"),
            (self.base(env=("PYTHONPATH=1",)), "(f) 許していない環境の変数：PYTHONPATH"),
            (self.base(env=("PATH=1",)), "(f) 許していない環境の変数：PATH"),                       # E 軽微 3
            (self.base(env=("WORKERS=1000",)), "(f) 許していない環境の変数：WORKERS=1000"),          # 4 桁
            (self.base(env=("WORKERS=",)), "(f) 許していない環境の変数：WORKERS="),
            (self.base(job="/etc/arh-job"), "(g) 仕事の置き場が許した場所の下でない"),
            (self.base(job=os.path.join(self.wt, "job")), "(g) 仕事の置き場が作業の場所の中にある"),
            (self.base(cwd=self.root), "(g) 作業の場所が無いか、許した場所の下でない"),
            (self.base(commit="abc"), "(p) --commit は 40 桁"),
            (self.base(approval="12a"), "(p) --approval はコメントの番号"),
            (self.base(approval="999"), "(p) 許可のコメントが読めない"),
            (self.base(scripts=()), "--script が無い"),
            (self.base()[:-4], "-- の後ろに命令が無い"),
            ([x for x in self.base() if x != "--"], "命令は -- の後ろに置く"),
            (["--cwd", self.wt] + self.base(), "--cwd が 2 回"),
            ([x for x in self.base() if x not in ("--approval", "123")], "--approval が無い"),
        ]
        for argv, why in cases:
            self.refused(argv, why)

    def test_negative_approval(self):
        for body, assoc, why in (
                (OK_BODY, "NONE", "(p) 許可のコメントの書き手"),
                (OK_BODY.replace("【F 研究執行】", "【A 実装】"), "MEMBER", "(p) 許可のコメントの 1 行目"),
                (OK_BODY.replace("流してよい", "流すか"), "MEMBER", "(p) 許可のコメントに「承認：流してよい"),
                ("【F 研究執行】流してよいか確認中（まだ流さない）。commit %s 台本 prototypes/g1/run.py" % C, "MEMBER",
                 "(p) 許可のコメントに「承認：流してよい"),                                  # E 軽微 1 の実演
                (OK_BODY.replace("\n承認：", "\n> 承認："), "MEMBER", "(p) 許可のコメントに「承認：流してよい"),  # 引用は数えない
                (OK_BODY.replace(C, "1" * 40), "MEMBER", "(p) 許可の行の commit・台本が"),
                (OK_BODY.replace("prototypes/g1/run.py", "prototypes/g1/other.py"), "MEMBER", "(p) 許可の行の commit・台本が"),
                (OK_BODY.replace("run.py\n", "run.py script=prototypes/g1/x.py\n"), "MEMBER", "(p) 許可の行の commit・台本が")):
            self.comment = {"body": body, "author_association": assoc, "issue_url": "https://api.github.com/repos/t0m0h1r0/ccd-two-phase/issues/145"}
            self.refused(self.base(), why)

    def test_approval_place(self):                                   # F の決定：置き場は #145・#180 だけ
        for n, ok in ((145, True), (180, True), (422, False), (1450, False)):
            self.comment = {"body": OK_BODY, "author_association": "MEMBER",
                            "issue_url": "https://api.github.com/repos/t0m0h1r0/ccd-two-phase/issues/%d" % n}
            job = os.path.join(self.roots[0], "jobs", "p%d" % n)
            if ok:
                self.assertEqual(self.run_(self.base(job=job)), 0, n)
            else:
                self.refused(self.base(job=job), "(p) 許可のコメントが、許可の置き場の Issue")
        self.comment = {"body": OK_BODY, "author_association": "MEMBER",
                        "issue_url": "https://api.github.com/repos/t0m0h1r0/other/issues/145"}
        self.refused(self.base(job=os.path.join(self.roots[0], "jobs", "px")), "(p) 許可のコメントが、許可の置き場の Issue")

    def test_working_place_must_equal_the_commit_tree(self):
        def put(rel, data=b"x"):
            p = os.path.join(self.wt, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.write(data)
            return p
        for rel, why in (("json.py", "(t) コミットに無いファイルがある：json.py"),              # 追跡していない差し替え
                         ("json.pyc", "(t) コミットに無いファイルがある：json.pyc"),            # 無視された差し替え
                         ("prototypes/g1/__pycache__/run.cpython-313.pyc", "(t) コミットに無いファイルがある"),  # C 重要 2
                         ("sitecustomize.py", "(t) コミットに無いファイルがある")):
            p = put(rel)
            self.refused(self.base(), why)
            os.remove(p)
            if "__pycache__" in rel:                                       # 空のディレクトリも残さない
                os.rmdir(os.path.dirname(p))
        os.makedirs(os.path.join(self.wt, "empty_dir"))                    # E 7451543130：木に無い空のディレクトリ
        self.refused(self.base(), "(t) コミットに無いディレクトリがある：empty_dir")
        os.rmdir(os.path.join(self.wt, "empty_dir"))
        put("prototypes/g1/run.py", b"print(2)\n")
        self.refused(self.base(), "(t) コミットと中身が違う：prototypes/g1/run.py")
        put("prototypes/g1/run.py", FILES["prototypes/g1/run.py"])
        os.remove(os.path.join(self.wt, "prototypes", "__init__.py"))
        self.refused(self.base(), "(t) コミットのファイルが無い")
        put("prototypes/__init__.py", b"")
        self.assertEqual(self.run_(self.base()), 0)

    def test_tree_and_job_state(self):
        self.comment = {"body": OK_BODY.replace("run.py\n", "run.py script=prototypes/g1/nope.py\n"), "author_association": "MEMBER", "issue_url": "https://api.github.com/repos/t0m0h1r0/ccd-two-phase/issues/145"}
        self.refused(self.base(scripts=("prototypes/g1/run.py", "prototypes/g1/nope.py"), cmd=[self.venv, "-m", "prototypes.g1.nope"]),
                     "(c) 台本がコミットに無い")
        self.comment = {"body": OK_BODY.replace("prototypes/g1/run.py", "../x.py"), "author_association": "MEMBER", "issue_url": "https://api.github.com/repos/t0m0h1r0/ccd-two-phase/issues/145"}
        self.refused(self.base(scripts=("../x.py",), cmd=[self.venv, "../x.py"]), "(c) 台本の形が違う")
        self.comment = {"body": OK_BODY, "author_association": "MEMBER", "issue_url": "https://api.github.com/repos/t0m0h1r0/ccd-two-phase/issues/145"}
        la.JOB_STATE_SHA256 = "0" * 64
        self.refused(self.base(), "(d) job_state.py が道具の定めた版と違う")
        la.JOB_STATE_SHA256 = hashlib.sha256(FILES["tools/ops/job_state.py"]).hexdigest()
        self.tree["truncated"] = True
        self.refused(self.base(), "(t) コミットの木が GitHub から読めない")
        self.tree["truncated"] = False
        self.tree["tree"] = [e for e in self.tree["tree"] if e["path"] != "tools/ops/job_state.py"]
        self.refused(self.base(), "(d) コミットに job_state.py が無い")

    def test_used_job_place(self):
        os.makedirs(self.job)
        with open(os.path.join(self.job, "log"), "w") as f:
            f.write("old")
        self.refused(self.base(), "(g) 仕事の置き場が既に使われている")

    def test_symlink_is_compared_by_target(self):
        os.remove(os.path.join(self.wt, "prototypes", "g1", "__init__.py"))
        os.symlink("../__init__.py", os.path.join(self.wt, "prototypes", "g1", "__init__.py"))
        self.refused(self.base(), "(t) コミットと中身が違う：prototypes/g1/__init__.py")


if __name__ == "__main__":
    unittest.main()


class DirectorySymlinks(LaunchApproved):
    """C 7451466903：作業の場所に json -> 偽の json パッケージ を置くと、os.walk が降りずに照合をすり抜けた。"""

    def test_directory_symlink_not_in_tree_is_refused(self):
        evil = os.path.join(self.root, "evil_json")
        os.makedirs(evil)
        with open(os.path.join(evil, "__init__.py"), "w") as f:
            f.write("x = 1\n")
        os.symlink(evil, os.path.join(self.wt, "json"))
        self.refused(self.base(), "(t) コミットに無いファイルがある：json")

    def test_directory_symlink_in_tree_is_compared_by_target(self):
        os.symlink("g1", os.path.join(self.wt, "prototypes", "g1link"))
        self.tree["tree"].append({"path": "prototypes/g1link", "type": "blob", "sha": la.blob_sha(b"g1")})
        self.assertEqual(self.run_(self.base()), 0)
        os.remove(os.path.join(self.wt, "prototypes", "g1link"))
        os.symlink("..", os.path.join(self.wt, "prototypes", "g1link"))
        self.refused(self.base(job=os.path.join(self.roots[0], "jobs", "j3")), "(t) コミットと中身が違う：prototypes/g1link")
