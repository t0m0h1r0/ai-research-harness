import subprocess, sys
def run():
    try:
        p = subprocess.run([sys.executable, "-u", "-m", "unittest", "tests.test_repos", "tests.test_deploy_system", "tests.test_verify"], capture_output=True, text=True, timeout=240)
    except subprocess.TimeoutExpired:
        return "timeout (detected)"
    return "pass (SURVIVED)" if p.returncode == 0 else "fail (killed)"
R, D, V = "arh/repos.py", "arh/deploy.py", "arh/verify.py"
for name, f, old, new in [
 ("no-op control", R, 'rep["status"] = "partial"', 'rep["status"] = "partial"'),
 ("not partial", R, 'rep["status"] = "partial"', 'pass'),
 ("partial not counted", D, ' and not report["partial"]', ''),
 ("deps without the role lock", R, "with _hold(runner, r):         #", "if True:         #"),
 ("existing clone: URL not compared", R, 'if p.stdout.strip() != url:', 'if False:'),
 ("other author accepted", R, 'if got.returncode == 0 and got.stdout.strip() not in ("", author[1]):', 'if False:'),
 ("other hook overwritten", R, "if c.returncode == 1:", "if False:"),
 ("pip without --require-hashes", R, '"--require-hashes", "-r"', '"-r"'),
 ("mark not compared", R, "m.stdout.strip() == mark", "True"),
 ("broken interpreter accepted", R, "if ok.returncode == 0:", "if True:"),
 ("head not recorded", R, '{"head": head,', '{"head": None,'),
 ("clean always True", R, '(not st.stdout.strip()) if st.returncode == 0 else None', 'True'),
 ("dirty not marked in (e)", V, '("" if not (st.stdout or "").strip() else "、未コミットの変更あり")', '""'),
 ("repos failure continues", D, 'if bad:\n            raise DeployError(bad[0]["stage"]', 'if False:\n            raise DeployError(bad[0]["stage"]')]:
    s = open(f).read()
    if s.count(old) < 1: print("%-34s NOT FOUND" % name); continue
    open(f, "w").write(s.replace(old, new, 1)); print("%-34s %s" % (name, run()), flush=True); open(f, "w").write(s)
