"""E (QA) of PR #11 (fb5ea31): boundary and abnormal inputs of queue.judge. Synthetic data. cwd = the PR's tree."""
import datetime as dt, sys, tomllib
sys.path.insert(0, ".")
from arh import config, queue as Q
cfg = config.load("profiles/basilisk-cupy/project.toml")
NOW = 1_800_000_000.0
iso = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
def item(n, *labels): return Q.Item("research", n, "issue", frozenset(labels), iso(NOW - 60))
def reads(items): return {"research": Q.RepoRead(True, items), "harness": Q.RepoRead(True, [])}
IDLE = {r: {"state": "idle"} for r in cfg["roles"]}
def a(items, last=None, sessions=IDLE, c=cfg):
    st = {"roles": {"a": {"last_run": last}}} if last else None
    e = next(x for x in Q.judge(c, reads(items), sessions, now=NOW, state=st)["roles"] if x["role"] == "a")
    return "wake=%-5s %s" % (e["wake"], e["reason_kind"])
W = item(1, "owner:a", "status:doing")
sig = Q.signature([W])
def last(reason, ago, **k): return {"end_reason": reason, "ended_at": iso(NOW - ago), "signature": sig, **k}
print("timeout, 5 s ago, 1 failure      ", a([W], last("timeout", 5, consecutive_failures=1)))
print("timeout, 3 failures              ", a([W], last("timeout", 10**6, consecutive_failures=3)))
print("failed, exactly the backoff      ", a([W], last("failed", 600, consecutive_failures=1)))
print("completed, resume_after - 1 s    ", a([W], last("completed", 7199)))
print("completed, resume_after exactly  ", a([W], last("completed", 7200)))
print("only a status:backlog item       ", a([item(2, "owner:a", "status:backlog")]))
print("failed (retry due), queue empty  ", a([], last("failed", 10**6, consecutive_failures=1)))
print("session state not in the list    ", a([W], sessions={r: {"state": "paused"} for r in cfg["roles"]}))
out = Q.judge(cfg, reads([item(3, "owner:a", "status:ready", "priority:p0", "priority:p2")]), IDLE, now=NOW)
print("two priority labels: anomalies", len(out["anomalies"]), "| work priority", out["roles"][0]["work"][0]["priority"])
