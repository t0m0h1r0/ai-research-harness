"""E: PR 55 — T-22's counts in segment B (6 cycles, 5 min), a unit that never writes its start record."""
import sys, unittest
sys.path.insert(0, "."); sys.path.insert(0, "tests")
import test_dispatch as T
class P(T.SystemdLauncherTests):
    def test_six(self):
        for k in range(6):
            rep, s = self.cycle(k)
            print("cycle %d: start %d, notes %s" % (k + 1, len(s), [n["problem"][:24] for n in rep["notifications"] if n.get("role") == "a"]))
unittest.TextTestRunner(verbosity=0).run(P("test_six"))
