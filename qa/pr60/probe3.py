"""E: PR 56 — (1) a stale request that never started, then a start by hand: is the queued work marked as handled?
(2) the unknown reason changes while unknown continues. (3) the clock steps back. usage: cwd = the PR tree."""
import json, sys, unittest
sys.path.insert(0, "."); sys.path.insert(0, "tests")
from arh import dispatch as dp
import test_dispatch as T

class P(T.SystemdLauncherTests):
    def test_stale_then_manual(self):
        rd = lambda: T.reads(T.it(1, "owner:a", "status:ready"))
        self.cycle(0)                                                      # requested; the unit never started
        t = T.NOW + 86400                                                  # next day: an operator starts it by hand
        dp.record_start(self.paths, "a", "ab", t, dp.pending_ttl(self.c))
        rec = dp.read_record(self.paths, "a")[1]
        print("\n(1) manual start a day later takes signature %r (the day-old request), reason %r, pending_stale %s" % (rec["signature"], rec["reason"], rec["pending_stale"]))
        dp.write_json(self.paths.role_record("a"), {"status": "ended", "started_at": rec["started_at"], "reason": rec["reason"],
            "last_run": {"ended_at": dp.iso(t + 60), "end_reason": "completed", "signature": rec["signature"],
                         "consecutive_failures": 0, "consecutive_rate_limits": 0, "jobs_done_since": []}})
        rep, starts = self.cycle(288 + 1)
        print("    the same queue after that manual run: launched again = %s" % bool(starts))

    def test_reason_change(self):
        n = []
        for k in range(6):
            rep = self.run_dispatch(T.reads(ok=False), now=T.NOW + 300 * k)
            n += [x["problem"] for x in rep["notifications"] if x["role"] == "a"]
        open(self.paths.hold("a"), "w").write("{}")                       # now held (model mismatch), still unknown
        for k in range(6, 20):
            rep = self.run_dispatch(T.reads(it) if False else T.reads(T.it(1, "owner:a", "status:ready")), now=T.NOW + 300 * k)
            n += [x["problem"] for x in rep["notifications"] if x["role"] == "a"]
        print("\n(2) unknown for another reason from cycle 6 on (a hold): notifications over 20 cycles: %s" % n)

unittest.TextTestRunner(verbosity=0).run(unittest.TestSuite([P("test_stale_then_manual"), P("test_reason_change")]))
