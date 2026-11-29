"""E (QA) of PR #39 (7a78651): lock_held() reads /proc/locks. Ways a role lock can be held, and what lock_held says
versus what a real flock attempt finds. Temp files only. cwd = the PR's tree."""
import os, subprocess, sys, tempfile, time
sys.path.insert(0, ".")
from arh import dispatch as dp
d = tempfile.mkdtemp(); p = os.path.join(d, "role-a"); open(p, "w").close()
def really_held():
    with dp.try_lock(p) as got:
        return not got
def case(label, argv):
    proc = subprocess.Popen(argv, start_new_session=True); time.sleep(0.8)
    print("%-66s lock_held=%-5s | a real attempt finds it held: %s" % (label, dp.lock_held(p), really_held()))
    os.killpg(proc.pid, 9); proc.wait()
    for _ in range(40):
        if not really_held(): break
        time.sleep(0.05)
case("held by a process that stays (python flock)", [sys.executable, "-c", "import fcntl,os,time;f=os.open(%r,os.O_RDONLY);fcntl.flock(f,fcntl.LOCK_EX);time.sleep(30)" % p])
case("flock(1) wrapping a command:  flock <lock> sleep", ["flock", p, "sleep", "30"])
case("the shell form:  exec 9<lock; flock -n 9; <long command>", ["bash", "-c", "exec 9<%s; flock -n 9; sleep 30; true" % p])
case("locked by a parent that exits, the child keeps the descriptor", [sys.executable, "-c",
     "import fcntl,os,time\nf=os.open(%r,os.O_RDONLY);fcntl.flock(f,fcntl.LOCK_EX)\nif os.fork():\n    os._exit(0)\ntime.sleep(30)" % p])
print("pid namespace of this probe is the initial one:", os.readlink("/proc/self/ns/pid") == "pid:[4026531836]")
