"""E (QA): rule boundaries of arh/queue.py (fb5ea31). One mutation at a time, then the tests. Usage: mutate.py <tree> <scratch>"""
import os, shutil, subprocess, sys
F = "arh/queue.py"
M = [
 ('STATUS_WAIT = {"status:blocked", "status:backlog"}', 'STATUS_WAIT = {"status:blocked"}', "backlog is work"),
 ('STATUS_WAIT = {"status:blocked", "status:backlog"}', 'STATUS_WAIT = {"status:backlog"}', "blocked is work"),
 ('    if EPIC in it.labels:\n        return None, "親タスク", anomaly', '    if False:\n        return None, "親タスク", anomaly', "epic is work"),
 ('PRIORITY_RANK = {"priority:p0": 0, "priority:p1": 1, "priority:p2": 2}', 'PRIORITY_RANK = {"priority:p0": 2, "priority:p1": 1, "priority:p2": 0}', "priority order reversed"),
 ('"status:decision": 2, "status:review": 3', '"status:decision": 3, "status:review": 2', "decision/review order swapped"),
 ('    elif len(owners) >= 2:', '    elif False:', "two owners not structural"),
 ('    if not owners:\n        out.append((STRUCTURAL', '    if not owners:\n        out.append((STALE', "no owner not structural"),
 ('if t is not None and now - t > doing_stale_h * 3600:', 'if t is not None and now - t > doing_stale_h * 60:', "doing stale threshold wrong"),
 ('        if unread:\n', '        if False:\n', "unread repo ignored"),
 ('        elif sessions is None:\n', '        elif False:\n', "unchecked sessions ignored"),
 ('or s.get("state") == "unknown":', ':', "unknown session ignored"),
 ('        elif s.get("duplicates", 0):', '        elif False:', "duplicate sessions ignored"),
 ('        elif s.get("state") == "running":', '        elif False:', "running session woken"),
 ('s.get("state") == "rate_limited" and s.get("reset_passed") is not True:', 's.get("state") == "rate_limited" and s.get("reset_passed") is False:', "unknown reset time wakes"),
 ('        elif s.get("state") == "failed" and not (last and last["end_reason"] in ("failed", "timeout")):', '        elif False:', "failed session without record woken"),
 ('if failures >= retry_max:', 'if failures > retry_max:', "retry limit off by one"),
 ('wait = backoff * (2 ** max(0, failures - 1))', 'wait = backoff', "no exponential backoff"),
 ('if now is None or ended is None or now - ended < wait:', 'if now is not None and ended is not None and now - ended < wait:', "unknown time: retry anyway"),
 ('if last and end_reason in ("failed", "timeout"):', 'if last and end_reason in ("failed",):', "timeout not retried/limited"),
 ('if ra is not None and now is not None and now >= ra:', 'if ra is not None:', "limit-lifted before reset"),
 ('if items and (last is None or last["signature"] != sig):', 'if last is None or last["signature"] != sig:', "queue-changed with no work"),
 ('if end_reason != "completed" or (now is not None and ended is not None and now - ended >= resume_after):', 'if True:', "unfinished immediately after completion"),
 ('if items and last is not None and last["signature"] == sig and doing:', 'if items and last is not None and last["signature"] == sig:', "unfinished without doing"),
 ('(not rs or rs.get("anomaly_signature") != anom_sig)', 'True', "same anomalies wake repeatedly"),
 ('reasons = []\n            if reasons:', 'pass\n            if reasons:', "no-work reasons not cleared"),
 ('state_broken = state is not None and (', 'state_broken = False and (', "broken state = first run"),
 ('role_state_broken or (last is not None and not _valid_last(last))', 'role_state_broken', "invalid last_run accepted"),
 ('if d.get("end_reason") not in END_REASONS:', 'if False:', "unknown end_reason accepted"),
 ('if not isinstance(cf, int) or isinstance(cf, bool) or cf < 0:', 'if not isinstance(cf, int):', "negative failure count accepted"),
 ('        return RepoRead(False, error=f"gh の終了の状態 {p.returncode}")', '        pass', "gh failure = empty queue"),
 ('            return RepoRead(False, error=f"{i + 1} 行目を読めない")', '            continue', "unreadable line skipped"),
 ('["gh", "api", "--paginate",', '["gh", "api",', "no pagination"),
 ('if "kind" in rule and it.kind not in rule["kind"]:', 'if False:', "kind filter ignored"),
 ('f"{it.repo}#{it.number}|{\',\'.join(sorted(it.labels))}|{it.updated_at}\\n"', 'f"{it.repo}#{it.number}|{\',\'.join(sorted(it.labels))}\\n"', "signature ignores updates"),
 ('            for it in rd.items:\n                found', '            for it in rd.items[:100]:\n                found', "(equivalent for small data: no-op control)"),
]
tree, scratch = sys.argv[1], sys.argv[2]
src = open(os.path.join(tree, F)).read()
from concurrent.futures import ThreadPoolExecutor
def one(i):
    a, b, what = M[i]
    if src.count(a) != 1: return "SKIP(%d)" % src.count(a), what
    d = os.path.join(scratch, "k%d" % i); shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(tree, d, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    open(os.path.join(d, F), "w").write(src.replace(a, b))
    try:
        r = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], cwd=d, capture_output=True, timeout=200)
        st = "killed" if r.returncode else "SURVIVED"
    except subprocess.TimeoutExpired: st = "TIMEOUT"
    shutil.rmtree(d); return st, what
with ThreadPoolExecutor(8) as ex:
    for st, what in ex.map(one, range(len(M))): print("%-9s %s" % (st, what))
