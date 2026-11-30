"""E: PR 60 (79fe2b9) — random queue gaps over 7 days with a unit that never starts: is it always reported within
a few hours of work being present?"""
import json, os, random, sys, unittest
sys.path.insert(0, "."); sys.path.insert(0, "tests")
from arh import dispatch as dp
import test_dispatch as T
class P(T.SystemdLauncherTests):
    def test_random(self):
        for p_empty, run_len in ((0.5, 1), (0.3, 2), (0.8, 1), (0.5, 15)):
            for q in (self.paths.launch("a"), self.paths.unknown_count("a")):
                if os.path.exists(q): os.unlink(q)
            rng = random.Random(int(p_empty * 10) + run_len); seen = []; first = None; notes = 0; k = 0; empty = False
            while k < 288 * 2:
                if k % run_len == 0: empty = rng.random() < p_empty
                rd = T.reads() if empty else T.reads(T.it(1, "owner:a", "status:ready"))
                rep = dp.dispatch(self.c, self.paths, "/cfg", rd, T.NOW + 300 * k, launcher="systemd", no_lease=True,
                                  run=T.systemctl({}, seen), proc_root=self.fake_proc)
                n = sum("開始の記録が書かれない" in x["problem"] for x in rep["notifications"])
                notes += n
                if n and first is None: first = k
                k += 1
            print("\nempty with probability %.1f in blocks of %2d cycles, 48 h: starts %3d, handoff notes %d, first at cycle %s" % (
                p_empty, run_len, sum(c[1] == "start" for c in seen), notes, first))
unittest.TextTestRunner(verbosity=0).run(P("test_random"))
