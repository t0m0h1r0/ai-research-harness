"""E (QA) of PR #30 (fa3d2ed): abnormal output of the role's run, and what bounds relaunching. Uses the PR's test
environment (fake claude on PATH; nothing real is launched). cwd = the PR's tree."""
import json, os, sys, unittest
sys.path.insert(0, ".")
from tests.test_dispatch import Env, NOW, it, reads, q
from arh import dispatch as dp

class P(Env):
    def runTest(self): pass

def fresh():
    e = P(); e.setUp(); return e
M = "claude-opus-5-5"
def init(model=M, tools=("Read",), **k):
    d = {"type": "system", "subtype": "init", "model": model, "tools": list(tools), "mcp_servers": [], "session_id": "s"}
    d.update(k); return d
ASST = {"type": "assistant", "message": {"model": M, "content": []}}
OK = {"type": "result", "is_error": False, "modelUsage": {M: {}}, "session_id": "s"}
def end(e, records, code=0, now=NOW):
    role = "a"
    dp.write_json(e.paths.pending(role), {"reason": "x", "signature": "sig"}, mode=0o644)
    dp.record_start(e.paths, role, "inv", now)
    try:
        r = dp.record_end(e.c, e.paths, role, "inv", [json.dumps(x) for x in records], code, False, now)
        res = "end_reason=%s problems=%d" % (r.get("end_reason"), len(r.get("problems", [])))
    except Exception as x:
        res = "record end CRASHED (%s)" % type(x).__name__
    return res, os.path.exists(e.paths.hold(role)), e.record(role)["status"]

print("model in this profile for role a:", fresh().c["roles"]["a"]["model"])
M = fresh().c["roles"]["a"]["model"]; ASST["message"]["model"] = M; OK["modelUsage"] = {M: {}}
print("== 1. output of an unexpected shape (hold expected whenever the run can not be verified)")
cases = [("control: normal", [init(M), ASST, OK], 0),
 ("rate limit with resetsAt in milliseconds", [init(M), {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": 1768050000000}}, {"type": "result", "is_error": True, "modelUsage": {}}], 1),
 ("wrong model, and 'message' is a string", [init("claude-other-1"), {"type": "assistant", "message": "x"}, OK], 0),
 ("wrong model reported as a list", [init(["claude-other-1"]), ASST, OK], 0),
 ("'modelUsage' is a list", [init(M), ASST, {"type": "result", "is_error": False, "modelUsage": ["claude-other-1"]}], 0),
 ("init without the 'tools' and 'mcp_servers' fields", [{"type": "system", "subtype": "init", "model": M}, ASST, OK], 0),
 ("init lists the skills 'loop' and 'schedule'", [init(M, skills=["loop", "schedule"]), ASST, OK], 0)]
for label, recs, code in cases:
    e = fresh(); res, held, status = end(e, recs, code)
    print("%-52s %-42s hold=%-5s record=%s" % (label, res, held, status)); e.doCleanups()

def cycles(label, mode_env, n=8, step=300, change=False):
    e = fresh(); os.environ.update(mode_env)
    for i in range(n):
        item = q.Item("research", 1, "issue", frozenset(["owner:a", "status:ready"]), dp.iso(NOW + (i * step if change else -3600)))
        try: e.run_dispatch({"research": q.RepoRead(True, [item]), "harness": q.RepoRead(True, [])}, now=NOW + i * step)
        except Exception as x:
            print("   cycle %d: dispatch CRASHED (%s)" % (i, type(x).__name__))
    rec = e.record("a").get("last_run") or {}
    print("%-72s claude launched %d times in %d cycles | end_reason=%s failures=%s hold=%s" % (label, len(e.calls()), n, rec.get("end_reason"), rec.get("consecutive_failures"), os.path.exists(e.paths.hold("a"))))
    e.doCleanups()

print("== 2. what bounds relaunching (queue unchanged; one cycle per 5 min)")
cycles("rate limit, reset time in the future (control)", {"FAKE_MODE": "limit"})
# the fake's reset time is 2026-01-10T13:00; NOW is 12:00: start the cycles after it, so the reported reset is already past
import tests.test_dispatch as T
real_now = NOW
NOW = q._parse_ts("2026-01-10T14:00:00Z")
cycles("rate limit that persists, the reported reset time already past", {"FAKE_MODE": "limit"}, n=24)
NOW = real_now
cycles("failure every time (control: the retry limit)", {"FAKE_MODE": "fail"}, n=24, step=3600)

print("== 3. a damaged record (written by the privileged step or by an operator)")
e = fresh()
dp.write_json(e.paths.role_record("a"), {"status": "running", "started_at": dp.iso(NOW), "last_run": {"consecutive_failures": "x"}}, mode=0o644)
try:
    rep = e.run_dispatch(reads(it(1, "owner:b", "status:decision"), it(2, "owner:c", "status:ready")))
    print("dispatch ran; launched:", [x["role"] for x in rep["launched"]])
except Exception as x:
    print("dispatch for ALL roles CRASHED (%s)" % type(x).__name__)

print("== 4. after a crashed record end (wrong model, 'message' a string): later cycles")
NOW = real_now
e = fresh(); end(e, [init("claude-other-1"), {"type": "assistant", "message": "x"}, OK])
for i in range(1, 25):
    try: e.run_dispatch(reads(it(1, "owner:a", "status:ready")), now=NOW + i * 3600)
    except Exception as x: print("   dispatch crashed", type(x).__name__)
print("further launches in 24 hourly cycles: %d | hold=%s (the run with the wrong model was never held)" % (len(e.calls()), os.path.exists(e.paths.hold("a"))))

print("== 5. new rules and their edges")
NOW = real_now
cycles("rate limit every time, no reset time (6 h apart)", {"FAKE_MODE": "limit-noreset"}, n=24, step=6 * 3600)
lim = lambda ra: [init(M), {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": ra}}, {"type": "result", "is_error": True, "modelUsage": {}}]
for label, ra in (("reset 30 days ahead", NOW + 30 * 86400), ("reset 200 years ahead (inside the accepted range)", 7.5e9)):
    e = fresh(); res, held, _ = end(e, lim(ra), 1)
    for i in range(1, 25): e.run_dispatch(reads(it(1, "owner:a", "status:ready")), now=NOW + i * 7 * 86400)
    last = e.run_dispatch(reads(it(1, "owner:a", "status:ready")), now=NOW + 25 * 7 * 86400)
    j = next(x for x in last["judge"] if x["role"] == "a")
    print("%-50s launched in 25 weekly cycles: %d | now wake=%s %s | notes about a: %d" % (label, len(e.calls()), j["wake"], j["reason_kind"], sum(n.get("role") == "a" for n in last["notifications"])))
skills = ["loop", "schedule", "simplify"]
e = fresh(); res, held, _ = end(e, [init(M, slash_commands=skills), ASST, OK]); print("%-50s %s hold=%s" % ("init lists slash commands loop/schedule", res, held))
e = fresh()
dp.write_json(e.paths.role_record("a"), {"status": "running", "started_at": dp.iso(NOW), "last_run": {"consecutive_failures": float("inf")}}, mode=0o644)
try:
    rep = e.run_dispatch(reads(it(2, "owner:c", "status:ready"))); print("record with Infinity: dispatch ran; launched", [x["role"] for x in rep["launched"]])
except Exception as x:
    print("record with Infinity: dispatch for ALL roles CRASHED (%s)" % type(x).__name__)
