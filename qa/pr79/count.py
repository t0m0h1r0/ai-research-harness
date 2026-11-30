"""E: PR 79 — the documented counting command (gh pr list, merged:2026-11-28..2026-11-29) for the two public repos,
with its default limit and with a large one. Aggregates only."""
import json, subprocess, statistics
def get(repo, extra):
    p = subprocess.run(["gh", "pr", "list", "-R", repo, "--state", "merged", "--search", "merged:2026-11-28..2026-11-29",
                        "--json", "number,additions,deletions,files"] + extra, capture_output=True, text=True, check=True)
    return json.loads(p.stdout)
for label, extra in (("as documented (default limit)", []), ("--limit 1000", ["--limit", "1000"])):
    prs = [x for r in ("t0m0h1r0/basilisk-cupy", "t0m0h1r0/ai-research-harness") for x in get(r, extra)]
    doc = sum(1 for x in prs if x["files"] and all(f["path"].startswith("docs/") or f["path"].endswith(".md") for f in x["files"]))
    trunc = sum(1 for x in prs if len(x["files"]) >= 100)
    print("%-32s PRs %d | documentation PRs %d (%.0f%%) | median lines %s | PRs with 100+ files in the list %d" % (
        label, len(prs), doc, 100 * doc / len(prs), statistics.median(x["additions"] + x["deletions"] for x in prs), trunc))
