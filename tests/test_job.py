"""arh/job.py の単体の試験（直接の起動と、systemd の起動の形の確認。systemd そのものは使わない）。"""

from __future__ import annotations

import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout

from arh import job as jb

PY = sys.executable


def wait_for(cond, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.st = jb.State(os.path.join(self.tmp.name, "state"))
        self.cwd = os.path.join(self.tmp.name, "work")
        os.makedirs(self.cwd)
        self.procs = []

    def tearDown(self):
        for p in self.procs:
            if p.poll() is None:
                os.killpg(p.pid, signal.SIGKILL)
                p.wait()

    def run_direct(self, cmd, **kw):
        res = jb.run_job(self.st, cmd, self.cwd, launcher="direct", **kw)
        self.procs.append(res["_proc"])
        return res

    def rec(self, jid):
        return jb.read_json(self.st.rec(jid))


class RunTests(Base):
    def test_threads_fixed_to_one_and_record(self):
        out = os.path.join(self.tmp.name, "env.json")
        cmd = [PY, "-c", f"import os,json;json.dump({{k:os.environ.get(k) for k in {list(jb.THREAD_VARS)!r}}},open({out!r},'w'))"]
        res = self.run_direct(cmd, label="envcheck")
        res["_proc"].wait(timeout=10)
        with open(out) as f:
            self.assertEqual(set(json.load(f).values()), {"1"})
        r = self.rec(res["id"])
        self.assertEqual((r["status"], r["end_reason"], r["exit_code"]), ("ended", "completed", 0))
        self.assertEqual(r["command"], os.path.basename(PY))
        self.assertNotIn(self.cwd, json.dumps(r))            # 記録に作業の場所のパスを入れない
        self.assertEqual(oct(os.stat(self.st.argv(res["id"])).st_mode & 0o777), "0o600")

    def test_duplicate_running_job_refused_and_rerun_after_failure_allowed(self):
        cmd = [PY, "-c", "import time;time.sleep(30)"]
        first = self.run_direct(cmd, label="dup")
        with self.assertRaises(jb.JobError) as cm:
            jb.run_job(self.st, cmd, self.cwd, label="dup", launcher="direct")
        self.assertEqual(cm.exception.code, 3)
        os.killpg(first["_proc"].pid, signal.SIGKILL)       # 異常終了
        first["_proc"].wait()
        self.assertEqual(jb.status(self.st)[0]["end_reason"], "interrupted")   # 包むプロセスごと止まった
        r = self.run_direct(cmd, label="dup")              # 異常終了の後の再投入は拒まない
        self.assertEqual(r["id"], first["id"])
        self.assertEqual(self.rec(r["id"])["previous_end"], "interrupted")

    def test_different_inputs_are_different_jobs(self):
        inp = os.path.join(self.tmp.name, "ref.dat")
        with open(inp, "w") as f:
            f.write("v1")
        cmd = [PY, "-c", "pass"]
        a = jb.job_key(cmd, self.cwd, [inp])[0]
        with open(inp, "w") as f:
            f.write("v2")
        b = jb.job_key(cmd, self.cwd, [inp])[0]
        self.assertNotEqual(a, b)

    def test_git_commit_and_dirty_recorded(self):
        subprocess.run(["git", "init", "-q", self.cwd], check=True)
        with open(os.path.join(self.cwd, "a"), "w") as f:
            f.write("x")
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@users.noreply.github.com",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@users.noreply.github.com",
                   GIT_CONFIG_GLOBAL="/dev/null")
        subprocess.run(["git", "-C", self.cwd, "add", "a"], check=True, env=env)
        subprocess.run(["git", "-C", self.cwd, "commit", "-qm", "c"], check=True, env=env)
        k1, m1 = jb.job_key([PY], self.cwd, [])
        self.assertTrue(m1["commit"])
        self.assertIs(m1["dirty"], False)
        with open(os.path.join(self.cwd, "a"), "w") as f:
            f.write("y")
        k2, m2 = jb.job_key([PY], self.cwd, [])
        self.assertIs(m2["dirty"], True)
        self.assertNotEqual(k1, k2)

    def test_bad_label_and_empty_command(self):
        with self.assertRaises(jb.JobError):
            jb.run_job(self.st, [PY], self.cwd, label="Bad Label", launcher="direct")
        with self.assertRaises(jb.JobError):
            jb.run_job(self.st, [], self.cwd, launcher="direct")


class GpuTests(Base):
    def test_gpu_exclusive_and_released_after_holder_dies(self):
        hold = [PY, "-c", "import time;time.sleep(30)"]
        a = self.run_direct(hold, label="gpu-a", gpu=True)
        self.assertTrue(wait_for(lambda: (self.rec(a["id"]) or {}).get("phase") == "running"))
        b = self.run_direct([PY, "-c", "pass"], label="gpu-b", gpu=True, gpu_wait=0)
        b["_proc"].wait(timeout=10)
        self.assertEqual(self.rec(b["id"])["end_reason"], "gpu-busy")     # 同時に 1 つ
        os.killpg(a["_proc"].pid, signal.SIGKILL)                          # 保持者の異常終了
        a["_proc"].wait()
        c = self.run_direct([PY, "-c", "pass"], label="gpu-c", gpu=True, gpu_wait=5)
        c["_proc"].wait(timeout=10)
        self.assertEqual(self.rec(c["id"])["end_reason"], "completed")     # OS が解放した

    def test_gpu_wait_until_free(self):
        a = self.run_direct([PY, "-c", "import time;time.sleep(1)"], label="gpu-a", gpu=True)
        self.assertTrue(wait_for(lambda: (self.rec(a["id"]) or {}).get("phase") == "running"))
        b = self.run_direct([PY, "-c", "pass"], label="gpu-b", gpu=True, gpu_wait=10)
        b["_proc"].wait(timeout=15)
        self.assertEqual(self.rec(b["id"])["end_reason"], "completed")

    def test_non_gpu_jobs_do_not_take_the_lock(self):
        a = self.run_direct([PY, "-c", "import time;time.sleep(30)"], label="gpu-a", gpu=True)
        self.assertTrue(wait_for(lambda: (self.rec(a["id"]) or {}).get("phase") == "running"))
        b = self.run_direct([PY, "-c", "pass"], label="cpu-b")
        b["_proc"].wait(timeout=10)
        self.assertEqual(self.rec(b["id"])["end_reason"], "completed")


