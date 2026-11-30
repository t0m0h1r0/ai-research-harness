"""E: PR 71 5563954 — run the tool on the same transcripts, compare totals with the committed baseline and with E's own
count; look into two estimates. Aggregates only. usage: cwd = PR tree; argv: projects dir."""
import collections, glob, json, os, re, sys
sys.path.insert(0, ".")
from arh import usage as U
D = sys.argv[1]; DAYS = ("2026-11-28", "2026-11-29")
base = json.load(open("docs/usage/baseline-20261128-29.json"))
mine = U.summarize(D, [], "2026-11-28", "2026-11-29")
def tot(doc):
    t = collections.Counter()
    for r in doc["roles"].values():
        for v in r.values():
            for k, x in v.items():
                if isinstance(x, int) and k not in ("context_tokens_per_response",): t[k] += x
    return t
a, b = tot(base), tot(mine)
keys = ["responses", "tool_calls", "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "thinking_tokens", "limit_stops", "sub_responses", "sub_tool_calls", "sub_cache_write_tokens", "est_repeated_issue_reads"] + sorted(k for k in a if k.startswith("est_turns"))
for k in keys:
    print("  %-30s baseline %-12s re-run %-12s %s" % (k, a.get(k), b.get(k), "" if a.get(k) == b.get(k) else "DIFFERS"))
print("unreadable", base.get("unreadable_lines"), mine.get("unreadable_lines"))
sched = collections.Counter(); old_api = re.compile(r"\bgh\s+api\s+\S*?/(?:issues|pulls)/(\d+)"); api = collections.Counter()
for f in glob.glob(os.path.join(D, "*.jsonl")):
    for ln in open(f, encoding="utf-8", errors="replace"):
        o = json.loads(ln); m = o.get("message") or {}
        if (o.get("timestamp") or "")[:10] not in DAYS: continue
        c = m.get("content")
        if o.get("type") == "user":
            text = c if isinstance(c, str) else " ".join(str(x.get("text", "")) for x in c or [] if isinstance(x, dict) and x.get("type") == "text")
            if text.strip() and U._origin(text, bool(o.get("isMeta"))) == "scheduled":
                head = text.lstrip()[:200]
                words = sorted(set(U.SCHEDULED.findall(head)))
                sched["matched only 'reminder'" if words == ["reminder"] else "matched 定期/サイクル/巡回/scheduled"] += 1
                if head.startswith("<system-reminder"): sched["starts with <system-reminder"] += 1
        elif o.get("type") == "assistant":
            for x in c or []:
                if isinstance(x, dict) and x.get("type") == "tool_use" and x.get("name") == "Bash":
                    cmd = str((x.get("input") or {}).get("command", ""))
                    for mm in old_api.finditer(cmd):
                        s = cmd[mm.start():].split("\n")[0]
                        var = bool(re.search(r"repos/[\"']?\$", s[:mm.end() - mm.start()]))
                        api["gh api with a variable repository" if var else "gh api with a literal repository"] += 1
print("scheduled turns:", dict(sched)); print("issue/pr 'gh api' calls in the window:", dict(api))
for c in ("gh api repos/$R/issues/5/comments", "gh api \"repos/$H/pulls/5\"", "gh api repos/{owner}/{repo}/issues/5", "for n in 1 2; do gh pr view $n; done"):
    print("   counted by the tool?", repr(c), U._issue_reads(c))
