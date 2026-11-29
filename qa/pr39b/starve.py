"""E (QA) of PR #39: a role's lock held with the shell form (as an operator's or another role's shell would), judge
cycles with the systemd launcher (systemctl faked: the unit's body is run in-process, as arh-role@ would). Uses the PR's
test environment. cwd = the PR's tree."""
import os, subprocess, sys, time
sys.path.insert(0, ".")
from tests.test_dispatch import Env, NOW, it, reads
from arh import dispatch as dp
class P(Env):
    def runTest(self): pass
def scenario(label, argv):
    e = P(); e.setUp(); lock = e.paths.lock("role-a")
    holder = subprocess.Popen([a.replace("LOCK", lock) for a in argv], start_new_session=True); time.sleep(0.8)
    starts, bodies = [], []
    def run(a, **k):
        class R: returncode = 0; stdout = ""
        if a[:2] == ["systemctl", "show"]: R.stdout = "inactive\n"
        elif a[:2] == ["systemctl", "start"]:
            starts.append(a); inv = "inv%d" % len(starts)
            dp.record_start(e.paths, "a", inv, now)
            rc = dp.role_body(e.c, "a", e.paths, "/cfg"); bodies.append(rc)
            dp.record_end(e.c, e.paths, "a", inv, [], rc, False, now)
        return R
    notes = []
    for i in range(0, 26 * 3600, 1800):                       # a cycle every 30 min for 26 h
        now = NOW + i
        rep = dp.dispatch(e.c, e.paths, "/cfg", reads(it(1, "owner:a", "status:ready")), now, launcher="systemd",
                          no_lease=True, run=run, proc_root=e.fake_proc)
        notes += [n for n in rep["notifications"] if n.get("role") == "a"]
    j = next(x for x in rep["judge"] if x["role"] == "a")
    print("%-34s unit started %2d times in 52 cycles (body exit %s), claude calls %d | last judge: %s | notices about a: %d"
          % (label, len(starts), sorted(set(bodies)) or "-", len(e.calls()), j["reason_kind"], len(notes)))
    os.killpg(holder.pid, 9); holder.wait(); e.doCleanups()
scenario("holder that stays (flock <lock> cmd)", ["flock", "LOCK", "sleep", "60"])
scenario("shell form (exec 9<; flock -n 9)", ["bash", "-c", "exec 9<LOCK; flock -n 9; sleep 60; true"])
