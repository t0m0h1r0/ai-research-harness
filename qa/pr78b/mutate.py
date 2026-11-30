import subprocess, sys
def run():
    try:
        p = subprocess.run([sys.executable, "-u", "-m", "unittest", "tests.test_deploy_system", "tests.test_job"], capture_output=True, text=True, timeout=200)
    except subprocess.TimeoutExpired:
        return "timeout (detected)"
    return "pass (SURVIVED)" if p.returncode == 0 else "fail (killed)"
D, M, J = "arh/deploy.py", "arh/__main__.py", "arh/job.py"
for name, f, old, new in [
 ("no-op control", D, "lock_fd = _hold_dispatch_lock(root", "lock_fd = _hold_dispatch_lock(root"),
 ("lock failure without the stop result", D, 'e.report = {"timer": pre, "timer_pre": pre}', 'pass'),
 ("interrupt while waiting without it", D, "e.arh_timer = pre", "pass"),
 ("shield does not ignore SIGINT", D, "sigs = (_signal.SIGINT, _signal.SIGTERM, _signal.SIGHUP)", "sigs = (_signal.SIGTERM,)"),
 ("ignored signals replaced", M, "if _signal.getsignal(sg) is not _signal.SIG_IGN:", "if True:"),
 ("deactivating = stopped", J, 'if s in ("active", "activating", "deactivating", "reloading", "refreshing"):', 'if s in ("active", "activating", "reloading", "refreshing"):'),
 ("unknown launch = failed", J, "if act is None:", "if False:"),
 ("unknown launch = started", J, "if act:\n            return", "if act is not False:\n            return")]:
    s = open(f).read()
    if s.count(old) < 1: print("%-42s NOT FOUND" % name); continue
    open(f, "w").write(s.replace(old, new, 1)); print("%-42s %s" % (name, run()), flush=True); open(f, "w").write(s)
