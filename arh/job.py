"""長時間の計算のジョブ（#27、M3、要求仕様 R-JOB・R-RES）。標準ライブラリだけ。単独で起動できる。

  python3 -I <道具>/arh/job.py --state DIR run [--label L] [--gpu] [--gpu-wait SEC] [--cpu-quota 100%] [--mem 4G]
                                          [--timeout 6h] [--threads 1] [--input FILE]... [--launcher systemd|direct] -- <コマンド>...
  python3 -I <道具>/arh/job.py --state DIR stop (--unit arh-job-… | --pid N)
  python3 -I <道具>/arh/job.py --state DIR status
  python3 -I <道具>/arh/job.py --state DIR resume <ジョブの ID>

- 起動：利用者の systemd の transient unit（`systemd-run --user`。unit 名 = ジョブの ID）。CPU・メモリ・時間の上限は unit の性質
  （CPUQuota・MemoryMax・RuntimeMaxSec）。BLAS・OpenMP のスレッドの数は既定で 1（OMP・OPENBLAS・MKL・NUMEXPR・VECLIB）。
- **同じジョブの重複の拒否**：ジョブの要約 = コマンド・作業の場所・コミット（と作業のツリーの未コミットの有無）・入力のファイルの内容。
  同じ要約のジョブが動いていれば拒む（終了の状態 3）。異常終了・中断の後の再投入は拒まない。
- **GPU の排他**：`--gpu` のジョブは、unit の中のプロセスが `<state>/locks/gpu` の flock を持つ（同時に 1 つ）。保持者が終われば
  OS が解放する。待つ時間は `--gpu-wait`（既定 0 = 待たずに失敗）。
- **停止は unit の名前か PID だけ**（名前の一致では止めない）。PID は、その PID が arh のジョブの unit に属することを確かめてから。
- 記録 `<state>/jobs/<ID>.json`：コマンドの先頭の名前と要約、コミット、開始・終了の時刻、終わり方、終了の状態（識別の情報を入れない）。
  再開のためのコマンドの全体は、別のファイル `<ID>.argv`（0600、ローカルだけ）に置く。途中の保存と再開はジョブの側の責任で、
  `resume` は同じコマンドを同じ場所で起動し直す口だけを持つ。
- 終了の状態：0 = 受け付けた・止めた／1 = 失敗／2 = 使い方・検査できない／3 = 重複・GPU が使用中で拒否。
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone

THREAD_VARS = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS",
               "VECLIB_MAXIMUM_THREADS")
UNIT_RE = re.compile(r"^arh-job-[a-z0-9][a-z0-9-]{0,40}-[0-9a-f]{12}$")
LABEL_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
SELF = os.path.abspath(__file__)


class JobError(Exception):
    def __init__(self, msg: str, code: int = 2):
        super().__init__(msg)
        self.code = code


def iso(t: float | None = None) -> str:
    return datetime.fromtimestamp(time.time() if t is None else t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_json(path: str, data, mode: int = 0o640) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp-{os.getpid()}"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def read_json(path: str):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------- ジョブの要約

def _git(cwd: str, *args: str) -> str | None:
    try:
        p = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return p.stdout.strip() if p.returncode == 0 else None


def job_key(argv: list[str], cwd: str, inputs: list[str]) -> tuple[str, dict]:
    """(要約, 記録に残す構成)。"""
    commit = _git(cwd, "rev-parse", "HEAD")
    dirty = None
    if commit:
        st = _git(cwd, "status", "--porcelain")
        dirty = bool(st) if st is not None else None
    h = hashlib.sha256()
    h.update(json.dumps(argv).encode())
    h.update(os.path.realpath(cwd).encode())
    h.update((commit or "no-git").encode())
    h.update(str(dirty).encode())
    in_hashes = []
    for p in inputs:
        try:
            with open(p, "rb") as f:
                d = hashlib.sha256(f.read()).hexdigest()
        except OSError:
            raise JobError("入力のファイルを読めない") from None
        in_hashes.append(d)
        h.update(d.encode())
    meta = {"command": os.path.basename(argv[0]), "command_sha256": hashlib.sha256(json.dumps(argv).encode()).hexdigest(),
            "commit": commit, "dirty": dirty, "inputs_sha256": in_hashes}
    return h.hexdigest(), meta


# ---------------------------------------------------------------- 状態

class State:
    def __init__(self, d: str):
        self.d = d

    def rec(self, jid: str) -> str:
        return os.path.join(self.d, "jobs", f"{jid}.json")

    def argv(self, jid: str) -> str:
        return os.path.join(self.d, "jobs", f"{jid}.argv")

    def lock(self, name: str) -> str:
        return os.path.join(self.d, "locks", name)


def _proc_start(pid: int) -> str | None:
    try:
        with open(f"/proc/{pid}/stat", encoding="ascii", errors="replace") as f:
            return f.read().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return None


def running(rec: dict | None) -> bool:
    """記録の上で動いているか（pid と開始の時刻の一致）。"""
    if not rec or rec.get("status") != "running":
        return False
    pid, st = rec.get("pid"), rec.get("proc_start")
    return isinstance(pid, int) and st is not None and _proc_start(pid) == st


def end_reason_of(rec: dict | None) -> str | None:
    """記録の終わり方。running のままプロセスが無い = interrupted（包むプロセスごと止まった）。"""
    if not rec:
        return None
    if rec.get("status") == "running" and not running(rec):
        return "interrupted"
    return rec.get("end_reason")


def systemd_active(unit: str, run=subprocess.run) -> bool | None:
    try:
        p = run(["systemctl", "--user", "is-active", unit], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    s = p.stdout.strip()
    if s in ("active", "activating", "deactivating", "reloading"):
        return True
    if s in ("inactive", "failed", "unknown", ""):
        return False
    return None


# ---------------------------------------------------------------- 起動

def unit_name(label: str, key: str) -> str:
    return f"arh-job-{label}-{key[:12]}"


def systemd_argv(unit: str, wrapper: list[str], cwd: str, cpu_quota: str | None, mem: str | None,
                 timeout: str | None, threads: int) -> list[str]:
    a = ["systemd-run", "--user", f"--unit={unit}", "--collect", "--no-block", f"--working-directory={cwd}",
         "-p", "KillMode=control-group"]
    if cpu_quota:
        a += ["-p", f"CPUQuota={cpu_quota}"]
    if mem:
        a += ["-p", f"MemoryMax={mem}", "-p", "MemorySwapMax=0"]
    if timeout:
        a += ["-p", f"RuntimeMaxSec={timeout}"]
    for v in THREAD_VARS:
        a.append(f"--setenv={v}={threads}")
    return a + ["--"] + wrapper


def run_job(state: State, argv: list[str], cwd: str, label: str = "job", gpu: bool = False, gpu_wait: float = 0.0,
            cpu_quota: str | None = None, mem: str | None = None, timeout: str | None = None, threads: int = 1,
            inputs: list[str] = (), launcher: str = "systemd", run=subprocess.run) -> dict:
    if not argv:
        raise JobError("コマンドが無い")
    if not LABEL_RE.match(label):
        raise JobError("ラベルは英小文字・数字・- の 41 字まで")
    key, meta = job_key(argv, cwd, list(inputs))
    jid = unit_name(label, key)
    with _flock(state.lock(f"submit-{jid}")):     # 同じジョブの同時の投入を直列に
        rec = read_json(state.rec(jid))
        busy = running(rec)
        if launcher == "systemd":
            act = systemd_active(jid, run)
            if act is None:
                raise JobError("ジョブの状態を確かめられない（systemd に問い合わせられない）")
            busy = busy or act
        if busy:
            raise JobError("同じジョブが動いている（重複を拒否）", 3)
        os.makedirs(os.path.dirname(state.argv(jid)), exist_ok=True)
        fd = os.open(state.argv(jid), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"argv": argv, "cwd": os.path.realpath(cwd), "label": label, "gpu": gpu, "gpu_wait": gpu_wait,
                       "cpu_quota": cpu_quota, "mem": mem, "timeout": timeout, "threads": threads,
                       "inputs": list(inputs)}, f)
        write_json(state.rec(jid), {"id": jid, "key": key, "label": label, "status": "submitted", "submitted_at": iso(),
                                    "gpu": gpu, "threads": threads, **meta,
                                    "previous_end": end_reason_of(rec)})
        wrapper = [sys.executable, "-I", SELF, "--state", state.d, "_exec", jid]
        if launcher == "systemd":
            run(["systemctl", "--user", "reset-failed", jid], capture_output=True, text=True)
            p = run(systemd_argv(jid, wrapper, cwd, cpu_quota, mem, timeout, threads), capture_output=True, text=True)
            if p.returncode != 0:
                write_json(state.rec(jid), {**read_json(state.rec(jid)), "status": "ended", "end_reason": "launch-failed"})
                raise JobError("systemd-run が失敗した", 1)
            return {"id": jid, "unit": jid, "launched": "systemd"}
        env = dict(os.environ, **{v: str(threads) for v in THREAD_VARS})
        proc = subprocess.Popen(wrapper, cwd=cwd, env=env, start_new_session=True)
        # 投入の排他の中で、包むプロセスの pid を先に記録する（本体が記録を書く前の重複の確認のすき間を無くす）
        st = None
        for _ in range(50):
            st = _proc_start(proc.pid)
            if st:
                break
            time.sleep(0.01)
        cur = read_json(state.rec(jid)) or {}
        if cur.get("status") == "submitted":
            write_json(state.rec(jid), {**cur, "status": "running", "pid": proc.pid, "proc_start": st})
        return {"id": jid, "pid": proc.pid, "launched": "direct", "_proc": proc}


class _flock:
    def __init__(self, path: str, wait: float | None = None):
        self.path, self.wait, self.fd = path, wait, None

    def __enter__(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o660)
        if self.wait is None:
            fcntl.flock(self.fd, fcntl.LOCK_EX)
            return True
        end = time.monotonic() + self.wait
        while True:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return True
            except BlockingIOError:
                if time.monotonic() >= end:
                    os.close(self.fd)
                    self.fd = None
                    return False
                time.sleep(0.1)

    def __exit__(self, *a):
        if self.fd is not None:
            os.close(self.fd)   # 閉じれば解放（プロセスが死んでも OS が解放する）


def exec_job(state: State, jid: str) -> int:
    """unit（または直接の起動）の中身。GPU の排他を、このプロセスが持つ。"""
    spec = read_json(state.argv(jid))
    rec = read_json(state.rec(jid)) or {}
    if not spec:
        write_json(state.rec(jid), {**rec, "status": "ended", "end_reason": "spec-missing", "ended_at": iso()})
        return 2
    pid = os.getpid()
    write_json(state.rec(jid), {**rec, "status": "running", "pid": pid, "proc_start": _proc_start(pid),
                                "phase": "waiting-gpu" if spec.get("gpu") else "starting"})
    rec = read_json(state.rec(jid)) or rec
    lock = _flock(state.lock("gpu"), wait=float(spec.get("gpu_wait") or 0)) if spec.get("gpu") else None
    got = lock.__enter__() if lock else True
    try:
        if not got:
            write_json(state.rec(jid), {**rec, "status": "ended", "end_reason": "gpu-busy", "ended_at": iso()})
            return 3
        write_json(state.rec(jid), {**rec, "status": "running", "phase": "running", "started_at": iso()})
        try:
            child = subprocess.Popen(spec["argv"], cwd=spec["cwd"])
        except OSError:
            write_json(state.rec(jid), {**read_json(state.rec(jid)), "status": "ended", "end_reason": "failed",
                                        "exit_code": None, "ended_at": iso()})
            return 1

        def forward(sig, _frame):
            try:
                child.send_signal(sig)
            except ProcessLookupError:
                pass
        signal.signal(signal.SIGTERM, forward)
        code = child.wait()
        reason = "completed" if code == 0 else ("killed" if code < 0 else "failed")
        write_json(state.rec(jid), {**read_json(state.rec(jid)), "status": "ended", "end_reason": reason,
                                    "exit_code": code, "ended_at": iso()})
        return 0 if code == 0 else 1
    finally:
        if lock and got:
            lock.__exit__()


# ---------------------------------------------------------------- 停止・一覧・再開

def _pid_belongs_to_job(pid: int, state: State) -> str | None:
    """PID がジョブ（記録の pid と開始の時刻が一致、または cgroup が arh-job- の unit）なら、そのジョブの ID。"""
    try:
        with open(f"/proc/{pid}/cgroup", encoding="utf-8") as f:
            cg = f.read()
    except OSError:
        return None
    m = re.search(r"/(arh-job-[a-z0-9-]+-[0-9a-f]{12})\.(?:service|scope)", cg)
    if m:
        return m.group(1)
    jobs = os.path.join(state.d, "jobs")
    for name in os.listdir(jobs) if os.path.isdir(jobs) else []:
        if name.endswith(".json"):
            rec = read_json(os.path.join(jobs, name))
            if rec and rec.get("pid") == pid and running(rec):
                return rec.get("id")
    return None


def stop(state: State, unit: str | None = None, pid: int | None = None, run=subprocess.run) -> dict:
    if (unit is None) == (pid is None):
        raise JobError("--unit か --pid のどちらか 1 つを指定する")
    if unit is not None:
        if not UNIT_RE.match(unit):
            raise JobError("unit の名前の形が違う（arh-job-<ラベル>-<12 桁の 16 進>。名前の一致では止めない）")
        p = run(["systemctl", "--user", "stop", unit], capture_output=True, text=True)
        if p.returncode != 0:
            raise JobError("systemctl --user stop が失敗した", 1)
        return {"stopped": unit}
    jid = _pid_belongs_to_job(pid, state)
    if jid is None:
        raise JobError("その PID は arh のジョブではない（止めない）")
    os.kill(pid, signal.SIGTERM)
    return {"stopped_pid": pid, "job": jid}


def status(state: State) -> list[dict]:
    out = []
    jobs = os.path.join(state.d, "jobs")
    for name in sorted(os.listdir(jobs)) if os.path.isdir(jobs) else []:
        if name.endswith(".json"):
            rec = read_json(os.path.join(jobs, name)) or {}
            out.append({k: rec.get(k) for k in ("id", "status", "exit_code", "submitted_at",
                                                  "started_at", "ended_at", "command", "commit", "dirty", "gpu")}
                       | {"alive": running(rec), "end_reason": end_reason_of(rec)})
    return out


def resume(state: State, jid: str, launcher: str = "systemd", run=subprocess.run) -> dict:
    rec = read_json(state.rec(jid))
    spec = read_json(state.argv(jid))
    if not rec or not spec:
        raise JobError("そのジョブの記録が無い")
    if end_reason_of(rec) == "completed":
        raise JobError("そのジョブは正常に終わっている（再開しない）")
    if running(rec):
        raise JobError("そのジョブは動いている（重複を拒否）", 3)
    return run_job(state, spec["argv"], spec["cwd"], spec["label"], spec["gpu"], spec["gpu_wait"], spec["cpu_quota"],
                   spec["mem"], spec["timeout"], spec["threads"], spec["inputs"], launcher, run)


# ---------------------------------------------------------------- 入口

class _Parser(argparse.ArgumentParser):
    def error(self, message):
        sys.stderr.write(json.dumps({"error": "引数の誤り（使い方は --help）"}, ensure_ascii=False) + "\n")
        raise SystemExit(2)


def main(argv: list[str] | None = None) -> int:
    p = _Parser(prog="job")
    p.add_argument("--state", required=True)
    sub = p.add_subparsers(dest="cmd", required=True, parser_class=_Parser)
    r = sub.add_parser("run")
    r.add_argument("--label", default="job")
    r.add_argument("--gpu", action="store_true")
    r.add_argument("--gpu-wait", type=float, default=0.0)
    r.add_argument("--cpu-quota")
    r.add_argument("--mem")
    r.add_argument("--timeout")
    r.add_argument("--threads", type=int, default=1)
    r.add_argument("--input", action="append", default=[])
    r.add_argument("--launcher", choices=["systemd", "direct"], default="systemd")
    r.add_argument("command", nargs=argparse.REMAINDER)
    s = sub.add_parser("stop")
    s.add_argument("--unit")
    s.add_argument("--pid", type=int)
    sub.add_parser("status")
    rs = sub.add_parser("resume")
    rs.add_argument("id")
    rs.add_argument("--launcher", choices=["systemd", "direct"], default="systemd")
    e = sub.add_parser("_exec")
    e.add_argument("id")
    try:
        a = p.parse_args(argv)
    except SystemExit as ex:
        return int(ex.code or 0)
    st = State(a.state)
    try:
        if a.cmd == "run":
            cmd = a.command[1:] if a.command[:1] == ["--"] else a.command
            if a.threads < 1:
                raise JobError("--threads は 1 以上")
            res = run_job(st, cmd, os.getcwd(), a.label, a.gpu, a.gpu_wait, a.cpu_quota, a.mem, a.timeout,
                          a.threads, a.input, a.launcher)
            res.pop("_proc", None)
        elif a.cmd == "stop":
            res = stop(st, a.unit, a.pid)
        elif a.cmd == "status":
            res = {"jobs": status(st)}
        elif a.cmd == "resume":
            res = resume(st, a.id, a.launcher)
            res.pop("_proc", None)
        else:
            return exec_job(st, a.id)
    except JobError as ex:
        sys.stderr.write(json.dumps({"error": str(ex)}, ensure_ascii=False) + "\n")
        return ex.code
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
