"""E (QA): mutations of the 7a78651 changes. Usage: python3 mutate.py <tree> <scratch>"""
import os, shutil, subprocess, sys
D, P, M_ = "arh/dispatch.py", "arh/deploy.py", "arh/__main__.py"
M = [
 (D, 'if at is None or now - at < BUSY_RETRY_AFTER:', 'if True:', "never retried"),
 (D, 'if at is None or now - at < BUSY_RETRY_AFTER:', 'if False:', "retried at once (never unknown)"),
 (D, '"busy_count": busy, "busy_at": iso(now)}', '"busy_count": busy}', "busy_at not written"),
 (D, 'if k not in ("busy_count", "busy_at")}, mode=0o644)', 'if k not in ("busy_count",)}, mode=0o644)', "clear-busy keeps busy_at"),
 (M_, 'dispatch.record_clear_busy(paths, a.role)', 'pass', "clear-busy command does nothing"),
 (P, 'os.path.isdir(os.path.dirname(it.path)) and \\\n                os.path.exists', 'os.path.exists', "new role treated as lost record"),
 (D, 'LOCK_BUSY = 75 ', 'LOCK_BUSY = 75  ', "(control: no-op, must survive)"),
]
tree, scratch = sys.argv[1], sys.argv[2]
for i, (f, a, b, what) in enumerate(M):
    d = os.path.join(scratch, "k%d" % i); shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(tree, d, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    s = open(os.path.join(d, f)).read()
    if s.count(a) != 1: print("SKIP(%d) %s" % (s.count(a), what)); continue
    open(os.path.join(d, f), "w").write(s.replace(a, b))
    r = subprocess.run([sys.executable, "-m", "unittest", "tests.test_dispatch", "tests.test_deploy"], cwd=d, capture_output=True, timeout=300)
    print("%-8s %s" % ("killed" if r.returncode else "SURVIVED", what), flush=True); shutil.rmtree(d)
