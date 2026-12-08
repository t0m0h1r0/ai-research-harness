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
from unittest import mock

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
        self.state = os.path.join(self.tmp.name, "state")
        self.st = jb.State(self.state, "a")
        os.makedirs(os.path.join(self.state, "locks"))
        with open(os.path.join(self.state, "locks", "gpu"), "w"):     # GPU の鍵のファイルはデプロイが作る
            pass
        self.cwd = os.path.join(self.tmp.name, "work")
        os.makedirs(self.cwd)
        self.procs = []
        # 偽の systemctl（終わり方を決める時の is-system-running の問い合わせ）。本物の systemctl に届かない
        self.fakesys = os.path.join(self.tmp.name, "fake")
        os.makedirs(os.path.join(self.fakesys, "bin"))
        with open(os.path.join(self.fakesys, "bin", "systemctl"), "w") as f:
            f.write('#!/bin/sh\necho "$*" >> "$ARH_FAKE/calls"\n'
                    '[ -f "$ARH_FAKE/delay" ] && sleep "$(cat "$ARH_FAKE/delay")"\n'
                    'if [ "$1" = "--user" ]; then cat "$ARH_FAKE/user"; else cat "$ARH_FAKE/system"; fi\nexit 1\n')
        os.chmod(os.path.join(self.fakesys, "bin", "systemctl"), 0o755)
        self.manager("running", "running")
        env = mock.patch.dict(os.environ, {jb.DIRECT_ENV: "1", "ARH_FAKE": self.fakesys,
                                           "PATH": os.path.join(self.fakesys, "bin") + os.pathsep + os.environ["PATH"]})
        env.start()
        self.addCleanup(env.stop)

    def manager(self, system: str, user: str) -> None:
        for name, v in (("system", system), ("user", user)):
            with open(os.path.join(self.fakesys, name), "w") as f:
                f.write(v + "\n")

    def tearDown(self):
        for p in self.procs:
            if p.poll() is None:
                os.killpg(p.pid, signal.SIGKILL)
                p.wait()

    def run_direct(self, cmd, st=None, **kw):
        kw.setdefault("snapshot", False)
        res = jb.run_job(st or self.st, cmd, self.cwd, launcher="direct", **kw)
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
            jb.run_job(self.st, cmd, self.cwd, label="dup", launcher="direct", snapshot=False)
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
        k1, m1 = jb.job_key([PY], self.cwd, [], jb.Source(self.cwd))
        self.assertTrue(m1["commit"])
        self.assertIs(m1["dirty"], False)
        with open(os.path.join(self.cwd, "a"), "w") as f:
            f.write("y")
        k2, m2 = jb.job_key([PY], self.cwd, [], jb.Source(self.cwd))
        self.assertIs(m2["dirty"], True)
        self.assertNotEqual(k1, k2)

    def test_bad_label_and_empty_command(self):
        with self.assertRaises(jb.JobError):
            jb.run_job(self.st, [PY], self.cwd, label="Bad Label", launcher="direct", snapshot=False)
        with self.assertRaises(jb.JobError):
            jb.run_job(self.st, [], self.cwd, launcher="direct", snapshot=False)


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
        r = self.rec(a["id"])
        self.assertEqual((r["end_reason"], r["term_signal"], r["stop_requested"]), ("stopped", "SIGTERM", True))  # #27
        with self.assertRaises(jb.JobError):                     # ジョブでない PID は止めない
            jb.stop(self.st, pid=os.getpid())

    def test_systemctl_timeouts_are_failures(self):
        # 戻らない systemctl・systemd-run で投入・停止が止まらない（#70 の 3）
        seen = []

        def slow(argv, **k):
            seen.append(k.get("timeout"))
            raise subprocess.TimeoutExpired(argv, k.get("timeout") or 0)
        with self.assertRaises(jb.JobError):
            jb.stop(self.st, unit="arh-job-calc-0123456789ab", run=slow)
        self.assertTrue(seen and all(t is not None for t in seen))
        seen.clear()
        with self.assertRaises(jb.JobError):
            jb.run_job(self.st, [PY, "-c", "pass"], self.cwd, label="slow", launcher="systemd", run=slow, snapshot=False)
        self.assertTrue(seen and all(t is not None for t in seen))

    def test_timeouts_check_the_unit_before_deciding(self):
        # 時間切れのときは印を残し、unit の状態を確かめてから終わり方を決める（C の判定 PR #74 の軽微 3）
        jid = "arh-job-calc-0123456789ab"
        jb.write_json(self.st.rec(jid), {"id": jid, "status": "running"})

        def run_for(state):
            def run(argv, **k):
                if argv[2] == "stop":
                    raise subprocess.TimeoutExpired(argv, k.get("timeout") or 0)
                if argv[2] == "is-active":
                    return subprocess.CompletedProcess(argv, 0 if state == "active" else 3, state + "\n", "")
                return subprocess.CompletedProcess(argv, 0, "", "")
            return run
        r = jb.stop(self.st, unit=jid, run=run_for("inactive"))
        self.assertIn("時間切れ", r["note"])
        self.assertTrue(os.path.exists(self.st.stop_mark(jid)))        # 印は残す（後で stopped と読める）
        for state, word in (("active", "動作中"), ("deactivating", "動作中"), ("", "不明")):   # 止まる途中は止まっていない
            with self.subTest(state=state), self.assertRaises(jb.JobError) as cm:
                jb.stop(self.st, unit=jid, run=run_for(state))
            self.assertIn(word, str(cm.exception))
            self.assertTrue(os.path.exists(self.st.stop_mark(jid)))

    def test_systemd_run_timeout_with_active_unit_is_launched(self):
        def run_for(state):
            def run(argv, **k):
                if argv[0] == "systemd-run":
                    raise subprocess.TimeoutExpired(argv, k.get("timeout") or 0)
                if argv[:3] == ["systemctl", "--user", "is-active"]:
                    if run.first:                                      # 投入の前の重複の確かめ：動いていない
                        run.first = False
                        return subprocess.CompletedProcess(argv, 3, "inactive\n", "")
                    return subprocess.CompletedProcess(argv, 0 if state == "active" else 3, state + "\n", "")
                return subprocess.CompletedProcess(argv, 0, "", "")
            run.first = True
            return run
        r = jb.run_job(self.st, [PY, "-c", "pass"], self.cwd, label="slowrun", launcher="systemd", run=run_for("active"),
                       snapshot=False)
        self.assertEqual(r["launched"], "systemd")                     # launch-failed と書かない
        self.assertNotEqual(self.rec(r["id"]).get("end_reason"), "launch-failed")
        with self.assertRaises(jb.JobError):
            jb.run_job(self.st, [PY, "-c", "pass"], self.cwd, label="slowrun2", launcher="systemd",
                       run=run_for("inactive"), snapshot=False)
        jid = jb.unit_name("slowrun2", jb.job_key([PY, "-c", "pass"], self.cwd, [])[0])
        self.assertEqual(self.rec(jid)["end_reason"], "launch-failed")
        # 状態が分からない：起動したかもしれないので「不明」と記録し、終わりにしない（C の軽微 2、PR #78）
        with self.assertRaises(jb.JobError) as cm:
            jb.run_job(self.st, [PY, "-c", "pass"], self.cwd, label="slowrun3", launcher="systemd", run=run_for(""),
                       snapshot=False)
        self.assertIn("分からない", str(cm.exception))
        jid = jb.unit_name("slowrun3", jb.job_key([PY, "-c", "pass"], self.cwd, [])[0])
        rec = self.rec(jid)
        self.assertEqual((rec["launch"], rec["status"], rec.get("end_reason")), ("unknown", "submitted", None))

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
        with mock.patch.dict(os.environ, {"PATH": "/usr/bin:/bin", "CUDA_VISIBLE_DEVICES": "0"}):
            res = jb.run_job(self.st, [PY, "-c", "pass"], self.cwd, label="calc", cpu_quota="200%", mem="4G",
                             timeout="6h", launcher="systemd", run=self.fake(), snapshot=False)
        sr = next(a for a in self.seen if a[0] == "systemd-run")
        self.assertIn("--user", sr)
        self.assertIn(f"--unit={res['id']}", sr)
        for prop in ("CPUQuota=200%", "MemoryMax=4G", "RuntimeMaxSec=6h", "KillMode=control-group"):
            self.assertIn(prop, sr)
        for v in jb.THREAD_VARS:
            self.assertIn(f"--setenv={v}=1", sr)
        self.assertIn("--setenv=PATH=/usr/bin:/bin", sr)           # 呼び出し側の環境を明示で渡す（E の Minor 3）
        self.assertIn("--setenv=CUDA_VISIBLE_DEVICES=0", sr)
        self.assertTrue(jb.UNIT_RE.match(res["id"]))
        tail = sr[sr.index("--") + 1:]
        self.assertEqual(tail[:2], [PY, "-I"])                   # 中身は -I で起動する

    def test_systemd_duplicate_and_unknown(self):
        with self.assertRaises(jb.JobError) as cm:
            jb.run_job(self.st, [PY], self.cwd, launcher="systemd", run=self.fake(active="active"), snapshot=False)
        self.assertEqual(cm.exception.code, 3)

        def broken(argv, **k):
            raise FileNotFoundError
        with self.assertRaises(jb.JobError) as cm:
            jb.run_job(self.st, [PY], self.cwd, launcher="systemd", run=broken, snapshot=False)
        self.assertEqual(cm.exception.code, 2)                   # 確かめられない = 起動しない

    def test_launch_failure_recorded(self):
        with self.assertRaises(jb.JobError):
            res = jb.run_job(self.st, [PY], self.cwd, label="x", launcher="systemd", run=self.fake(rc=1), snapshot=False)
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
            self.assertEqual(jb.main(["--state", self.st.d, "--role", "a", "status"]), 0)
        self.assertEqual(json.loads(out.getvalue())["jobs"][0]["end_reason"], "completed")
        secret = "value-" + "x" * 10
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as err:
            self.assertEqual(jb.main(["--state", self.st.d, "--role", "a", "stop", "--pid", secret]), 2)
        self.assertNotIn(secret, err.getvalue())


