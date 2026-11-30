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
 ("lock released before deploying", D, "    try:\n        return _deploy_guarded", "    if lock_fd is not None:\n        os.close(lock_fd); lock_fd = None\n    try:\n        return _deploy_guarded"),
 ("lock wait failure ignored", D, 'raise DeployError("dispatch", ["動いている判定の 1 回が', 'return None  # ["動いている判定の 1 回が'),
 ("shield does not ignore SIGINT", D, "sigs = (_signal.SIGINT, _signal.SIGTERM, _signal.SIGHUP)", "sigs = (_signal.SIGTERM,)"),
 ("interrupt line dropped", M, '"failed_step": "interrupted"', '"failed_step": "x"'),
 ("SIGHUP handler not restored", M, "_signal.signal(_signal.SIGHUP, old_hup)", "pass"),
 ("job stop timeout: deactivating = stopped", J, 'if s in ("active", "activating", "deactivating", "reloading", "refreshing"):', 'if s in ("active", "activating", "reloading", "refreshing"):'),
 ("job stop timeout: unknown = stopped", J, "if act is False:", "if not act:"),
 ("job launch timeout: unknown = started", J, "if p.returncode == TIMED_OUT and systemd_active(jid, run):", "if p.returncode == TIMED_OUT and systemd_active(jid, run) is not False:")]:
    s = open(f).read()
    if s.count(old) < 1: print("%-42s NOT FOUND" % name); continue
    open(f, "w").write(s.replace(old, new, 1)); print("%-42s %s" % (name, run()), flush=True); open(f, "w").write(s)
