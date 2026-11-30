"""E: PR 79 v0.6 — pr-mix: the two tests against scipy, the count of the first baseline, and what compare accepts."""
import json, random, subprocess, sys
sys.path.insert(0, ".")
from arh import prmix as P
from scipy import stats
rng = random.Random(1); dm = df = 0.0
for i in range(3000):
    n1, n2 = rng.randint(3, 150), rng.randint(3, 150)
    x = [int(2 ** rng.uniform(0, 12)) for _ in range(n1)]; y = [int(2 ** rng.uniform(0, 11)) for _ in range(n2)]
    ref = stats.mannwhitneyu(x, y, alternative="greater", method="asymptotic", use_continuity=True).pvalue
    dm = max(dm, abs(P.mann_whitney_less(x, y) - ref))
    a, c = rng.randint(0, n1), rng.randint(0, n2)
    ref = stats.fisher_exact([[a, n1 - a], [c, n2 - c]], alternative="less").pvalue
    df = max(df, abs(P.fisher_greater(a, n1 - a, c, n2 - c) - ref))
print("max |difference| from scipy: Mann-Whitney %.2e, Fisher %.2e" % (dm, df))
prs = [p for s in ("t0m0h1r0/basilisk-cupy", "t0m0h1r0/ai-research-harness") for p in P.fetch(s, "2026-11-28", "2026-11-29")]
b = P.summarize(prs); print("first baseline: count %d, doc %d (%.0f%%), median %s, unknown %d" % (b["count"], b["doc"], 100 * b["doc_share"], b["median_lines"], b["kind_unknown"]))
base = dict(b, since="2026-11-28", until="2026-11-29", repos=["a", "b"])
empty = dict(P.summarize([]), repos=["a"])
print("trial with 0 PRs        ->", P.compare(base, empty))
other = dict(P.summarize([p for p in prs if p["repo"].endswith("harness")]), repos=["t0m0h1r0/ai-research-harness"])
print("trial from other repos  ->", {k: v for k, v in P.compare(base, other).items() if k != "why"}, "(no check of repos / periods)")