def git_repo(d):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@users.noreply.github.com",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@users.noreply.github.com", GIT_CONFIG_GLOBAL="/dev/null")
    subprocess.run(["git", "init", "-q", d], check=True, env=env)
    return env


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


class CReviewTests(Base):
    """C の判定（PR #32、16:58）。"""

    def test_gpu_lock_is_shared_across_roles(self):
        b = jb.State(self.state, "b")                    # 役割ごとに記録の場所は違うが、GPU の鍵は 1 つ
        self.assertNotEqual(b.jobs, self.st.jobs)
        self.assertEqual(b.gpu_lock(), self.st.gpu_lock())
        a = self.run_direct([PY, "-c", "import time;time.sleep(30)"], label="gpu-a", gpu=True)
        self.assertTrue(wait_for(lambda: (self.rec(a["id"]) or {}).get("phase") == "running"))
        x = self.run_direct([PY, "-c", "pass"], st=b, label="gpu-b", gpu=True, gpu_wait=0)
        x["_proc"].wait(timeout=10)
        self.assertEqual(jb.read_json(b.rec(x["id"]))["end_reason"], "gpu-busy")

    def test_gpu_lock_read_only_and_missing(self):
        flags = []                                       # 役割は書けない鍵のファイル：読み取りの開き方で取る
        real_open = os.open

        def spy(path, fl, *a):
            if path == self.st.gpu_lock():
                flags.append(fl)
            return real_open(path, fl, *a)
        with mock.patch.object(jb.os, "open", spy):
            with jb._flock(self.st.gpu_lock(), wait=0):
                pass
        self.assertEqual([f & os.O_ACCMODE for f in flags], [os.O_RDONLY])
        os.unlink(self.st.gpu_lock())
        with self.assertRaises(jb.JobError):             # 鍵のファイルが無ければ起動しない（作らない）
            self.run_direct([PY, "-c", "pass"], label="gpu-none", gpu=True)

    def test_systemd_unreachable_is_unknown(self):
        def run(argv, **k):                              # バスに接続できない：出力が空・終了 1
            return subprocess.CompletedProcess(argv, 1, "", "Failed to connect to bus")
        with self.assertRaises(jb.JobError) as cm:
            jb.run_job(self.st, [PY], self.cwd, launcher="systemd", run=run, snapshot=False)
        self.assertEqual(cm.exception.code, 2)

    def test_direct_refuses_limits(self):
        for kw in ({"timeout": "1s"}, {"mem": "1G"}, {"cpu_quota": "50%"}):
            with self.assertRaises(jb.JobError):
                jb.run_job(self.st, [PY], self.cwd, launcher="direct", snapshot=False, **kw)

    def test_submitted_record_counts_as_running(self):
        def run(argv, **k):
            if argv[:3] == ["systemctl", "--user", "is-active"]:
                return subprocess.CompletedProcess(argv, 3, "inactive\n", "")
            return subprocess.CompletedProcess(argv, 0, "", "")
        jb.run_job(self.st, [PY], self.cwd, label="x", launcher="systemd", run=run, snapshot=False)
        with self.assertRaises(jb.JobError) as cm:       # 本体が記録を書く前の 2 回目
            jb.run_job(self.st, [PY], self.cwd, label="x", launcher="systemd", run=run, snapshot=False)
        self.assertEqual(cm.exception.code, 3)
        jid = jb.unit_name("x", jb.job_key([PY], self.cwd, [])[0])
        rec = self.rec(jid)
        rec["submitted_at"] = jb.iso(time.time() - jb.SUBMIT_GRACE - 10)   # 起動が失われた古い投入は拒まない
        jb.write_json(self.st.rec(jid), rec)
        jb.run_job(self.st, [PY], self.cwd, label="x", launcher="systemd", run=run, snapshot=False)


