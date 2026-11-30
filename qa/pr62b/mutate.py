import subprocess, sys
def run():
    try:
        p = subprocess.run([sys.executable, "-u", "-m", "unittest", "discover", "-s", "tests", "-p", "test_verify*.py"], capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        return "timeout (detected)"
    ran = [l for l in p.stderr.splitlines() if l.startswith("Ran ")]
    return ("pass (SURVIVED)" if p.returncode == 0 else "fail (killed)") + " " + "".join(ran)
f = "arh/verify.py"; s = open(f).read()
for name, old, new in [
 ("no-op control", "home = self.home(r)", "home = self.home(r)"),
 ("inherit root env", "env=role_env(r, home), ", ""),
 ("add os.environ to role env", 'return {"PATH": SYSTEM_PATH,', 'return {**os.environ, "PATH": SYSTEM_PATH,'),
 ("cwd from caller", 'cwd=cwd or home or "/"', 'cwd=cwd'),
 ("exit status ignored", 'p.returncode != 0 or res_obj', 'False or res_obj'),
 ("is_error ignored", 'res_obj.get("is_error") is True', 'False'),
 ("parse errors ignored", 'elif chk["parse_errors"]:', 'elif False:'),
 ("non-regular file read", 'if not stat.S_ISREG', 'if False and not stat.S_ISREG')]:
    assert s.count(old) == 1, name
    open(f, "w").write(s.replace(old, new)); print("%-30s %s" % (name, run()), flush=True); open(f, "w").write(s)
