"""E (QA) of PR #39 (a08c0b6): after three 'lock busy' (75) exits the role is unknown. What brings it back once nothing
holds the lock? cwd = the PR's tree."""
import sys
sys.path.insert(0, ".")
from tests.test_dispatch import Env, NOW, it, reads
from arh import dispatch as dp
class P(Env):
    def runTest(self): pass
e = P(); e.setUp()
for k in range(dp.BUSY_REPORT_AFTER):
    dp.record_start(e.paths, "a", "i%d" % k, NOW); dp.record_end(e.c, e.paths, "a", "i%d" % k, [], dp.LOCK_BUSY, False, NOW)
notes = 0
for i in range(1, 289):                                   # a cycle every 5 min for 24 h, nothing holds the lock
    rep = e.run_dispatch(reads(it(1, "owner:a", "status:ready")), now=NOW + i * 300)
    notes += sum(n.get("role") == "a" for n in rep["notifications"])
j = next(x for x in rep["judge"] if x["role"] == "a")
print("lock free for 24 h: lock_held=%s | launched %d times | judge %s | busy_count still %s | notices about a: %d" % (
    dp.lock_held(e.paths.lock("role-a")), len(e.calls()), j["reason_kind"], e.record("a").get("busy_count"), notes))