class EReviewTests(Base):
    """E の判定（PR #32、18:44）。"""

    def test_snapshot_runs_submitted_content(self):
        env = git_repo(self.cwd)
        write(os.path.join(self.cwd, "s.txt"), "v1\n")
        subprocess.run(["git", "-C", self.cwd, "add", "s.txt"], check=True, env=env)
        subprocess.run(["git", "-C", self.cwd, "commit", "-qm", "c"], check=True, env=env)
        write(os.path.join(self.cwd, "s.txt"), "v2\n")           # 未コミットの変更
        write(os.path.join(self.cwd, "sub", "u.txt"), "u1\n")    # 未追跡のファイル
        out = os.path.join(self.tmp.name, "out.txt")
        cmd = ["sh", "-c", f"sleep 1; cat s.txt sub/u.txt > {out}; echo \"$ARH_JOB_ORIGIN\" >> {out}"]
        res = jb.run_job(self.st, cmd, self.cwd, label="snap", launcher="direct")
        self.procs.append(res["_proc"])
        write(os.path.join(self.cwd, "s.txt"), "v3\n")           # 投入の後に作業の場所を書き換える
        write(os.path.join(self.cwd, "sub", "u.txt"), "u2\n")
        res["_proc"].wait(timeout=15)
        with open(out) as f:
            lines = f.read().splitlines()
        self.assertEqual(lines[:2], ["v2", "u1"])                 # 投入の時点の内容が動く
        self.assertEqual(lines[2], os.path.realpath(self.cwd))    # 元の場所は ARH_JOB_ORIGIN で分かる
        r = self.rec(res["id"])
        self.assertEqual((r["end_reason"], r["dirty"], r["snapshot"]["untracked"]), ("completed", True, 1))
        self.assertNotIn(self.cwd, json.dumps(r))                 # 記録にパスを入れない
        self.assertIn("exe_sha256", r)
        self.assertIn("env_sha256", r)

    def test_snapshot_required_and_limited(self):
        with self.assertRaises(jb.JobError):                     # git でない場所は明示が無ければ拒む
            jb.run_job(self.st, [PY], self.cwd, launcher="direct")
        env = git_repo(self.cwd)
        write(os.path.join(self.cwd, "a"), "x")
        subprocess.run(["git", "-C", self.cwd, "add", "a"], check=True, env=env)
        subprocess.run(["git", "-C", self.cwd, "commit", "-qm", "c"], check=True, env=env)
        write(os.path.join(self.cwd, "big.dat"), "y" * 5000)
        with self.assertRaises(jb.JobError):                     # 写しの大きさの上限（大きいファイルを読む前に止める）
            jb.Source(self.cwd, max_bytes=1000)
        with self.assertRaises(jb.JobError):
            jb.run_job(self.st, [PY], self.cwd, launcher="direct", snapshot_max=1000)

    def test_direct_only_for_tests(self):
        with mock.patch.dict(os.environ, {jb.DIRECT_ENV: ""}):
            with self.assertRaises(jb.JobError):
                jb.run_job(self.st, [PY], self.cwd, launcher="direct", snapshot=False)

    def test_unreadable_record_refuses(self):
        cmd = [PY, "-c", "pass"]
        jid = jb.unit_name("bad", jb.job_key(cmd, self.cwd, [])[0])
        os.makedirs(self.st.jobs, exist_ok=True)
        with open(self.st.rec(jid), "w") as f:
            f.write("{")
        with self.assertRaises(jb.JobError) as cm:
            jb.run_job(self.st, cmd, self.cwd, label="bad", launcher="direct", snapshot=False)
        self.assertEqual(cm.exception.code, 2)

    def test_resume_uses_same_snapshot_and_refuses_changed_inputs(self):
        env = git_repo(self.cwd)
        write(os.path.join(self.cwd, "s.txt"), "v1\n")
        subprocess.run(["git", "-C", self.cwd, "add", "s.txt"], check=True, env=env)
        subprocess.run(["git", "-C", self.cwd, "commit", "-qm", "c"], check=True, env=env)
        inp = os.path.join(self.tmp.name, "in.dat")
        write(inp, "i1")
        out = os.path.join(self.tmp.name, "out.txt")
        cmd = ["sh", "-c", f"cat s.txt >> {out}; exit 4"]
        res = jb.run_job(self.st, cmd, self.cwd, label="re", launcher="direct", inputs=[inp])
        self.procs.append(res["_proc"])
        res["_proc"].wait(timeout=10)
        write(os.path.join(self.cwd, "s.txt"), "v9\n")           # 作業の場所が変わっても
        r = jb.resume(self.st, res["id"], launcher="direct")
        self.procs.append(r["_proc"])
        r["_proc"].wait(timeout=10)
        with open(out) as f:
            self.assertEqual(f.read().splitlines(), ["v1", "v1"])  # 同じ写しで動く
        self.assertEqual(self.rec(res["id"])["resume_count"], 1)
        write(inp, "i2")
        with self.assertRaises(jb.JobError) as cm:               # 入力が変われば再開しない
            jb.resume(self.st, res["id"], launcher="direct")
        self.assertEqual(cm.exception.code, 3)


def commit_all(d, env, msg="c"):
    subprocess.run(["git", "-C", d, "add", "-A"], check=True, env=env)
    subprocess.run(["git", "-C", d, "commit", "-qm", msg], check=True, env=env)


