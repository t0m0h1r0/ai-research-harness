import sys; sys.path.insert(0, ".")
from arh import prmix as P
def mk(n, repos=("a", "b"), since="2026-12-03", until="2026-12-05", kk=None):
    return {"doc": 0, "kind_known": n if kk is None else kk, "count": n, "lines": [100] * n, "repos": list(repos), "since": since, "until": until}
base = mk(127, since="2026-11-28", until="2026-11-29")
for label, t in (("0 PRs", mk(0)), ("9 PRs", mk(9)), ("10 PRs", mk(10)), ("other repos", mk(40, repos=("a",))), ("overlap", mk(40, since="2026-11-29")),
                 ("trial before the baseline", mk(40, since="2026-11-01", until="2026-11-02")), ("same repos, other order", mk(40, repos=("b", "a")))):
    try: r = P.compare(base, t); print("  %-28s compared, downgrade %s" % (label, r["downgrade"]))
    except P.MixError as e: print("  %-28s refused" % label)
