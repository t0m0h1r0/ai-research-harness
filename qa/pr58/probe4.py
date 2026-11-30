"""E: PR 58 — (a) a unit that fails to start, recovers, then fails again later: is the second failure reported?
(b) the unknown reason alternating each cycle: notifications per 24 h. (c) a role that is idle (no queue) right after a
handoff failure. usage: cwd = the PR tree."""
import json, sys, unittest
sys.path.insert(0, "."); sys.path.insert(0, "tests")
from arh import dispatch as dp
import test_dispatch as T

class P(T.SystemdLauncherTests):
    def notes(self, rep):
        return [n["problem"][:30] for n in rep["notifications"] if n.get("role") == "a"]
    def test_alternate(self):
        n = 0
        for k in range(288):
            if k % 2:
                open(self.paths.hold("a"), "w").write("{}")
            elif __import__("os").path.exists(self.paths.hold("a")):
                __import__("os").unlink(self.paths.hold("a"))
            rep = self.run_dispatch(T.reads(ok=False) if k % 2 == 0 else T.reads(T.it(1, "owner:a", "status:ready")), now=T.NOW + 300 * k)
            n += len(self.notes(rep))
        print("\n(b) the unknown reason alternating every cycle: %d notifications in 24 h" % n)
    def test_empty_queue_after_failure(self):
        for k in range(4):
            self.cycle(k)
        seen = []
        n = []
        for k in range(4, 60):                      # the work item disappears: nothing to launch, launch record stays
            rep = dp.dispatch(self.c, self.paths, "/cfg", T.reads(), T.NOW + 300 * k, launcher="systemd", no_lease=True,
                              run=T.systemctl({}, seen), proc_root=self.fake_proc)
            n += self.notes(rep)
        import os
        print("\n(c) queue empty after 3 failed starts: notifications %s | unknown file left: %s | launch record left: %s" % (
            n, os.path.exists(self.paths.unknown_count("a")), os.path.exists(self.paths.launch("a"))))
unittest.TextTestRunner(verbosity=0).run(unittest.TestSuite([P("test_alternate"), P("test_empty_queue_after_failure")]))