class Review2Tests(Base):
    """C（19:33）・E（19:34）の判定（PR #32、f5a091c）の再現。"""

    def repo(self):
        env = git_repo(self.cwd)
        write(os.path.join(self.cwd, "s.txt"), "v1\n")
        commit_all(self.cwd, env)
        return env

    def test_rerun_keeps_previous_results_and_fresh_keeps_old_snapshot(self):
        self.repo()
        cmd = ["sh", "-c", 'echo r >> result.txt; echo o >> "$ARH_JOB_OUTPUT/out.txt"; exit 4']
        a = jb.run_job(self.st, cmd, self.cwd, label="re", launcher="direct")
        self.procs.append(a["_proc"])
        a["_proc"].wait(timeout=10)
        with self.assertRaises(jb.JobError) as cm:                # 前の写し（結果）があれば黙って作り直さない
            jb.run_job(self.st, cmd, self.cwd, label="re", launcher="direct")
        self.assertEqual(cm.exception.code, 3)
        self.assertTrue(os.path.exists(os.path.join(self.st.src(a["id"]), "result.txt")))
        b = jb.run_job(self.st, cmd, self.cwd, label="re", launcher="direct", fresh=True)
        self.procs.append(b["_proc"])
        b["_proc"].wait(timeout=10)
        prev = [n for n in os.listdir(self.st.jobs) if n.startswith(os.path.basename(self.st.src(a["id"])) + ".prev-")]
        self.assertEqual(len(prev), 1)                            # 前の写しは名前を変えて残す
        self.assertTrue(os.path.exists(os.path.join(self.st.jobs, prev[0], "result.txt")))
        with open(os.path.join(self.st.out(a["id"]), "out.txt")) as f:
            self.assertEqual(f.read().splitlines(), ["o"])         # --fresh の後の出力の場所は新しい
        prev_out = [n for n in os.listdir(self.st.jobs) if n.startswith(os.path.basename(self.st.out(a["id"])) + ".prev-")]
        self.assertEqual(len(prev_out), 1)                        # 前の出力も名前を変えて残す（E の Minor）
        with open(os.path.join(self.st.jobs, prev_out[0], "out.txt")) as f:
            self.assertEqual(f.read().splitlines(), ["o"])

    def test_pythonpath_and_absolute_argv_use_the_snapshot(self):
        env = git_repo(self.cwd)
        write(os.path.join(self.cwd, "lib", "m.py"), "V = 1\n")
        write(os.path.join(self.cwd, "s.py"), "import m, os\nopen(os.environ['OUT'], 'w').write(f'{m.V}\\n')\n")
        commit_all(self.cwd, env)
        out = os.path.join(self.tmp.name, "o.txt")
        with mock.patch.dict(os.environ, {"PYTHONPATH": os.path.join(self.cwd, "lib"), "OUT": out}):
            res = jb.run_job(self.st, ["sh", "-c", f"sleep 1; {PY} {os.path.join(self.cwd, 's.py')}"], self.cwd,
                             label="pp", launcher="direct")
        self.procs.append(res["_proc"])
        write(os.path.join(self.cwd, "lib", "m.py"), "V = 2\n")             # 投入の後にライブラリを書き換える
        self.procs[-1].wait(timeout=15)
        with open(out) as f:
            self.assertEqual(f.read().strip(), "1")                         # 写しのライブラリが動く
        cmd = [PY, os.path.join(self.cwd, "s.py")]                          # コマンドの絶対のパスも写しに
        with mock.patch.dict(os.environ, {"PYTHONPATH": os.path.join(self.cwd, "lib"), "OUT": out}):
            jb.run_job(self.st, cmd, self.cwd, label="abs", launcher="direct")
        spec = jb.read_json(self.st.argv(jb.unit_name("abs", jb.job_key(cmd, self.cwd, [], jb.Source(self.cwd))[0])))
        self.assertTrue(spec["run_argv"][1].startswith(self.st.jobs))
        self.assertTrue(spec["run_env"]["PYTHONPATH"].startswith(self.st.jobs))

    def test_many_files_do_not_deadlock(self):
        import threading
        env = git_repo(self.cwd)
        for i in range(3000):                                      # C・E の再現：3000 ファイルで戻らなかった
            write(os.path.join(self.cwd, "d", f"f{i:04d}.txt"), "x" * 1024)
        commit_all(self.cwd, env)
        out = {}
        t = threading.Thread(target=lambda: out.setdefault("cwd", jb.Source(self.cwd).make(os.path.join(self.tmp.name, "snap"))), daemon=True)
        t.start()
        t.join(60)
        self.assertFalse(t.is_alive(), "写しの作成が 60 秒で戻らない")
        self.assertEqual(len(os.listdir(os.path.join(self.tmp.name, "snap", "d"))), 3000)

    def test_venv_python_by_absolute_path_is_checked(self):
        self.repo()
        venv = os.path.join(self.tmp.name, "venv")
        write(os.path.join(venv, "pyvenv.cfg"), "home = /usr/bin\n")
        os.makedirs(os.path.join(venv, "bin"))
        os.symlink(PY, os.path.join(venv, "bin", "python"))
        write(os.path.join(venv, "lib", "python3.13", "site-packages", "__editable__.pkg.pth"),
              os.path.realpath(self.cwd) + "\n")
        cmd = [os.path.join(venv, "bin", "python"), "-c", "pass"]
        self.assertEqual(jb.Source(self.cwd)._venvs(cmd[0], {"PATH": "/usr/bin"}), [venv])   # 解釈系の場所から割り出す
        with mock.patch.dict(os.environ, {"VIRTUAL_ENV": ""}):     # 有効化しない
            with self.assertRaises(jb.JobError):
                jb.run_job(self.st, cmd, self.cwd, label="vp", launcher="direct")

    def test_interpreter_sys_path_into_tree_is_detected(self):
        self.repo()
        site = os.path.join(self.tmp.name, "site")
        write(os.path.join(site, "into-tree.pth"), os.path.realpath(self.cwd) + "\n")   # 解釈系の sys.path が作業のツリーへ
        cmd = ["python3", "-c", "pass"]
        with mock.patch.dict(os.environ, {"VIRTUAL_ENV": "", "PYTHONPATH": "", "PYTHONUSERBASE": self.tmp.name}):
            src = jb.Source(self.cwd)
            fake = subprocess.CompletedProcess([], 0, json.dumps(["/usr", ["/usr/lib/python3", os.path.realpath(self.cwd)]]), "")
            with mock.patch.object(jb.subprocess, "run", return_value=fake):
                self.assertEqual(src.editable_installs(dict(os.environ), cmd), 1)

    def test_venv_inside_tree_without_editable_is_allowed(self):
        # C の判定（PR #32、9559a2e）：作業のツリーの中の無視された .venv（editable なし）は、仮想環境自身の場所を数えない
        env = git_repo(self.cwd)
        write(os.path.join(self.cwd, ".gitignore"), ".venv/\n")
        write(os.path.join(self.cwd, "c.py"), "print('ok')\n")
        commit_all(self.cwd, env)
        subprocess.run([PY, "-m", "venv", "--without-pip", os.path.join(self.cwd, ".venv")], check=True)
        for exe in (os.path.join(self.cwd, ".venv", "bin", "python"), ".venv/bin/python"):   # 絶対・相対
            with self.subTest(exe=exe), mock.patch.dict(os.environ, {"VIRTUAL_ENV": ""}):
                label = "va" if exe.startswith("/") else "vr"
                res = jb.run_job(self.st, [exe, "c.py"], self.cwd, label=label, launcher="direct")
                self.procs.append(res["_proc"])
                res["_proc"].wait(timeout=20)
                r = self.rec(res["id"])
                self.assertEqual((r["end_reason"], r["live_source"]), ("completed", False))
        site = next(iter(__import__("glob").glob(os.path.join(self.cwd, ".venv", "lib", "python*", "site-packages"))))
        write(os.path.join(site, "__editable__.pkg.pth"), os.path.realpath(self.cwd) + "\n")   # 本物の editable は拒む
        with mock.patch.dict(os.environ, {"VIRTUAL_ENV": ""}):
            with self.assertRaises(jb.JobError):
                jb.run_job(self.st, [os.path.join(self.cwd, ".venv", "bin", "python"), "c.py"], self.cwd,
                           label="ve", launcher="direct")

    def editable_venv(self):
        env = git_repo(self.cwd)
        write(os.path.join(self.cwd, "c.py"), "print('ok')\n")
        commit_all(self.cwd, env)
        venv = os.path.join(self.tmp.name, "venv")
        write(os.path.join(venv, "pyvenv.cfg"), "home = /usr/bin\n")
        os.makedirs(os.path.join(venv, "bin"))
        os.symlink(PY, os.path.join(venv, "bin", "python"))
        write(os.path.join(venv, "lib", "python3.13", "site-packages", "__editable__.pkg.pth"),
              os.path.realpath(self.cwd) + "\n")
        return os.path.join(venv, "bin", "python")

    def test_editable_detected_through_env_and_shell(self):
        # E の判定（PR #32、7fd7448 の Minor）：env・sh -c を経る呼び方の中の解釈系も調べる
        py = self.editable_venv()
        for k, cmd in enumerate((["env", "FOO=1", "-u", "BAR", py, "c.py"], ["sh", "-c", f"cd . && {py} c.py"],
                                 ["bash", "-c", f"exec {py} c.py"])):
            with self.subTest(cmd=cmd[0]), mock.patch.dict(os.environ, {"VIRTUAL_ENV": ""}):
                with self.assertRaises(jb.JobError):
                    jb.run_job(self.st, cmd, self.cwd, label=f"w{k}", launcher="direct")
        self.assertEqual(jb.interpreters(["env", "A=1", "python3", "x"], self.cwd), (["python3"], False))   # 代入：未確認
        self.assertEqual(jb.interpreters(["env", "-S", f"A=1 {py} c.py"], self.cwd), ([py], False))  # env -S の中も見る
        for k, cmd in enumerate((["bash", "-lc", f"{py} c.py"], ["bash", "-ec", f"cd . && {py} c.py"],
                                 ["sh", "-c", f"true;{py} c.py"], ["timeout", "60", py, "c.py"],
                                 ["nice", "-n", "5", py, "c.py"])):
            with self.subTest(cmd=cmd), mock.patch.dict(os.environ, {"VIRTUAL_ENV": ""}):   # 束・区切り・前置き
                with self.assertRaises(jb.JobError):
                    jb.run_job(self.st, cmd, self.cwd, label=f"b{k}", launcher="direct")
        venv = os.path.dirname(os.path.dirname(py))
        for k, cmd in enumerate((["sh", "-c", "echo hi"], ["env", "-S", "sh -c true"], ["make"])):
            # 有効化した仮想環境は、コマンドの形によらず確かめる（C の判定 PR #42 の後退の再現）
            with self.subTest(cmd=cmd), mock.patch.dict(os.environ, {"VIRTUAL_ENV": venv}):
                with self.assertRaises(jb.JobError):
                    jb.run_job(self.st, cmd, self.cwd, label=f"v{k}", launcher="direct")
        self.assertEqual(jb.interpreters(["sh", "-c", "echo hi"], self.cwd), ([], False))   # 調べきれていない
        for cmd in (["make"], ["./run.sh"], ["sh", "launch.sh"], ["setsid", "-w", py], ["xargs", py],
                    ["taskset", "1", py], []):
            self.assertFalse(jb.interpreters(cmd, self.cwd)[1], cmd)   # 先頭が python の解釈系でなければ未確認
        self.assertTrue(jb.interpreters(["timeout", "60", "python3", "x"], self.cwd)[1])
        for pre in (["PATH=/tmp"], ["PYTHONPATH=/tmp"], ["PYTHONUSERBASE=/tmp"], ["FOO=1"], ["-C", "/tmp"], ["-i"],
                    ["-u", "X"]):   # env にオプションか代入が 1 つでもあれば未確認（許可の一覧の向き。F の指示、PR #47 の E）
            self.assertFalse(jb.interpreters(["env", *pre, "python3", "x"], self.cwd)[1], pre)
        self.assertTrue(jb.interpreters(["env", "python3", "x"], self.cwd)[1])            # 確かめた形だけ true
        self.assertTrue(jb.interpreters(["python3", "x"], self.cwd)[1])

    def test_python_named_script_is_not_executed_at_submit(self):
        # E の判定（PR #42 の Minor 1）：sys.path を聞く（実行する）のは、名前が python・python3・python3.N の物だけ
        env = git_repo(self.cwd)
        write(os.path.join(self.cwd, "tools", "python_job.sh"), "#!/bin/sh\necho ran >> \"$MARK\"\n")
        os.chmod(os.path.join(self.cwd, "tools", "python_job.sh"), 0o755)
        commit_all(self.cwd, env)
        mark = os.path.join(self.tmp.name, "mark")
        with mock.patch.dict(os.environ, {"VIRTUAL_ENV": "", "MARK": mark}):
            res = jb.run_job(self.st, ["sh", "-c", "tools/python_job.sh"], self.cwd, label="pj", launcher="direct")
        self.procs.append(res["_proc"])
        res["_proc"].wait(timeout=10)
        with open(mark) as f:
            self.assertEqual(f.read().splitlines(), ["ran"])                 # ジョブの 1 回だけ（投入の時に動かない）
        self.assertIs(self.rec(res["id"])["interpreters_checked_all"], False)  # シェルの文字列は未確認と記録

    def test_fresh_oserror_midway_restores_previous(self):
        env = git_repo(self.cwd)
        write(os.path.join(self.cwd, "s.txt"), "v1\n")
        commit_all(self.cwd, env)
        write(os.path.join(self.cwd, "u.txt"), "u1")
        cmd = ["sh", "-c", 'echo r > result.txt; echo o > "$ARH_JOB_OUTPUT/out.txt"']
        a = jb.run_job(self.st, cmd, self.cwd, label="fo", launcher="direct")
        self.procs.append(a["_proc"])
        a["_proc"].wait(timeout=10)

        def full(*x, **k):                                           # 写しの途中で容量の不足
            raise OSError(28, "No space left on device")
        with mock.patch.object(jb.shutil, "copy2", full):
            with self.assertRaises(OSError):
                jb.run_job(self.st, cmd, self.cwd, label="fo", launcher="direct", fresh=True)
        self.assertTrue(os.path.exists(os.path.join(self.st.src(a["id"]), "result.txt")))
        self.assertTrue(os.path.exists(os.path.join(self.st.out(a["id"]), "out.txt")))
        self.assertFalse([n for n in os.listdir(self.st.jobs) if ".prev-" in n])

    def test_fresh_refused_midway_restores_previous(self):
        env = git_repo(self.cwd)
        write(os.path.join(self.cwd, "s.txt"), "v1\n")
        commit_all(self.cwd, env)
        write(os.path.join(self.cwd, "u.txt"), "u1")                # 1 回目の前から置く（同じジョブにする）
        cmd = ["sh", "-c", 'echo r > result.txt; echo o > "$ARH_JOB_OUTPUT/out.txt"']
        a = jb.run_job(self.st, cmd, self.cwd, label="fr", launcher="direct")
        self.procs.append(a["_proc"])
        a["_proc"].wait(timeout=10)
        real = jb.shutil.copy2

        def copy2(src, dst, **k):                                   # 写す間に未追跡のファイルが変わる → 拒む
            r = real(src, dst, **k)
            with open(dst, "w") as f:
                f.write("u2")
            return r
        with mock.patch.object(jb.shutil, "copy2", copy2):
            with self.assertRaises(jb.JobError):
                jb.run_job(self.st, cmd, self.cwd, label="fr", launcher="direct", fresh=True)
        self.assertTrue(os.path.exists(os.path.join(self.st.src(a["id"]), "result.txt")))   # 元の名前に戻る
        self.assertTrue(os.path.exists(os.path.join(self.st.out(a["id"]), "out.txt")))
        self.assertFalse([n for n in os.listdir(self.st.jobs) if ".prev-" in n])           # 改名の跡が残らない
        self.assertEqual(jb.unit_name("fr", jb.job_key(cmd, self.cwd, [], jb.Source(self.cwd))[0]), a["id"])   # 同じジョブ

    def test_no_snapshot_is_recorded_as_unchecked(self):
        res = self.run_direct([PY, "-c", "pass"], label="ns")          # --no-snapshot（run_direct の既定）
        res["_proc"].wait(timeout=10)
        self.assertIs(self.rec(res["id"])["interpreters_checked_all"], False)

    def test_relative_command_missing_in_snapshot_refused(self):
        env = git_repo(self.cwd)
        write(os.path.join(self.cwd, ".gitignore"), "tools/\n")
        write(os.path.join(self.cwd, "a"), "x")
        commit_all(self.cwd, env)
        write(os.path.join(self.cwd, "tools", "run.sh"), "#!/bin/sh\ntrue\n")
        os.chmod(os.path.join(self.cwd, "tools", "run.sh"), 0o755)
        with self.assertRaises(jb.JobError):                       # 無視された物は写しに無い：黙って失敗させない
            jb.run_job(self.st, ["tools/run.sh"], self.cwd, label="rel", launcher="direct")

    def test_rewritten_args_are_reported(self):
        self.repo()
        out = os.path.join(self.cwd, "data.out")
        res = jb.run_job(self.st, ["sh", "-c", "true", out], self.cwd, label="rw", launcher="direct")
        self.procs.append(res["_proc"])
        res["_proc"].wait(timeout=10)
        self.assertEqual(res["rewritten_args"], [3])               # 写しに向けた引数の位置を投入の結果に出す

    def test_editable_install_pointing_to_tree_refused_unless_allowed(self):
        self.repo()
        venv = os.path.join(self.tmp.name, "venv")
        write(os.path.join(venv, "lib", "python3.13", "site-packages", "__editable__.pkg.pth"),
              os.path.realpath(self.cwd) + "\n")
        with mock.patch.dict(os.environ, {"VIRTUAL_ENV": venv}):
            with self.assertRaises(jb.JobError):
                jb.run_job(self.st, [PY, "-c", "pass"], self.cwd, label="ed", launcher="direct")
            res = jb.run_job(self.st, [PY, "-c", "pass"], self.cwd, label="ed", launcher="direct",
                             allow_live_source=True)
        self.procs.append(res["_proc"])
        res["_proc"].wait(timeout=10)
        self.assertTrue(self.rec(res["id"])["live_source"])

    def test_two_relaunches_second_refused_inside_lock(self):
        def run(argv, **k):
            if argv[:3] == ["systemctl", "--user", "is-active"]:
                return subprocess.CompletedProcess(argv, 3, "inactive\n", "")
            return subprocess.CompletedProcess(argv, 0, "", "")
        bad = self.run_direct([PY, "-c", "import sys;sys.exit(4)"], label="rl")
        bad["_proc"].wait(timeout=10)
        rec, spec = self.rec(bad["id"]), jb.read_json(self.st.argv(bad["id"]))
        jb._relaunch(self.st, bad["id"], rec, spec, self.cwd, "systemd", run)
        with self.assertRaises(jb.JobError) as cm:                # 古い rec を渡しても、鍵の中で読み直して拒む
            jb._relaunch(self.st, bad["id"], rec, spec, self.cwd, "systemd", run)
        self.assertEqual(cm.exception.code, 3)
        self.assertEqual(self.rec(bad["id"])["status"], "submitted")

    def test_resume_with_relative_input_from_another_place(self):
        write(os.path.join(self.cwd, "in.dat"), "i1")
        res = self.run_direct([PY, "-c", "import sys;sys.exit(4)"], label="ri", inputs=["in.dat"])
        res["_proc"].wait(timeout=10)
        old = os.getcwd()
        os.chdir(self.tmp.name)
        self.addCleanup(os.chdir, old)
        r = jb.resume(self.st, res["id"], launcher="direct")      # 記録の絶対のパスで読む
        self.procs.append(r["_proc"])
        r["_proc"].wait(timeout=10)

    def test_inputs_changed_while_waiting_or_running(self):
        inp = os.path.join(self.tmp.name, "ref.dat")
        write(inp, "v1")
        hold = self.run_direct([PY, "-c", "import time;time.sleep(30)"], label="gpu-a", gpu=True)
        self.assertTrue(wait_for(lambda: (self.rec(hold["id"]) or {}).get("phase") == "running"))
        marker = os.path.join(self.tmp.name, "ran")
        b = self.run_direct([PY, "-c", f"open({marker!r},'w')"], label="gpu-b", gpu=True, gpu_wait=15, inputs=[inp])
        write(inp, "v2")                                          # GPU を待つ間に入力が変わる
        os.killpg(hold["_proc"].pid, signal.SIGKILL)
        hold["_proc"].wait()
        b["_proc"].wait(timeout=20)
        self.assertEqual(self.rec(b["id"])["end_reason"], "inputs-changed")
        self.assertFalse(os.path.exists(marker))                  # 動かさない
        c = self.run_direct([PY, "-c", "import time;time.sleep(1.5)"], label="mid", inputs=[inp])
        self.assertTrue(wait_for(lambda: (self.rec(c["id"]) or {}).get("phase") == "running"))
        write(inp, "v3")                                          # 実行の途中で変わる
        c["_proc"].wait(timeout=10)
        r = self.rec(c["id"])
        self.assertEqual((r["end_reason"], r["inputs_changed_during_run"]), ("completed", True))

    def test_untracked_change_during_copy_is_refused(self):
        env = self.repo()
        write(os.path.join(self.cwd, "u.txt"), "u1")
        real = jb.shutil.copy2

        def copy2(src, dst, **k):                                 # 要約の後、コピーの時には内容が変わっている
            r = real(src, dst, **k)
            with open(dst, "w") as f:
                f.write("u2")
            return r
        with mock.patch.object(jb.shutil, "copy2", copy2):
            with self.assertRaises(jb.JobError):
                jb.run_job(self.st, [PY, "-c", "pass"], self.cwd, label="cp", launcher="direct")
        self.assertFalse(any(n.endswith(".src") for n in os.listdir(self.st.jobs)))   # 半端な写しは消す

    def test_export_ignore_and_external_diff_do_not_change_the_snapshot(self):
        env = git_repo(self.cwd)
        write(os.path.join(self.cwd, "keep.txt"), "k1\n")
        write(os.path.join(self.cwd, ".gitattributes"), "keep.txt export-ignore\n")
        commit_all(self.cwd, env)
        subprocess.run(["git", "-C", self.cwd, "config", "diff.external", "/bin/false"], check=True, env=env)
        write(os.path.join(self.cwd, "keep.txt"), "k2\n")
        out = os.path.join(self.tmp.name, "k.txt")
        res = jb.run_job(self.st, ["sh", "-c", f"cat keep.txt > {out}"], self.cwd, label="ea", launcher="direct")
        self.procs.append(res["_proc"])
        res["_proc"].wait(timeout=10)
        with open(out) as f:
            self.assertEqual(f.read(), "k2\n")                  # export-ignore でも写し、差分も当たる

    def test_record_readable_by_dispatcher_argv_private(self):
        res = self.run_direct([PY, "-c", "pass"], label="mode")
        res["_proc"].wait(timeout=10)
        self.assertEqual(oct(os.stat(self.st.rec(res["id"])).st_mode & 0o777), "0o644")
        self.assertEqual(oct(os.stat(self.st.argv(res["id"])).st_mode & 0o777), "0o600")

