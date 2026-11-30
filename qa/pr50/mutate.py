"""E: conditions of PR 50 broken one at a time; tests/test_job.py with a time limit."""
import os, shutil, subprocess, sys
repo, work = sys.argv[1], sys.argv[2]
CASES = [
    ("stopping looked at before the stop mark", '    if os.path.isfile(state.stop_mark(jid)):\n        return "stopped"\n    if "stopping" in states.values():\n        return "interrupted"', '    if "stopping" in states.values():\n        return "interrupted"\n    if os.path.isfile(state.stop_mark(jid)):\n        return "stopped"'),
    ("a child killed by a signal read as failed", 'if term["sig"] is not None or code < 0:', 'if term["sig"] is not None:'),
    ("SIGTERM while launching not deferred (raise at once)", '        elif not term["launching"]:\n            raise _Terminated()', '        else:\n            raise _Terminated()'),
    ("SIGTERM received while launching not forwarded", 'if term["sig"] is not None and not term["forwarded"]:', 'if False:'),
    ("manager query without time limit", ", timeout=MANAGER_QUERY_TIMEOUT)", ")"),
    ("control: no change", "SHELLS = (", "SHELLS = ("),
]
for name, a, b in CASES:
    d = os.path.join(work, "m"); shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(repo, d, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    p = os.path.join(d, "arh/job.py"); s = open(p).read(); assert s.count(a) == 1, name; open(p, "w").write(s.replace(a, b))
    try:
        r = subprocess.run([sys.executable, "-m", "unittest", "tests.test_job"], cwd=d, capture_output=True, text=True, timeout=250)
        v = "SURVIVED" if r.returncode == 0 else "killed"
    except subprocess.TimeoutExpired:
        v = "killed (timeout)"
    print("%-17s %s" % (v, name), flush=True)
shutil.rmtree(os.path.join(work, "m"), ignore_errors=True)
