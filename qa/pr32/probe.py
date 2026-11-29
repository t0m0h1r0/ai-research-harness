"""E (QA) of PR #32 (7e110b7): what the record says versus what ran, and the abnormal end of the wrapper. Only the
'direct' launcher, temp dirs, harmless commands (this host's systemd is not touched). cwd = the PR's tree."""
import json, os, signal, subprocess, sys, tempfile, time
sys.path.insert(0, ".")
from arh import job as J
def git(r, *a): subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=1+t@users.noreply.github.com", *a], cwd=r, check=True, capture_output=True)
def wait(proc): proc.wait(timeout=60)
def alive(pid):
    try:
        return open("/proc/%d/stat" % pid).read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False
d = tempfile.mkdtemp(); st = J.State(os.path.join(d, "state")); src = os.path.join(d, "src"); os.makedirs(src); git(src, "init", "-q")
open(os.path.join(src, "calc.sh"), "w").write("echo version-ONE > result.txt\n"); open(os.path.join(src, ".gitignore"), "w").write("result.txt\n")
git(src, "add", "-A"); git(src, "commit", "-qm", "v1")
print("== 1. the source is edited while the job waits for the GPU (clean commit at submission)")
holder = J.run_job(st, ["sleep", "3"], d, "holder", gpu=True, launcher="direct")
time.sleep(0.5)
job = J.run_job(st, ["sh", "calc.sh"], src, "calc", gpu=True, gpu_wait=30, launcher="direct")
open(os.path.join(src, "calc.sh"), "w").write("echo version-TWO > result.txt\n")          # another session / the next task
wait(holder["_proc"]); wait(job["_proc"])
rec = J.read_json(st.rec(job["id"]))
print("record: end=%s dirty=%s | what actually ran: %s | a copy of the source kept: %s" % (
    rec["end_reason"], rec["dirty"], open(os.path.join(src, "result.txt")).read().strip(),
    any(f == "calc.sh" for _, _, fs in os.walk(st.d) for f in fs)))
print("== 2. the wrapper is killed (-9), the computation goes on")
pidfile = os.path.join(d, "child.pid")
a = J.run_job(st, ["sh", "-c", "echo $$ > %s; exec sleep 20" % pidfile], d, "long", gpu=True, launcher="direct")
for _ in range(100):
    if os.path.exists(pidfile) and open(pidfile).read().strip(): break
    time.sleep(0.05)
child = int(open(pidfile).read()); os.kill(a["_proc"].pid, signal.SIGKILL); a["_proc"].wait()
b = J.run_job(st, ["true"], d, "other", gpu=True, gpu_wait=0, launcher="direct"); wait(b["_proc"])
print("computation still alive: %s | a second GPU job: %s" % (alive(child), J.read_json(st.rec(b["id"]))["end_reason"]))
try:
    c = J.run_job(st, ["sh", "-c", "echo $$ > %s; exec sleep 20" % pidfile], d, "long", gpu=True, launcher="direct")
    time.sleep(0.5); print("the SAME job again: accepted (the first computation still alive: %s)" % alive(child)); c["_proc"].send_signal(signal.SIGTERM); wait(c["_proc"])
except J.JobError as e:
    print("the SAME job again: refused (%d)" % e.code)
os.kill(child, signal.SIGKILL)
print("== 3. a damaged record of a running job (direct launcher)")
x = J.run_job(st, ["sleep", "10"], d, "dmg", launcher="direct"); time.sleep(0.5)
open(st.rec(x["id"]), "w").write("{broken")
try:
    y = J.run_job(st, ["sleep", "10"], d, "dmg", launcher="direct"); print("same job while it runs: accepted"); y["_proc"].kill(); y["_proc"].wait()
except J.JobError as e:
    print("same job while it runs: refused (%d)" % e.code)
x["_proc"].send_signal(signal.SIGTERM); x["_proc"].wait()
