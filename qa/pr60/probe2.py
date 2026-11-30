import sys, unittest, collections
sys.path.insert(0, "."); sys.path.insert(0, "tests")
import test_dispatch as T
class P(T.SystemdLauncherTests):
    def test_day(self):
        kinds = collections.Counter(); written = 0
        for k in range(288):
            rep, s = self.cycle(k)
            for x in rep["notifications"]:
                if x.get("role") == "a":
                    kinds[x.get("problem", "?")[:70]] += 1
        print("\nby text:", dict(kinds))
        try:
            lines = open(self.paths.notifications()).read().splitlines()
            print("lines appended to notifications.jsonl for role a:", sum('"a"' in l for l in lines), "of", len(lines))
        except FileNotFoundError:
            print("no notifications.jsonl")
unittest.TextTestRunner(verbosity=0).run(P("test_day"))
