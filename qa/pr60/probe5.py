"""E: PR 60 — the queue empties for one cycle and fills again while the unit still never starts (an item relabelled
back and forth); and old-format unknown files. usage: cwd = the PR tree."""
import json, os, sys, unittest
sys.path.insert(0, "."); sys.path.insert(0, "tests")
from arh import dispatch as dp
import test_dispatch as T
class P(T.SystemdLauncherTests):
    def test_flap_queue(self):
        EVERY = int(os.environ.get('EVERY', '3'))
        starts = notes = 0; unk = []
        seen = []
        for k in range(288):
            rd = T.reads() if k % EVERY == EVERY - 1 else T.reads(T.it(1, "owner:a", "status:ready"))   # empty every 4th cycle
            rep = dp.dispatch(self.c, self.paths, "/cfg", rd, T.NOW + 300 * k, launcher="systemd", no_lease=True,
                              run=T.systemctl({}, seen), proc_root=self.fake_proc)
            notes += sum(n.get("role") == "a" for n in rep["notifications"])
        starts = sum(c[1] == "start" for c in seen)
        print("\nqueue empty every %d cycle, unit never starts, 24 h: systemctl start %d, notifications %d, launch record %s" % (
            EVERY, starts, notes, os.path.exists(self.paths.launch("a"))))
    def test_old_formats(self):
        for old in (2, {"n": 5, "reported": T.NOW - 60, "kind": "unread"}):
            dp.write_json(self.paths.unknown_count("a"), old)
            rep = self.run_dispatch(T.reads(ok=False))
            print("\nold file %r: notes %s | now %s" % (old, [n["problem"] for n in rep["notifications"] if n["role"] == "a"],
                  open(self.paths.unknown_count("a")).read().replace("\n", " ")))
unittest.TextTestRunner(verbosity=0).run(unittest.TestSuite([P("test_flap_queue"), P("test_old_formats")]))
