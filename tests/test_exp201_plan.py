"""tools/exp201/plan.py（#201 の本の組）の試験。"""
import collections
import hashlib
import importlib.util
import io
import json
import os
import shutil
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("exp201_plan", os.path.join(HERE, "..", "tools", "exp201", "plan.py"))
PL = importlib.util.module_from_spec(spec)
spec.loader.exec_module(PL)


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="arh-exp201-plan-")
        self.addCleanup(shutil.rmtree, self.d, True)
        self.out = os.path.join(self.d, "priv")

    def main(self, *args, seed=12345):
        o = io.StringIO()
        return PL.main(list(args), out=o, seed_source=lambda: seed), o.getvalue()

    def test_stage1_twelve_runs_blind_and_private(self):
        code, out = self.main("make", "--stage", "1", "--out", self.out)
        self.assertEqual(code, 0, out)
        with open(os.path.join(self.out, "stage1.json")) as f:
            plan = json.load(f)
        runs = plan["runs"]
        self.assertEqual(len(runs), 12)
        self.assertEqual(collections.Counter((r["arm"], r["task"]) for r in runs),
                         collections.Counter({(a, t): 2 for a in "AB" for t in ("S1", "S2", "L1")}))
        self.assertEqual(len({r["name"] for r in runs}), 12)
        self.assertTrue(all(r["name"].startswith("r") and len(r["name"]) == 9 for r in runs))
        self.assertEqual([r["order"] for r in runs], list(range(1, 13)))
        self.assertEqual(plan["seed"], 12345)
        self.assertEqual(os.stat(os.path.join(self.out, "stage1.json")).st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(self.out).st_mode & 0o777, 0o700)
        for r in runs:                                                       # 載せる物に腕を出さない
            self.assertIn(f"| {r['order']} | {r['name']} | {r['task']} |", out)
        self.assertNotIn("| A |", out)
        self.assertNotIn("| B |", out)
        with open(os.path.join(self.out, "stage1.json"), "rb") as f:
            self.assertIn(hashlib.sha256(f.read()).hexdigest(), out)

    def test_order_is_shuffled_by_seed_and_not_remade(self):
        _, a = self.main("make", "--stage", "1", "--out", self.out, seed=1)
        code, out = self.main("make", "--stage", "1", "--out", self.out, seed=2)
        self.assertEqual(code, 1)
        self.assertIn("作り直さない", out)
        _, b = self.main("show", "--stage", "1", "--out", self.out)
        self.assertEqual([ln for ln in a.splitlines() if ln.startswith("| ")], [ln for ln in b.splitlines() if ln.startswith("| ")])
        p1, p2 = PL.make(1, ("S1", "S2", "L1"), 1), PL.make(1, ("S1", "S2", "L1"), 2)
        self.assertNotEqual([r["name"] for r in p1["runs"]], [r["name"] for r in p2["runs"]])
        self.assertEqual(PL.make(1, ("S1", "S2", "L1"), 1), p1)                 # 同じ種なら同じ組（種で再現できる）
        arms = [r["arm"] for r in p1["runs"]]
        self.assertNotEqual(arms, sorted(arms))                                  # 腕の順に並ばない

    def test_stage2_needs_tasks(self):
        code, out = self.main("make", "--stage", "2", "--out", self.out)
        self.assertEqual(code, 1)
        self.assertIn("--tasks", out)
        code, out = self.main("make", "--stage", "2", "--out", self.out, "--tasks", "S3,L1,L2")
        self.assertEqual(code, 0, out)

    def test_stage3_four_arms_of_issue_65(self):
        self.assertEqual(self.main("make", "--stage", "3", "--out", self.out)[0], 1)
        code, out = self.main("make", "--stage", "3", "--out", self.out, "--tasks", "c1,c2")
        self.assertEqual(code, 0, out)
        with open(os.path.join(self.out, "stage3.json")) as f:
            runs = json.load(f)["runs"]
        self.assertEqual(collections.Counter((r["arm"], r["task"]) for r in runs),
                         collections.Counter({(a, t): 2 for a in ("P", "V", "V7", "V6") for t in ("c1", "c2")}))
        self.assertNotIn("V7", out)
        self.assertNotIn("| P |", out)

    def test_skip_leaves_out_only_the_named_pair(self):
        for bad in ("c9:V", "c1:A", "c1"):
            self.assertEqual(self.main("make", "--stage", "3", "--out", self.out, "--tasks", "c1,c2", "--skip", bad)[0], 1)
        self.assertFalse(os.path.exists(self.out))
        code, out = self.main("make", "--stage", "3", "--out", self.out, "--tasks", "c1,c2", "--skip", "c1:V")
        self.assertEqual(code, 0, out)
        with open(os.path.join(self.out, "stage3.json")) as f:
            got = collections.Counter((r["arm"], r["task"]) for r in json.load(f)["runs"])
        self.assertEqual(got, collections.Counter({(a, t): 2 for a in ("P", "V", "V7", "V6") for t in ("c1", "c2")
                                                   if (a, t) != ("V", "c1")}))


if __name__ == "__main__":
    unittest.main()
