"""E: PR 82 — check, a change, a second check (before the ack of the first), then ack: is the change ever reported?"""
import json, os, subprocess, sys, tempfile
sys.path.insert(0, ".")
from arh import gate
state = tempfile.mkdtemp() + "/s.json"
labels = [["needs:e"]]
def run(argv, **k):
    if "/pulls?" in argv[3]: return subprocess.CompletedProcess(argv, 0, "", "")
    return subprocess.CompletedProcess(argv, 0, json.dumps({"number": 1, "labels": labels[0], "updated_at": "2026-11-30T00:00:00Z", "pr": True}) + "\n", "")
def check(now): return gate.check(state, ["o/r"], "f", 43200, 21600, now=now, run=run)
check(1000); gate.ack(state)
labels[0] = ["owner:g"]; a = check(2000); print("check A (start of a review):", a["wake"], a["changed"])
labels[0] = ["status:decision"]; b = check(2100); print("check B (before A's ack):", b["wake"])
print("ack (A's review finishes):", gate.ack(state))
c = check(2200); print("next check:", c["wake"], c["reasons"], "-> the change seen only by check B was never reviewed" if not c["wake"] else "")