class EndReasonTests(Base):
    """#27：止められたジョブの終わり方（stopped・interrupted・killed）。systemd の状態は偽の systemctl。"""

    def start(self, label, code="import time;time.sleep(30)", **kw):
        a = self.run_direct([PY, "-c", code], label=label, **kw)
        self.assertTrue(wait_for(lambda: (self.rec(a["id"]) or {}).get("phase") == "running"))
        return a

    def test_sigterm_while_system_stopping_is_interrupted(self):
        a = self.start("reboot")
        self.manager("stopping", "running")
        os.kill(self.rec(a["id"])["pid"], signal.SIGTERM)          # 系の停止の時に systemd が送る形
        a["_proc"].wait(timeout=10)
        r = self.rec(a["id"])
        self.assertEqual((r["end_reason"], r["stop_requested"]), ("interrupted", False))
        self.assertEqual(r["manager_state"], {"system": "stopping", "user": "running"})
        self.assertEqual(jb.status(self.st)[0]["end_reason"], "interrupted")

    def test_sigterm_while_user_manager_stopping_is_interrupted(self):
        a = self.start("logout")
        self.manager("running", "stopping")
        os.kill(self.rec(a["id"])["pid"], signal.SIGTERM)
        a["_proc"].wait(timeout=10)
        self.assertEqual(self.rec(a["id"])["end_reason"], "interrupted")

    def test_sigterm_from_unknown_sender_is_killed(self):
        a = self.start("other")
        os.kill(self.rec(a["id"])["pid"], signal.SIGTERM)
        a["_proc"].wait(timeout=10)
        r = self.rec(a["id"])
        self.assertEqual((r["end_reason"], r["term_signal"]), ("killed", "SIGTERM"))
        with open(os.path.join(self.fakesys, "calls")) as f:             # 問い合わせは偽物に届いた
            self.assertIn("--user is-system-running", f.read())

    def test_stop_wins_over_system_stopping(self):
        a = self.start("both")
        self.manager("stopping", "stopping")
        jb.stop(self.st, pid=self.rec(a["id"])["pid"])
        a["_proc"].wait(timeout=10)
        self.assertEqual(self.rec(a["id"])["end_reason"], "stopped")

    def test_child_exiting_zero_after_sigterm_is_not_completed(self):
        ready = os.path.join(self.tmp.name, "ready")
        code = ("import signal,sys,time\n"
                "signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))\n"      # 途中の保存をして 0 で終わる計算
                f"open({ready!r}, 'w').close()\n"                              # 受け手を置いてから知らせる
                "time.sleep(30)")
        a = self.start("ckpt", code)
        self.assertTrue(wait_for(lambda: os.path.exists(ready)))       # 負荷の下で受け手より先に届く競合を避ける
        self.manager("stopping", "running")
        os.kill(self.rec(a["id"])["pid"], signal.SIGTERM)
        a["_proc"].wait(timeout=10)
        r = self.rec(a["id"])
        self.assertEqual((r["end_reason"], r["exit_code"]), ("interrupted", 0))
        self.assertNotEqual(jb.end_reason_of(r), "completed")            # resume で続けられる

    def test_child_killed_by_signal_without_sigterm_is_killed(self):
        a = self.start("oom")
        child = [int(p) for p in open(f"/proc/{self.rec(a['id'])['pid']}/task/{self.rec(a['id'])['pid']}/children").read().split()]
        self.assertEqual(len(child), 1)
        os.kill(child[0], signal.SIGKILL)                               # OOM などで子だけが殺された
        a["_proc"].wait(timeout=10)
        r = self.rec(a["id"])
        self.assertEqual((r["end_reason"], r["exit_code"], r["term_signal"]), ("killed", -9, None))

    def test_sigterm_while_waiting_for_gpu_is_recorded(self):
        hold = self.start("gpu-hold", gpu=True)
        b = self.run_direct([PY, "-c", "open('ran','w')"], label="gpu-wait", gpu=True, gpu_wait=60)
        self.assertTrue(wait_for(lambda: (self.rec(b["id"]) or {}).get("phase") == "waiting-gpu"))
        time.sleep(0.3)
        self.manager("stopping", "running")
        os.kill(b["_proc"].pid, signal.SIGTERM)
        b["_proc"].wait(timeout=10)
        r = self.rec(b["id"])
        self.assertEqual((r["status"], r["end_reason"], r["exit_code"]), ("ended", "interrupted", None))
        self.assertFalse(os.path.exists(os.path.join(self.cwd, "ran")))   # 子は起こしていない
        self.assertTrue(jb.running(self.rec(hold["id"])))                 # 保持者はそのまま

    def test_resume_clears_stop_mark(self):
        a = self.start("again")
        jb.stop(self.st, pid=self.rec(a["id"])["pid"])
        a["_proc"].wait(timeout=10)
        self.assertTrue(os.path.isfile(self.st.stop_mark(a["id"])))
        r = jb.resume(self.st, a["id"], launcher="direct")
        self.procs.append(r["_proc"])
        self.assertFalse(os.path.exists(self.st.stop_mark(a["id"])))   # 前の stop を次の実行に持ち込まない
        self.assertTrue(wait_for(lambda: (self.rec(a["id"]) or {}).get("phase") == "running"))
        os.kill(self.rec(a["id"])["pid"], signal.SIGTERM)
        r["_proc"].wait(timeout=10)
        self.assertEqual(self.rec(a["id"])["end_reason"], "killed")
        self.assertEqual(self.rec(a["id"])["previous_end"], "stopped")

    def test_resume_of_snapshot_job_clears_stop_mark(self):
        env = git_repo(self.cwd)
        write(os.path.join(self.cwd, "s.txt"), "v1\n")
        subprocess.run(["git", "-C", self.cwd, "add", "s.txt"], check=True, env=env)
        subprocess.run(["git", "-C", self.cwd, "commit", "-qm", "c"], check=True, env=env)
        a = self.run_direct([PY, "-c", "import time;time.sleep(30)"], label="snap", snapshot=True)
        self.assertTrue(wait_for(lambda: (self.rec(a["id"]) or {}).get("phase") == "running"))
        jb.stop(self.st, pid=self.rec(a["id"])["pid"])
        a["_proc"].wait(timeout=10)
        self.assertEqual(self.rec(a["id"])["end_reason"], "stopped")
        r = jb.resume(self.st, a["id"], launcher="direct")              # 同じ写しで起動し直す経路
        self.procs.append(r["_proc"])
        self.assertTrue(r.get("resumed"))
        self.assertFalse(os.path.exists(self.st.stop_mark(a["id"])))

    def test_rerun_clears_stop_mark(self):
        cmd = [PY, "-c", "import time;time.sleep(30)"]
        a = self.start("rerun")
        jb.stop(self.st, pid=self.rec(a["id"])["pid"])
        a["_proc"].wait(timeout=10)
        b = self.run_direct(cmd, label="rerun")
        self.assertEqual(b["id"], a["id"])
        self.assertFalse(os.path.exists(self.st.stop_mark(a["id"])))

    def test_unit_stop_marks_and_clears_on_failure(self):
        jid = "arh-job-calc-0123456789ab"
        jb.write_json(self.st.rec(jid), {"id": jid, "status": "running"})
        ok = lambda argv, **k: subprocess.CompletedProcess(argv, 0, "", "")
        jb.stop(self.st, unit=jid, run=ok)
        self.assertTrue(os.path.isfile(self.st.stop_mark(jid)))
        os.unlink(self.st.stop_mark(jid))
        bad = lambda argv, **k: subprocess.CompletedProcess(argv, 5, "", "")
        with self.assertRaises(jb.JobError):
            jb.stop(self.st, unit=jid, run=bad)
        self.assertFalse(os.path.exists(self.st.stop_mark(jid)))        # 止められなかった：印を残さない
        jb.stop(self.st, unit="arh-job-none-0123456789ab", run=ok)       # 記録の無い unit：印を置かない
        self.assertFalse(os.path.exists(self.st.stop_mark("arh-job-none-0123456789ab")))

    def test_manager_states_parsing(self):
        def run(out=None, exc=None):
            def f(argv, **k):
                self.assertEqual(k.get("timeout"), jb.MANAGER_QUERY_TIMEOUT)
                if exc:
                    raise exc
                return subprocess.CompletedProcess(argv, 1, out, "")
            return f
        self.assertEqual(jb.manager_states(run("stopping\n")), {"system": "stopping", "user": "stopping"})
        self.assertEqual(jb.manager_states(run("")), {"system": None, "user": None})
        self.assertEqual(jb.manager_states(run(exc=FileNotFoundError())), {"system": None, "user": None})
        self.assertEqual(jb.manager_states(run(exc=subprocess.TimeoutExpired("x", 5))), {"system": None, "user": None})
        st = {"system": None, "user": None}
        self.assertEqual(jb.term_reason(self.st, "arh-job-x-0123456789ab", st), "killed")   # 分からなければ killed

