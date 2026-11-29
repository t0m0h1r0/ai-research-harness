"""E (QA) of PR #39 (7a78651): the way back from 'lock busy', the operator command, and lost records. cwd = the PR's tree."""
import os, shutil, subprocess, sys
sys.path.insert(0, ".")
from tests.test_dispatch import Env, NOW, it, reads
from arh import dispatch as dp
class P(Env):
    def runTest(self): pass
def three(e):
    for k in range(dp.BUSY_REPORT_AFTER):
        dp.record_start(e.paths, "a", "i%d" % k, NOW); dp.record_end(e.c, e.paths, "a", "i%d" % k, [], dp.LOCK_BUSY, False, NOW)
def judge(e, t):
    st, s = dp.build_state(e.paths, ["a"], now=t); return s["a"]["state"]
e = P(); e.setUp(); three(e)
print("free lock: 59 min later %s | 61 min later %s" % (judge(e, NOW + 3540), judge(e, NOW + 3660)))
sh = subprocess.Popen(["bash", "-c", "exec 9<%s; flock -n 9; sleep 30; true" % e.paths.lock("role-a")], start_new_session=True)
import time; time.sleep(0.8)
print("61 min later but the lock is held (shell form): %s" % judge(e, NOW + 3660)); os.killpg(sh.pid, 9); sh.wait(); time.sleep(0.5)
print("clear-busy: %s -> judge %s" % (dp.record_clear_busy(e.paths, "a"), judge(e, NOW)))
three(e); r = e.record("a"); r["busy_at"] = "garbage"; dp.write_json(e.paths.role_record("a"), r, mode=0o644)
print("unreadable busy_at: %s even a day later" % judge(e, NOW + 86400))
