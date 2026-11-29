"""E (QA) of PR #10 (2e7f69b): one change at a time to the committed profile: delete each key, or put a value of
another type / an edge value at each position. Reports (a) validate() raising something other than returning errors,
(b) changes that are accepted. cwd = the PR's tree."""
import copy, sys, tomllib, collections
sys.path.insert(0, ".")
from arh import config as C
base = tomllib.load(open("profiles/basilisk-cupy/project.toml", "rb"))
assert C.validate(base) == []
def paths(d, p=()):
    if isinstance(d, dict):
        for k, v in d.items():
            yield p + (k,); yield from paths(v, p + (k,))
    elif isinstance(d, list):
        for i, v in enumerate(d):
            yield p + (i,); yield from paths(v, p + (i,))
VALUES = [("int 0", 0), ("int -1", -1), ("bool", True), ("float", 1.5), ("empty str", ""), ("str", "x"), ("empty list", []),
          ("list of int", [1]), ("list of table", [{}]), ("list of list", [[1]]), ("empty table", {}), ("table", {"x": 1})]
def name(p): return ".".join("<role>" if i == 1 and p[0] == "roles" else str(x) if not isinstance(x, int) else "[i]" for i, x in enumerate(p))
crash, accepted, n = collections.defaultdict(set), collections.defaultdict(set), 0
for p in paths(base):
    for label, val in VALUES + [("DELETED", None)]:
        d = copy.deepcopy(base); t = d
        for k in p[:-1]: t = t[k]
        if label == "DELETED": del t[p[-1]]
        else:
            if type(t[p[-1]]) is type(val) and t[p[-1]] == val: continue
            t[p[-1]] = copy.deepcopy(val)
        n += 1
        try: errs = C.validate(d)
        except Exception as e: crash[(name(p), type(e).__name__)].add(label); continue
        if not errs: accepted[name(p)].add(label)
print("changes tried:", n)
print("== validate() raised (not a ConfigError list):", len(crash))
for k, v in sorted(crash.items()): print("  %-34s %-16s by: %s" % (k[0], k[1], ", ".join(sorted(v))))
print("== accepted changes:", len(accepted))
for k, v in sorted(accepted.items()): print("  %-34s %s" % (k, ", ".join(sorted(v))))
