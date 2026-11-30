import subprocess, sys
def run():
    try:
        p = subprocess.run([sys.executable, "-u", "-m", "unittest", "tests.test_verify", "tests.test_deploy_system"], capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        return "timeout (detected)"
    return "pass (SURVIVED)" if p.returncode == 0 else "fail (killed)"
V, D = "arh/verify.py", "arh/deploy.py"
for name, f, old, new in [
 ("no-op control", V, "_drain(p)\n        raise\n    except", "_drain(p)\n        raise\n    except"),
 ("no group stop on interrupt", V, "_kill_group(p, 0.5)", "pass"),
 ("no group stop on timeout", V, "_kill_group(p, KILL_GRACE)", "p.kill()"),
 ("role lock not checked", V, "if not got:\n                    raise RoleBusy(r)", "if False:\n                    raise RoleBusy(r)"),
 ("verify results ignored", D, "res, detail = (live[key] if live is not None and key in live else (NOT_RUN_V, live_why))", "res, detail = ('PASS', '')"),
 ("verify also on --prefix", D, "    else:\n        out = _finish(report, cfg, checks, live_why=", "    elif False:\n        out = _finish(report, cfg, checks, live_why=")]:
    s = open(f).read()
    if s.count(old) < 1: print("%-32s NOT FOUND" % name); continue
    open(f, "w").write(s.replace(old, new, 1)); print("%-32s %s" % (name, run()), flush=True); open(f, "w").write(s)
