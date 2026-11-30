"""E: PR 82 — replay the last two days (UTC 2026-11-29 and 30) of the two public repos from the timelines: for every
comment on an open item, would the gate (role f, hourly checks) see ANY change on that item before the next check?
Signals the gate reads: a label added / removed, a push to the PR, open/close/merge, or the item watched
(owner:f, status:doing, status:decision: then updated_at moves). Aggregates only."""
import json, subprocess, sys, datetime as dt, collections
def gh(path):
    p = subprocess.run(["gh", "api", "--paginate", path], capture_output=True, text=True, check=True)
    s = p.stdout.strip().replace("][", ",")
    return json.loads(s) if s else []
T = lambda x: dt.datetime.fromisoformat(x.replace("Z", "+00:00"))
start, end = T("2026-11-29T00:00:00Z"), T("2026-11-30T23:59:59Z")
tot = collections.Counter(); delays = []; vdelays = []
for repo in ("t0m0h1r0/ai-research-harness", "t0m0h1r0/basilisk-cupy"):
    items = gh("repos/%s/issues?state=all&since=2026-11-29T00:00:00Z&per_page=100" % repo)
    for it in items:
        ev = gh("repos/%s/issues/%d/timeline?per_page=100" % (repo, it["number"]))
        events = []
        for e in ev:
            k = e.get("event"); t = e.get("created_at") or e.get("submitted_at") or (e.get("author") or {}).get("date") or (e.get("committer") or {}).get("date")
            if not t: continue
            events.append((T(t), k, (e.get("label") or {}).get("name"), (e.get("body") or "")[:12]))
        events.sort(key=lambda x: x[0])
        labels = set()
        for i, (t, k, lab, body) in enumerate(events):
            if k == "labeled": labels.add(lab)
            elif k == "unlabeled": labels.discard(lab)
            elif k == "commented" and start <= t <= end:
                tot["comments"] += 1
                verdict = body.startswith(("【E", "【C"))
                tot["verdicts"] += verdict
                watched = {"owner:f", "status:doing", "status:decision"} & labels
                nxt = None
                live = set(labels)
                for t2, k2, lab2, _ in events[i:]:
                    if k2 == "labeled": live.add(lab2)
                    if k2 == "unlabeled": live.discard(lab2)
                    if k2 in ("labeled", "unlabeled", "committed", "head_ref_force_pushed", "closed", "merged", "reopened") and t2 >= t:
                        nxt = t2; break
                    if k2 == "commented" and t2 > t and {"owner:f", "status:doing", "status:decision"} & live:
                        nxt = t2; break
                d = 0.0 if watched else ((nxt - t).total_seconds() / 3600 if nxt else None)
                if d is None or d > 1.0:
                    tot["unseen within 1 h"] += 1
                    tot["verdicts unseen within 1 h"] += verdict
                    (vdelays if verdict else delays).append(d if d is not None else 99.0)
    tot["items %s" % repo.split("/")[1]] = len(items)
print(dict(tot))
for name, L in (("verdict comments not seen within 1 h", vdelays), ("other comments", delays)):
    L = sorted(L)
    print("%s: %d; delay to the first signal on the item (h): median %s, over 6 h: %d, none yet: %d" % (name, len(L), (round(L[len(L) // 2], 1) if L else None), sum(x > 6 for x in L), sum(x == 99.0 for x in L)))
