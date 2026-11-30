import subprocess, sys
def run():
    try:
        p = subprocess.run([sys.executable, "-u", "-m", "unittest", "tests.test_deploy_system", "tests.test_admin"], capture_output=True, text=True, timeout=300)
    except subprocess.TimeoutExpired:
        return "timeout"
    return "pass (SURVIVED)" if p.returncode == 0 else "fail (killed)"
D, A, M = "arh/deploy.py", "arh/admin.py", "arh/__main__.py"
for name, f, old, new in [
 ("no-op control", D, 'info = stop(root)\n        part', 'info = stop(root)\n        part'),
 ("no stop on failure", D, 'if not live or (isinstance', 'if True or (isinstance'),
 ("no stop when not ready", D, 'if live and not out["ready_to_start"]:', 'if False:'),
 ("stop on dry-run too", D, 'live = kw.get("system") and kw.get("apply") and not', 'live = kw.get("system") or not'),
 ("default stop is a no-op", D, 'return _admin.stop_timer(_admin.Sys(root=system_root))', 'return {"ok": True, "state": "disabled", "active": "inactive", "detail": ""}'),
 ("ConfigError/OSError lose timer info", D, 'e.arh_timer = info', 'pass'),
 ("CLI drops arh_timer (io)", M, '"problems": [f"入出力の誤り（{_errno.errorcode.get(e.errno, \'OSError\')}）"]}\n        if getattr(e, "arh_timer", None):', '"problems": [f"入出力の誤り（{_errno.errorcode.get(e.errno, \'OSError\')}）"]}\n        if False:'),
 ("stop failure ignored (success path)", D, 'raise DeployError("timer", [info["detail"]], out)', 'pass'),
 ("disable rc ignored and state trusted", A, 'ok = state in STOPPED_TIMER_STATES and', 'ok = True or state in STOPPED_TIMER_STATES and'),
 ("active state ignored", A, 'and active not in ("active", "activating", "reloading", "unknown")', ''),
 ("enabled-runtime accepted", A, 'STOPPED_TIMER_STATES = ("disabled",', 'STOPPED_TIMER_STATES = ("enabled-runtime", "disabled",'),
 ("no --now", A, '["systemctl", "disable", "--now", "arh-dispatch.timer"], capture_output', '["systemctl", "disable", "arh-dispatch.timer"], capture_output'),
 ("old timer_state after enable", D, 'out["timer_state"] = sch.get("timer") if sch else None', 'pass')]:
    s = open(f).read()
    if s.count(old) < 1: print("%-40s NOT FOUND" % name); continue
    open(f, "w").write(s.replace(old, new, 1)); print("%-40s %s" % (name, run()), flush=True); open(f, "w").write(s)
