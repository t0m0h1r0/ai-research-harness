"""E: PR 86 — the guards of the pending read, removed one at a time; the dispatch tests on the PR tree and on main."""
import subprocess, sys
f = "arh/dispatch.py"; s = open(f).read()
for name, old, new in [("no-op control", "if stat.S_ISREG(st_.st_mode) else b\"\"", "if stat.S_ISREG(st_.st_mode) else b\"\""),
    ("non-regular files read", "if stat.S_ISREG(st_.st_mode) else b\"\"", "if True else b\"\""),
    ("no size limit", "if 0 < len(raw) <= PENDING_MAX else None", "if 0 < len(raw) else None"),
    ("read stops at the limit (prefix accepted)", "os.read(fd, PENDING_MAX + 1)", "os.read(fd, PENDING_MAX)"),
    ("both guards removed", "if 0 < len(raw) <= PENDING_MAX else None", "if raw else None")]:
    assert s.count(old) == 1, name
    open(f, "w").write(s.replace(old, new))
    try:
        p = subprocess.run([sys.executable, "-m", "unittest", "tests.test_dispatch"], capture_output=True, text=True, timeout=200)
        r = "pass (SURVIVED)" if p.returncode == 0 else "fail (killed)"
    except subprocess.TimeoutExpired:
        r = "timeout (detected)"
    print("  %-44s %s" % (name, r), flush=True)
open(f, "w").write(s)
