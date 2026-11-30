"""E: conditions of PR 52 (and E's surviving mutants on PR 50) broken one at a time; tests/test_job.py."""
import os, shutil, subprocess, sys
repo, work = sys.argv[1], sys.argv[2]
CASES = [
    ("(PR 50) raise at once while launching", '        elif term["launching"]:\n            return', '        elif False:\n            return'),
    ("(PR 50) not forwarded after launch", 'if term["sig"] is not None and not term["forwarded"]:', 'if False:'),
    ("second SIGTERM raises again", "        elif first:\n            raise _Terminated()", "        else:\n            raise _Terminated()"),
    ("SIGTERM after the child finished counted", '        if term["done"]:\n            return', '        if False:\n            return'),
    ("dead running record ignores the stop mark", 'if state is not None and isinstance(rec.get("id"), str) and os.path.isfile(state.stop_mark(rec["id"])):', "if False:"),
    ("previous_end read after clearing (resume)", "        prev_end = end_reason_of(rec, state)\n        _clear_stop(state, jid)\n", "        _clear_stop(state, jid)\n        prev_end = end_reason_of(rec, state)\n"),
    ("resume's completed check without the state", 'if end_reason_of(rec, state) == "completed":', 'if end_reason_of(rec) == "completed":'),
    ("control: no change", "SHELLS = (", "SHELLS = ("),
]
for name, a, b in CASES:
    d = os.path.join(work, "m"); shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(repo, d, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    p = os.path.join(d, "arh/job.py"); s = open(p).read(); assert s.count(a) == 1, (name, s.count(a)); open(p, "w").write(s.replace(a, b))
    try:
        r = subprocess.run([sys.executable, "-m", "unittest", "tests.test_job"], cwd=d, capture_output=True, text=True, timeout=250)
        v = "SURVIVED" if r.returncode == 0 else "killed"
    except subprocess.TimeoutExpired:
        v = "killed (timeout)"
    print("%-17s %s" % (v, name), flush=True)
shutil.rmtree(os.path.join(work, "m"), ignore_errors=True)
