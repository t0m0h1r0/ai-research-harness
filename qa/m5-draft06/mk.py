"""synthetic work directory: snapshot lists of the real size, reports with random hex, invented identifiers.
usage: mk.py WORKDIR ONE_ROLE_SNAPSHOT_LIST PLAN_ENTRIES_PER_REPORT"""
import json, random, sys
W = sys.argv[1]; r = random.Random(0); hx = lambda n: "".join(r.choice("0123456789abcdef") for _ in range(n))
one = open(sys.argv[2]).read().splitlines()
snap = [l.replace("/basilisk-cupy/a", "/basilisk-cupy/" + role) for role in "abcdefg" for l in one]
for n in ("p2-before", "p2-after"): open("%s/snap-%s.txt" % (W, n), "w").write("")
for n in ("t10-before", "t10-after", "t11-after"): open("%s/snap-%s.txt" % (W, n), "w").write("\n".join(snap) + "\n")
seed = {"machine": hx(32), "sid": "session_" + "01ABCDEFGHJKMNPQRSTVWXYZ", "trig": "trig_" + "01ABCDEFGHJKMNPQ", "mail": "someone" + "@" + "example.org", "root": "/ro" + "ot/x", "uuid": "-".join(["123e4567", "e89b", "12d3", "a456", "426614174000"])}
for n in ["doctor", "p3-dry", "p3-1", "p3-2", "p4", "p6", "p8-dry", "p8-live", "p8-queue"] + ["kick-%d" % i for i in range(1, 7)]:
    body = {"seed": seed, "plan": [{"path": "basilisk-cupy/%s/%d" % (r.choice("abcdefg"), i), "kind": "dir", "mode": "0o755", "state": "same"} for i in range(int(sys.argv[3]))], "heads": [hx(40) for _ in range(14)]}
    json.dump(body, open("%s/%s.json" % (W, n), "w"), indent=1)
json.dump({"stage": "m5-a", "observed": {"k%02d" % i: "v" for i in range(60)}}, open(W + "/result-a.json", "w"), indent=1)
open(W + "/raw.log", "w").write("== P0\n" * 50); open(W + "/raw-c.log", "w").write("== C\n" * 20)
open(W + "/obs-c.tsv", "w").write("".join("k%02d\tvalue-%d\n" % (i, i) for i in range(40)))
