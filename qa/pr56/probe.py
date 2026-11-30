"""E: PR 51 — 24 h of dispatch cycles with a unit that never writes its start record (systemctl mocked): how many
starts, notifications; and the delayed start whose reason expires. usage: cwd = the PR tree."""
import json, sys, unittest
sys.path.insert(0, "."); sys.path.insert(0, "tests")
from arh import dispatch as dp
import test_dispatch as T

class P(T.SystemdLauncherTests):
    def test_day(self):
        starts = notes = 0; first = None
        for k in range(288):                                   # 24 h at 5 min
            rep, s = self.cycle(k)
            starts += len(s)
            n = [x for x in rep["notifications"] if x.get("role") == "a"]
            notes += len(n)
        print("\n24 h, unit never starts: systemctl start %d times, notifications for the role %d" % (starts, notes))
    def test_same_second(self):
        rep, s = self.cycle(0)
        dp.record_start(self.paths, "a", "0123abcd", T.NOW + 0.4, dp.pending_ttl(self.c))
        st, sess = dp.build_state(self.paths, ["a"], now=T.NOW + 1) if "now" in dp.build_state.__code__.co_varnames else (None, None)
        with open(self.paths.role_record("a")) as f:
            rec = json.load(f)
        print("\nstart in the same second as the request: confirmed = %s" % dp.handoff_confirmed(rec, T.NOW))
    def test_delayed_start(self):
        rep, s = self.cycle(0)
        dp.record_start(self.paths, "a", "0123abcd", T.NOW + 1200, dp.pending_ttl(self.c))   # ExecStartPre 20 min later
        with open(self.paths.role_record("a")) as f:
            rec = json.load(f)
        print("\nunit starts 20 min after the request: reason=%r signature=%r (the request's work is lost from the record)" % (rec["reason"], rec["signature"]))

s = unittest.TestSuite([P(n) for n in ("test_day", "test_same_second", "test_delayed_start")])
r = unittest.TextTestRunner(verbosity=0).run(s)
