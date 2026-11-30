"""E: PR 79 — how often the content rule fires with NO change: two periods resampled from the 127 PRs of 11-28..29."""
import json, random, statistics, subprocess
prs = []
for r in ("t0m0h1r0/basilisk-cupy", "t0m0h1r0/ai-research-harness"):
    p = subprocess.run(["gh", "pr", "list", "-R", r, "--state", "merged", "--search", "merged:2026-11-28..2026-11-29", "--json", "additions,deletions,files", "--limit", "1000"], capture_output=True, text=True, check=True)
    prs += [(x["additions"] + x["deletions"], all(f["path"].startswith("docs/") or f["path"].endswith(".md") for f in x["files"])) for x in json.loads(p.stdout)]
rng = random.Random(1)
for n1, n2 in ((127, 127), (127, 40), (127, 15)):
    lines = share = either = 0
    for _ in range(20000):
        a, b = rng.choices(prs, k=n1), rng.choices(prs, k=n2)
        ratio = statistics.median(x[0] for x in b) / statistics.median(x[0] for x in a)
        l = ratio >= 1.25 or ratio <= 0.8
        s = abs(sum(x[1] for x in b) / n2 - sum(x[1] for x in a) / n1) >= 0.20
        lines += l; share += s; either += l or s
    print("baseline %d PRs, measure %3d: median-lines clause %.2f | documentation-share clause %.2f | either %.2f" % (n1, n2, lines / 20000, share / 20000, either / 20000))
