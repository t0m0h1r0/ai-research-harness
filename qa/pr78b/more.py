"""E: PR 74 — the real CLI on the read-only "/" with a state-keeping fake systemctl: the pre-stop, its failure, signals
(during the pre-stop and during the preflight), a hanging systemctl. sandbox2.sh only."""
import json, os, signal, subprocess, sys, time
assert os.statvfs("/").f_flag & os.ST_RDONLY
sys.path.insert(0, ".")
import tests.test_admin as T
def fake(mode="ok"):
    open("/mnt/state", "w").write("enabled\n"); open("/mnt/calls", "w").close()
    dis = {"ok": "echo disabled > /mnt/state", "fail": "exit 1", "hang": "exec sleep 600", "slow": "sleep 3; echo disabled > /mnt/state"}[mode]
    open("/mnt/fake", "w").write("\n".join(['#!/bin/sh', 'echo "$*" >> /mnt/calls', 'case "$1" in', ' disable) %s ;;' % dis,
        ' is-enabled) cat /mnt/state ;;', ' is-active) grep -q ^enabled /mnt/state && echo active || echo inactive ;;', 'esac', 'exit 0']) + "\n")
def state(): return open("/mnt/state").read().strip()
def calls(): return len([l for l in open("/mnt/calls").read().split("\n") if l])
ARGV = [sys.executable, "-m", "arh", "deploy", "--profile", T.PROFILE, "--system", "--apply"]
def run(label, extra, mode="ok", sig=None, after=1.0, timeout=200):
    fake(mode); a = time.time()
    p = subprocess.Popen(ARGV + extra, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if sig:
        time.sleep(after); p.send_signal(sig)
    try: out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired: p.kill(); print(label, "does not return"); return
    try: d = json.loads(out)
    except ValueError: d = {}
    print("%-56s exit %-4s step %-9s | fake timer %-8s calls %d | %.0f s | report timer %s, timer_pre %s | stderr says timer: %s" % (
        label, p.returncode, d.get("failed_step"), state(), calls(), time.time() - a, (d.get("timer") or {}).get("ok"), (d.get("timer_pre") or {}).get("ok"), "timer" in err))
run("--skip-doctor (write fails)", ["--skip-doctor"])
run("pre-stop fails (disable exits 1)", ["--skip-doctor"], mode="fail")
run("SIGTERM during the pre-stop", ["--skip-doctor"], mode="slow", sig=signal.SIGTERM)
run("SIGINT during the preflight (doctor on)", [], mode="ok", sig=signal.SIGINT, after=0.6)
run("SIGTERM during the preflight (doctor on)", [], mode="ok", sig=signal.SIGTERM, after=0.6)
run("SIGHUP during the preflight (doctor on)", [], mode="ok", sig=signal.SIGHUP, after=0.6)
def nohup(): signal.signal(signal.SIGHUP, signal.SIG_IGN)
real_popen = subprocess.Popen
subprocess.Popen = lambda *a, **k: real_popen(*a, preexec_fn=nohup, **k)
run("SIGHUP during the preflight, started like nohup", [], mode="ok", sig=signal.SIGHUP, after=0.6)
subprocess.Popen = real_popen
