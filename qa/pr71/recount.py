"""E: PR 71 — independent recount of the local transcripts (aggregates only; no ids, paths or text are printed).
usage: recount.py <projects dir of one working directory>   days 2026-11-28 and 29 (UTC)"""
import collections, glob, json, os, sys
D = sys.argv[1]; DAYS = ("2026-11-28", "2026-11-29")
KEYS = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
files = glob.glob(os.path.join(glob.escape(D), "**", "*.jsonl"), recursive=True)
top = {f for f in files if os.path.dirname(f) == D}
lines = collections.defaultdict(list)      # id -> [(file, day, usage, stop_reason, model)]
tools = {}; bad = 0
for f in files:
    for ln in open(f, encoding="utf-8", errors="replace"):
        try: o = json.loads(ln)
        except ValueError: bad += 1; continue
        if o.get("type") != "assistant" or o.get("isApiErrorMessage"): continue
        m = o.get("message") or {}
        if m.get("model") == "<synthetic>": continue
        mid = m.get("id") or o.get("requestId")
        day = (o.get("timestamp") or "")[:10]
        if not mid: continue
        u = m.get("usage") or {}
        lines[mid].append((f, day, u, bool(o.get("isSidechain"))))
        for b in m.get("content") or []:
            if isinstance(b, dict) and b.get("type") == "tool_use": tools.setdefault(b.get("id"), (day, f))
think = lambda u: int((u.get("output_tokens_details") or {}).get("thinking_tokens") or 0)
def total(sel, pick):
    t = collections.Counter()
    for mid, L in lines.items():
        S = [x for x in L if sel(x)]
        if not S or S[0][1] not in DAYS: continue
        t["responses"] += 1
        for k in KEYS: t[k] += pick(S, lambda u, k=k: int(u.get(k) or 0))
        t["thinking"] += pick(S, think)
    t["tool_calls"] = sum(1 for d, f in tools.values() if d in DAYS and sel((f, d, {}, False)))
    return t
mx = lambda S, g: max(g(x[2]) for x in S)
first = lambda S, g: g(S[0][2])
print("files: top-level %d, nested %d; unreadable lines %d" % (len(top), len(files) - len(top), bad))
for name, sel, pick in (("top-level files, first line (+ max output)", lambda x: x[0] in top, first),
                        ("top-level files, max over the id's lines", lambda x: x[0] in top, mx),
                        ("all files (with nested), max", lambda x: True, mx),
                        ("nested files only, max", lambda x: x[0] not in top, mx)):
    print("%-46s %s" % (name, dict(total(sel, pick))))
differ = collections.Counter(); multi = 0
for mid, L in lines.items():
    if L[0][1] not in DAYS: continue
    for k in KEYS:
        if len({int(x[2].get(k) or 0) for x in L}) > 1: differ[k] += 1
    if len({think(x[2]) for x in L}) > 1: differ["thinking"] += 1
    if len({x[0] for x in L}) > 1: multi += 1
print("ids whose lines disagree:", dict(differ), "| ids present in more than one file:", multi)