class StopTests(Base):
    def test_stop_by_pid_only_for_jobs(self):
        a = self.run_direct([PY, "-c", "import time;time.sleep(30)"], label="stopme")
        self.assertTrue(wait_for(lambda: (self.rec(a["id"]) or {}).get("phase") == "running"))
        pid = self.rec(a["id"])["pid"]
        res = jb.stop(self.st, pid=pid)
        self.assertEqual(res["job"], a["id"])
        a["_proc"].wait(timeout=10)
        self.assertEqual(self.rec(a["id"])["end_reason"], "killed")
        with self.assertRaises(jb.JobError):                     # ジョブでない PID は止めない
            jb.stop(self.st, pid=os.getpid())

    def test_stop_by_unit_name_validated(self):
        seen = []

        def run(argv, **k):
            seen.append(argv)
            return subprocess.CompletedProcess(argv, 0, "", "")
        jb.stop(self.st, unit="arh-job-calc-0123456789ab", run=run)
        self.assertEqual(seen, [["systemctl", "--user", "stop", "arh-job-calc-0123456789ab"]])
        for bad in ("python", "arh-job-*", "arh-job-calc", "arh-job-calc-0123456789ab; rm -rf /"):
            with self.assertRaises(jb.JobError):
                jb.stop(self.st, unit=bad, run=run)
        with self.assertRaises(jb.JobError):
            jb.stop(self.st)


class SystemdLauncherTests(Base):
    def fake(self, active="inactive", rc=0):
        self.seen = []

        def run(argv, **k):
            self.seen.append(argv)
            if argv[:3] == ["systemctl", "--user", "is-active"]:
                return subprocess.CompletedProcess(argv, 0, active + "\n", "")
            return subprocess.CompletedProcess(argv, rc, "", "")
        return run

    def test_systemd_argv(self):
        res = jb.run_job(self.st, [PY, "-c", "pass"], self.cwd, label="calc", cpu_quota="200%", mem="4G",
                         timeout="6h", launcher="systemd", run=self.fake())
        sr = next(a for a in self.seen if a[0] == "systemd-run")
        self.assertIn("--user", sr)
        self.assertIn(f"--unit={res['id']}", sr)
        for prop in ("CPUQuota=200%", "MemoryMax=4G", "RuntimeMaxSec=6h", "KillMode=control-group"):
            self.assertIn(prop, sr)
        for v in jb.THREAD_VARS:
            self.assertIn(f"--setenv={v}=1", sr)
        self.assertTrue(jb.UNIT_RE.match(res["id"]))
        tail = sr[sr.index("--") + 1:]
        self.assertEqual(tail[:2], [PY, "-I"])                   # 中身は -I で起動する

    def test_systemd_duplicate_and_unknown(self):
        with self.assertRaises(jb.JobError) as cm:
            jb.run_job(self.st, [PY], self.cwd, launcher="systemd", run=self.fake(active="active"))
        self.assertEqual(cm.exception.code, 3)

        def broken(argv, **k):
            raise FileNotFoundError
        with self.assertRaises(jb.JobError) as cm:
            jb.run_job(self.st, [PY], self.cwd, launcher="systemd", run=broken)
        self.assertEqual(cm.exception.code, 2)                   # 確かめられない = 起動しない

    def test_launch_failure_recorded(self):
        with self.assertRaises(jb.JobError):
            res = jb.run_job(self.st, [PY], self.cwd, label="x", launcher="systemd", run=self.fake(rc=1))
        jid = jb.unit_name("x", jb.job_key([PY], self.cwd, [])[0])
        self.assertEqual(self.rec(jid)["end_reason"], "launch-failed")


class ResumeAndCliTests(Base):
    def test_resume_only_unfinished(self):
        ok = self.run_direct([PY, "-c", "pass"], label="done")
        ok["_proc"].wait(timeout=10)
        with self.assertRaises(jb.JobError):
            jb.resume(self.st, ok["id"], launcher="direct")
        bad = self.run_direct([PY, "-c", "import sys;sys.exit(4)"], label="bad")
        bad["_proc"].wait(timeout=10)
        self.assertEqual(self.rec(bad["id"])["end_reason"], "failed")
        r = jb.resume(self.st, bad["id"], launcher="direct")
        self.procs.append(r["_proc"])
        r["_proc"].wait(timeout=10)
        self.assertEqual(self.rec(bad["id"])["previous_end"], "failed")

    def test_cli_status_and_argument_errors(self):
        res = self.run_direct([PY, "-c", "pass"], label="cli")
        res["_proc"].wait(timeout=10)
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(jb.main(["--state", self.st.d, "status"]), 0)
        self.assertEqual(json.loads(out.getvalue())["jobs"][0]["end_reason"], "completed")
        secret = "value-" + "x" * 10
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as err:
            self.assertEqual(jb.main(["--state", self.st.d, "stop", "--pid", secret]), 2)
        self.assertNotIn(secret, err.getvalue())


if __name__ == "__main__":
    unittest.main()