class EndReasonFollowupTests(Base):
    """C・E の判定 PR #50 の指摘（2 回目の SIGTERM、SIGKILL された停止、起こしている最中・子の終わりの後の SIGTERM）。"""

    def inproc(self, argv, jid="arh-job-inproc-0123456789ab"):
        """包むプロセスの中身を、この試験のプロセスで動かす（Popen・入力の要約を差し替えるため）。"""
        jb.write_json(self.st.argv(jid), {"argv": argv, "cwd": self.cwd, "inputs": [], "inputs_sha256": [],
                                          "gpu": False}, mode=0o600)
        jb.write_json(self.st.rec(jid), {"id": jid, "status": "submitted"})
        self.addCleanup(signal.signal, signal.SIGTERM, signal.getsignal(signal.SIGTERM))
        return jid

    def test_second_sigterm_while_closing_the_record_is_ignored(self):
        hold = self.run_direct([PY, "-c", "import time;time.sleep(30)"], label="gpu-hold", gpu=True)
        self.assertTrue(wait_for(lambda: (self.rec(hold["id"]) or {}).get("phase") == "running"))
        b = self.run_direct([PY, "-c", "pass"], label="gpu-wait", gpu=True, gpu_wait=60)
        self.assertTrue(wait_for(lambda: (self.rec(b["id"]) or {}).get("phase") == "waiting-gpu"))
        time.sleep(0.3)
        with open(os.path.join(self.fakesys, "delay"), "w") as f:      # 問い合わせを遅くして、その間に 2 回目を送る
            f.write("1")
        jb.stop(self.st, pid=b["_proc"].pid)
        time.sleep(0.4)
        os.kill(b["_proc"].pid, signal.SIGTERM)
        b["_proc"].wait(timeout=15)
        r = self.rec(b["id"])
        self.assertEqual((r["status"], r["end_reason"]), ("ended", "stopped"))
        self.assertEqual(jb.end_reason_of(r, self.st), "stopped")

    def test_sigkilled_after_stop_reads_stopped(self):
        ready = os.path.join(self.tmp.name, "ready")
        code = ("import signal,time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                f"open({ready!r}, 'w').close()\ntime.sleep(30)")
        a = self.run_direct([PY, "-c", code], label="stubborn")
        self.assertTrue(wait_for(lambda: os.path.exists(ready)))
        jb.stop(self.st, pid=self.rec(a["id"])["pid"])                 # 子は SIGTERM を無視する
        time.sleep(0.3)
        os.killpg(a["_proc"].pid, signal.SIGKILL)                       # 停止の待ちが切れた形
        a["_proc"].wait(timeout=10)
        self.assertEqual(self.rec(a["id"])["status"], "running")
        self.assertEqual(jb.status(self.st)[0]["end_reason"], "stopped")
        r = jb.resume(self.st, a["id"], launcher="direct")
        self.procs.append(r["_proc"])
        self.assertEqual(self.rec(a["id"])["previous_end"], "stopped")  # 印を消す前に読む
        self.assertFalse(os.path.exists(self.st.stop_mark(a["id"])))

    def test_sigkilled_without_stop_is_still_interrupted(self):
        a = self.run_direct([PY, "-c", "import time;time.sleep(30)"], label="plainkill")
        self.assertTrue(wait_for(lambda: (self.rec(a["id"]) or {}).get("phase") == "running"))
        os.killpg(a["_proc"].pid, signal.SIGKILL)
        a["_proc"].wait(timeout=10)
        self.assertEqual(jb.status(self.st)[0]["end_reason"], "interrupted")

    def test_sigterm_while_launching_child_is_forwarded_after_launch(self):
        jid = self.inproc([PY, "-c", "import time;time.sleep(20)"])
        real, box = subprocess.Popen, {}

        def slow_popen(*a, **k):
            p = real(*a, **k)
            if "p" not in box:                  # 最初の 1 回（子の起動）だけ。問い合わせの subprocess.run は素通し
                box["p"] = p
                self.addCleanup(lambda: p.poll() is None and (p.kill(), p.wait()))
                os.kill(os.getpid(), signal.SIGTERM)       # 起こしている最中に届く
                time.sleep(0.2)
            return p
        t0 = time.monotonic()
        with mock.patch.object(jb.subprocess, "Popen", slow_popen):
            jb.exec_job(self.st, jid)
        self.assertLess(time.monotonic() - t0, 10)            # 受けた SIGTERM を子に渡した（渡さなければ 20 秒待つ）
        self.assertIsNotNone(box["p"].poll())                 # 子を残したまま記録を閉じない
        r = self.rec(jid)
        self.assertEqual((r["end_reason"], r["term_signal"], r["exit_code"]), ("killed", "SIGTERM", -15))

    def test_sigterm_after_child_finished_keeps_completed(self):
        jid = self.inproc([PY, "-c", "pass"])
        real, n = jb._input_hashes, {"calls": 0}

        def hashes(x):
            n["calls"] += 1
            if n["calls"] == 2:                  # 子が終わった後の取り直しの間に届く
                os.kill(os.getpid(), signal.SIGTERM)
                time.sleep(0.2)
            return real(x)
        with mock.patch.object(jb, "_input_hashes", hashes):
            self.assertEqual(jb.exec_job(self.st, jid), 0)
        self.assertEqual(n["calls"], 2)
        r = self.rec(jid)
        self.assertEqual((r["end_reason"], r["exit_code"]), ("completed", 0))
        self.assertNotIn("term_signal", r)


class ParentRecordRaceTests(Base):
    """CI の揺れ（#1 7492981468）の原因の固定：親（run_job・resume の _relaunch）が記録を読んでから pid を書く間に、子（_exec）の
    書いた phase・end_reason を古い中身で消していた。親の読みの直後に遅れを差し込み、子が先に書く形を毎回作る。"""

    def slow_parent_reads(self, delay=1.0):
        real = jb.read_json

        def slow(path):
            data = real(path)
            if sys._getframe(1).f_code.co_name in ("run_job", "_relaunch") and path.endswith(".json"):
                time.sleep(delay)                                            # 子がこの間に書く
            return data
        patch = mock.patch.object(jb, "read_json", slow)
        patch.start()
        self.addCleanup(patch.stop)

    def test_quick_job_end_is_not_erased_by_the_parent(self):
        self.slow_parent_reads()
        a = self.run_direct([PY, "-c", "pass"], label="quick")
        a["_proc"].wait(timeout=20)
        r = self.rec(a["id"])
        self.assertEqual((r.get("status"), r.get("end_reason")), ("ended", "completed"), r)

    def test_running_phase_is_not_erased_by_the_parent(self):
        self.slow_parent_reads()
        a = self.run_direct([PY, "-c", "import time;time.sleep(30)"], label="slowphase")
        self.assertTrue(wait_for(lambda: (self.rec(a["id"]) or {}).get("phase") == "running", timeout=20),
                        self.rec(a["id"]))

    def test_resume_end_is_not_erased_by_the_parent(self):
        """同じ写しで再開する経路（_relaunch）。写しの無い再開は run_job を通る（上の試験と同じ）。"""
        env = git_repo(self.cwd)
        write(os.path.join(self.cwd, "s.py"), "import os,sys;sys.exit(0 if os.path.exists(os.path.join(os.environ['ARH_JOB_ORIGIN'], 'ok')) else 3)\n")
        subprocess.run(["git", "-C", self.cwd, "add", "s.py"], check=True, env=env)
        subprocess.run(["git", "-C", self.cwd, "commit", "-qm", "c"], check=True, env=env)
        a = self.run_direct([PY, "s.py"], label="again2", snapshot=True)        # 1 回目は失敗で終わる（再開できる形）
        a["_proc"].wait(timeout=20)
        self.assertEqual(self.rec(a["id"])["end_reason"], "failed")
        write(os.path.join(self.cwd, "ok"), "")
        self.slow_parent_reads()
        r = jb.resume(self.st, a["id"], launcher="direct")
        self.assertTrue(r.get("resumed"))
        self.procs.append(r["_proc"])
        r["_proc"].wait(timeout=20)
        rec = self.rec(a["id"])
        self.assertEqual((rec.get("status"), rec.get("end_reason")), ("ended", "completed"), rec)

    def test_parent_does_not_write_after_the_child_ended(self):
        """C の #215 の軽微 1：親が鍵を取る前に子が最後まで終えても、親は submitted でない記録に書かない。"""
        real = jb._flock

        class late(real):
            def __enter__(self):
                if os.path.basename(self.path).startswith("rec-") and os.getpid() == parent:
                    time.sleep(1.5)                                          # 親の鍵の前：子が先に終わる
                return super().__enter__()
        parent = os.getpid()
        patch = mock.patch.object(jb, "_flock", late)
        patch.start()
        self.addCleanup(patch.stop)
        a = self.run_direct([PY, "-c", "pass"], label="late")
        a["_proc"].wait(timeout=20)
        r = self.rec(a["id"])
        self.assertEqual((r.get("status"), r.get("end_reason")), ("ended", "completed"), r)

    def test_spec_missing_ends_the_record(self):
        """C の #215 の軽微 2：投入の写し（.argv）が無い時、子は鍵の中で spec-missing で終える。"""
        jid = "arh-job-nospec-0123456789ab"
        jb.write_json(self.st.rec(jid), {"id": jid, "status": "submitted"})
        self.assertEqual(jb.exec_job(self.st, jid), 2)
        r = self.rec(jid)
        self.assertEqual((r.get("status"), r.get("end_reason")), ("ended", "spec-missing"), r)
        self.assertTrue(os.path.isfile(self.st.rec_lock(jid)))

    def test_record_shape_is_unchanged_and_old_records_are_read(self):
        """記録の形は変えない（鍵は別のファイル）。鍵のファイルの無い前の記録も読める・再開できる。"""
        a = self.run_direct([PY, "-c", "import os,sys;sys.exit(0 if os.path.exists(\"ok\") else 3)"], label="shape")
        a["_proc"].wait(timeout=20)
        r = self.rec(a["id"])
        self.assertFalse([k for k in r if "lock" in k])
        self.assertTrue(os.path.isfile(self.st.rec_lock(a["id"])))
        self.assertEqual(os.path.dirname(self.st.rec_lock(a["id"])), os.path.join(self.st.jobs, ".locks"))
        self.assertFalse([n for n in os.listdir(self.st.jobs) if n.endswith(".json") and "lock" in n])
        os.remove(self.st.rec_lock(a["id"]))                                  # 前の版の記録（鍵のファイルが無い）
        self.assertEqual([x["end_reason"] for x in jb.status(self.st) if x["id"] == a["id"]], [r["end_reason"]])
        self.assertNotEqual(r["end_reason"], "completed")
        write(os.path.join(self.cwd, "ok"), "")
        r2 = jb.resume(self.st, a["id"], launcher="direct")
        self.procs.append(r2["_proc"])
        r2["_proc"].wait(timeout=20)
        self.assertEqual(self.rec(a["id"])["end_reason"], "completed")


if __name__ == "__main__":
    unittest.main()
