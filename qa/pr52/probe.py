"""E: PR 50 — the record of stopped jobs under cases the tests do not make. 'direct' launcher, temp dirs, a fake
systemctl on PATH (is-system-running only). usage: cwd = the PR tree."""
import os, signal, subprocess, sys, tempfile, time
sys.path.insert(0, ".")
from arh import job as J
os.environ[J.DIRECT_ENV] = "1"
t = tempfile.mkdtemp(); fake = t + "/fake"; os.makedirs(fake + "/bin")
open(fake + "/bin/systemctl", "w").write('#!/bin/sh\n[ -f "$ARH_FAKE/slow" ] && sleep 2\ncat "$ARH_FAKE/state"\nexit 1\n'); os.chmod(fake + "/bin/systemctl", 0o755)
def state(s): open(fake + "/state", "w").write(s + "\n")
state("running"); os.environ.update(ARH_FAKE=fake, PATH=fake + "/bin:" + os.environ["PATH"])
cwd = t + "/w"; os.makedirs(cwd); st = J.State(t + "/state", "a"); os.makedirs(t + "/state/locks"); open(st.gpu_lock(), "w").close()
def start(label, code, **kw):
    return J.run_job(st, [sys.executable, "-c", code], cwd, label=label, launcher="direct", snapshot=False, **kw)
def wait(jid, phase, n=100):
    for _ in range(n):
        r = J.read_json(st.rec(jid)) or {}
        if r.get("phase") == phase:
            return r
        time.sleep(0.05)
    raise SystemExit("no " + phase)
def show(label, jid):
    r = J.read_json(st.rec(jid))
    print("%-78s status=%s end_reason(read)=%s stop mark=%s" % (label, r["status"], J.end_reason_of(r, st), os.path.isfile(st.stop_mark(jid))))
IGN = "import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(30)"
# A: a person stops a job that does not end on SIGTERM; systemd then kills the whole unit (TimeoutStopSec)
a = start("ignore", IGN); r = wait(a["id"], "running"); time.sleep(0.3)
kids = [int(p) for p in open("/proc/%d/task/%d/children" % (r["pid"], r["pid"])).read().split()]
J.stop(st, pid=r["pid"]); time.sleep(0.5)
for p in kids + [r["pid"]]:
    os.kill(p, signal.SIGKILL)
a["_proc"].wait(10)
show("A: arh job stop, child ignores SIGTERM, then SIGKILL of wrapper and child", a["id"])
# B: SIGTERM twice while waiting for the GPU (the second one while the state is being queried)
hold = start("hold", "import time; time.sleep(30)", gpu=True); wait(hold["id"], "running")
for label, name in (("one SIGTERM", "gpu1"), ("two SIGTERMs", "gpu2")):
    b = start(name, "pass", gpu=True, gpu_wait=60); rb = wait(b["id"], "waiting-gpu"); time.sleep(0.4)
    open(fake + "/slow", "w").close()
    J.stop(st, pid=rb["pid"])
    if name == "gpu2":
        time.sleep(0.7); os.kill(rb["pid"], signal.SIGTERM)
    b["_proc"].wait(20); os.unlink(fake + "/slow")
    show("B: arh job stop while waiting for the GPU, " + label, b["id"])
os.kill(J.read_json(st.rec(hold["id"]))["pid"], signal.SIGTERM); hold["_proc"].wait(10)
# C: SIGTERM twice while running (child saves for a while, then exits 0)
c = start("save", "import signal,sys,time\ndef h(*a):\n time.sleep(1.5); sys.exit(0)\nsignal.signal(signal.SIGTERM, h)\ntime.sleep(30)")
rc = wait(c["id"], "running"); time.sleep(0.4); state("stopping")
os.kill(rc["pid"], signal.SIGTERM); time.sleep(0.2); os.kill(rc["pid"], signal.SIGTERM); c["_proc"].wait(20); state("running")
show("C: two SIGTERMs while running, system stopping, child saves and exits 0", c["id"])
# D: the whole unit signalled at once (KillMode=control-group): child and wrapper get SIGTERM, the child first
d = start("group", "import time; time.sleep(30)"); rd = wait(d["id"], "running"); time.sleep(0.3); state("stopping")
kid = int(open("/proc/%d/task/%d/children" % (rd["pid"], rd["pid"])).read().split()[0])
os.kill(kid, signal.SIGTERM); os.kill(rd["pid"], signal.SIGTERM); d["_proc"].wait(20); state("running")
show("D: child then wrapper SIGTERM, system stopping", d["id"])
