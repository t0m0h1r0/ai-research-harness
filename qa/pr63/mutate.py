"""E: PR 63 mutants; each runs tests/test_deploy_system.py and tests/test_admin.py with a timeout."""
import subprocess, sys
def run():
    try:
        p = subprocess.run([sys.executable, "-u", "-m", "unittest", "tests.test_deploy_system", "tests.test_admin"], capture_output=True, text=True, timeout=300)
    except subprocess.TimeoutExpired:
        return "timeout"
    return "pass (SURVIVED)" if p.returncode == 0 else "fail (killed)"
MUT = [
 ("no-op control", "arh/deploy.py", 'out["timer_state"] = state', 'out["timer_state"] = state'),
 ("no stop at all", "arh/deploy.py", 'if state == "enabled" and not out["ready_to_start"]:', 'if False:'),
 ("stop even when ready", "arh/deploy.py", 'if state == "enabled" and not out["ready_to_start"]:', 'if state == "enabled":'),
 ("stop only without --enable-timer", "arh/deploy.py", 'if state == "enabled" and not out["ready_to_start"]:', 'if state == "enabled" and not out["ready_to_start"] and not enable_timer:'),
 ("failed disable not raised", "arh/deploy.py", '"disable_timer": True})\n            if not arep.get("ok"):', '"disable_timer": True})\n            if False:'),
 ("state not re-read after disable", "arh/deploy.py", 'state = sch2.get("timer") if sch2 else None', 'state = "disabled"'),
 ("failed enable not raised", "arh/deploy.py", 'out["timer_enabled"] = bool(arep.get("ok"))\n            if not arep.get("ok"):', 'out["timer_enabled"] = bool(arep.get("ok"))\n            if False:'),
 ("no partial report on first admin failure", "arh/deploy.py", 'raise DeployError("admin", _admin_problems(arep), report)\n    out = _finish', 'raise DeployError("admin", _admin_problems(arep))\n    out = _finish'),
 ("CLI drops partial report", "arh/__main__.py", 'if e.report is not None:', 'if False:'),
 ("deploy-admin accepts --enable-timer", "arh/__main__.py", 'if a.enable_timer:\n        # timer', 'if False:\n        # timer'),
]
for name, f, old, new in MUT:
    s = open(f).read()
    assert s.count(old) >= 1, name
    open(f, "w").write(s.replace(old, new, 1))
    print("%-45s %s" % (name, run()), flush=True)
    open(f, "w").write(s)
