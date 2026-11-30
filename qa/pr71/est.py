"""E: PR 71 — independent checks of the stop count and of two estimates (aggregates only; ids, paths and texts are
not printed; the limit notices' text is printed with every digit replaced)."""
import collections, glob, json, os, re, sys
sys.path.insert(0, sys.argv[2])
from arh import usage as U
D = sys.argv[1]; DAYS = ("2026-11-28", "2026-11-29")
episodes = notices = by_text = 0; shapes = collections.Counter(); merged_apart = 0
issue = collections.Counter(); meta_turns = collections.Counter(); queued = collections.Counter()
for f in glob.glob(os.path.join(glob.escape(D), "*.jsonl")):
    opened = False; seen = {}
    for ln in open(f, encoding="utf-8", errors="replace"):
        o = json.loads(ln); t = o.get("type"); ts = o.get("timestamp"); d = (ts or "")[:10]
        m = o.get("message") or {}
        if t == "assistant" and o.get("isApiErrorMessage") and o.get("error") == "rate_limit":
            if d in DAYS:
                notices += 1
                txt = " ".join(str(b.get("text", "")) for b in m.get("content", []) if isinstance(b, dict))
                k = re.sub(r"\s+", " ", txt)[-40:]
                shapes[re.sub(r"\d", "N", txt)[:90]] += 1
                if k not in seen: seen[k] = U._ts(ts)
                elif U._ts(ts) - seen[k] > 12 * 3600: merged_apart += 1
                if not opened: episodes += 1
            opened = True
        elif t == "assistant" and m.get("model") != "<synthetic>":
            opened = False
            if d in DAYS:
                for b in m.get("content") or []:
                    if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") == "Bash":
                        c = str((b.get("input") or {}).get("command", ""))
                        for mm in list(U.ISSUE_VIEW.finditer(c)) + list(U.API_ISSUE.finditer(c)):
                            s = c[mm.start():].split("\n")[0].split("|")[0].split(";")[0]
                            write = bool(re.search(r"-X\s+(POST|PATCH|DELETE|PUT)|/labels", s))
                            issue["write or label call" if write else "read"] += 1
        elif t == "user" and d in DAYS:
            c = m.get("content")
            texts = [c] if isinstance(c, str) else [b.get("text", "") for b in c or [] if isinstance(b, dict) and b.get("type") == "text" and not o.get("isMeta")]
            for x in texts:
                key = U._origin(x)
                kind = "isMeta" if o.get("isMeta") else "compact summary" if o.get("isCompactSummary") else "plain"
                meta_turns[(key, kind)] += 1
        elif t in ("attachment", "queue-operation") and d in DAYS:
            body = json.dumps(o, ensure_ascii=False)
            if "<cross-session-message" in body:
                queued[(t, str((o.get("attachment") or {}).get("type") or o.get("operation")))] += 1
print("rate-limit notices %d | episodes (a notice after a successful response) %d | the tool says 20" % (notices, episodes))
print("same 40-char key seen again more than 12 h later (merged by the tool):", merged_apart)
print("notice shapes:", len(shapes)); [print("   %3d %s" % (v, k)) for k, v in shapes.most_common(6)]
print("matches counted as issue reads:", dict(issue))
print("turn origins by record kind:", dict(sorted(meta_turns.items())))
print("cross-session text in other record types:", dict(queued))
