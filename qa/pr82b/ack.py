"""E: PR 82 b6a3bc7 — the same sequences as before: a second check before the first ack; an unread check; a failed
check (broken sessions table); a corrupted state."""
import json, subprocess, sys, tempfile
sys.path.insert(0, ".")
from arh import gate
state = tempfile.mkdtemp() + "/s.json"
world = {"labels": ["owner:g"], "fail": False}
def run(argv, **k):
    if world["fail"]: return subprocess.CompletedProcess(argv, 1, "", "")
    if "/pulls?" in argv[3]: return subprocess.CompletedProcess(argv, 0, "", "")
    return subprocess.CompletedProcess(argv, 0, json.dumps({"number": 1, "labels": world["labels"], "updated_at": "2026-11-30T00:00:00Z", "pr": True}) + "\n", "")
def check(now, **kw): return gate.check(state, ["o/r"], "f", 43200, 21600, now=now, run=run, **kw)
def ack(i):
    try: gate.ack(state, i); return "acked"
    except gate.GateError as e: return "refused"
a = check(1000); ack(a["pending_id"])
world["labels"] = ["owner:g", "x"]; a = check(2000); world["labels"] = ["status:decision"]; b = check(2100)
print("second check before the first ack: ack(first id) ->", ack(a["pending_id"]), "| next check wakes:", check(2200)["wake"])
c = check(2300); ack(c["pending_id"]); world["labels"] = ["owner:f"]; d = check(2400)
world["fail"] = True; check(2500); world["fail"] = False
print("unread check in between: ack(old id) ->", ack(d["pending_id"]), "| next check wakes:", check(2600)["wake"])
e = check(2700)
try: check(2800, sessions_path="/nonexistent.json")
except Exception as x: print("broken sessions table raises", type(x).__name__)
print("after it: ack(old id) ->", ack(e["pending_id"]), "| next check wakes:", check(2900)["wake"])
open(state, "w").write("{broken"); print("corrupted state: ack ->", ack("0" * 16), "| check wakes:", check(3000)["wake"])
