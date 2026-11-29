"""E (QA): mutations of arh/deploy.py (ba32ad7). Usage: python mutate.py <tree> <scratch>"""
import os, shutil, subprocess, sys
D = "arh/deploy.py"
C = "arh/config.py"
M = [
 ('        if bad:\n            stage("preflight", FAILED_S', '        if False:\n            stage("preflight", FAILED_S', "preflight failures ignored"),
 ('if c.result in (_doctor.FAIL, _doctor.UNKNOWN)]', 'if c.result in (_doctor.FAIL,)]', "preflight: UNKNOWN passes"),
 ('if probs:\n        raise DeployError("prefix", probs)', 'if False:\n        raise DeployError("prefix", probs)', "prefix problems ignored"),
 ('    if conflicts:\n        raise DeployError("inspect", conflicts)', '    if False:\n        raise DeployError("inspect", conflicts)', "conflicts ignored"),
 ('if data != it.content:', 'if False:', "different content = same"),
 ('os.link(tmp, it.path)', 'os.replace(tmp, it.path)', "file creation overwrites"),
 ('        os.fsync(f.fileno())\n', '        pass\n', "no fsync"),
 ('if pid.isdigit() and _ss.pid_alive(int(pid)) is False:', 'if pid.isdigit():', "live temp removed"),
 ('    if after:\n        stage("layout", FAILED_S', '    if False:\n        stage("layout", FAILED_S', "verify mismatch ignored"),
 ('all_pass = all(x["result"] == PASS_V for x in v)', 'all_pass = all(x["result"] != FAIL_V for x in v)', "NOT RUN / MISSING count as pass"),
 ('report["ready_to_start"] = all_pass and not dry_run and not report["not_implemented"]', 'report["ready_to_start"] = all_pass and not dry_run', "ready despite unimplemented stages"),
 ('DENY_BASH = ["Bash(pkill:*)", "Bash(killall:*)"]', 'DENY_BASH = ["Bash(pkill:*)"]', "killall allowed"),
 ('    if rp == "/":', '    if False:', "prefix / allowed"),
 ('    if _real(home) == rp or _real(home).startswith(rp.rstrip("/") + "/"):', '    if False:', "prefix containing home allowed"),
 ('    if pc:\n        step("plan", False, pc)', '    if False:\n        step("plan", False, pc)', "plan conflicts ignored"),
 ('        if n in seen:\n', '        if False:\n', "plan duplicates ignored"),
 ('            if a != b and a.startswith(b + "/"):', '            if False:', "role dir containment ignored"),
 ('        if not n.startswith(prefix.rstrip("/") + "/"):', '        if False:', "outside-prefix plan items allowed"),
 ('    if len(set(wds)) != len(wds):', '    if False:', "config: shared workdir allowed"),
 ('_str(re.compile(r"^[a-z0-9][a-z0-9_-]{0,30}$"), "単一の名前（英小文字・数字・_・-）")', 'None', "config: any workdir"),
 ('            if a < b and (norm[a] == norm[b]', '            if False and (norm[a] == norm[b]', "config: deploy places may overlap"),
 ('        if not os.path.isabs(dep[k]) or ".." in dep[k].split("/"):', '        if False:', "config: relative / .. allowed"),
 ('            if not e.cwd:\n', '            if False:\n', "session without cwd ignored"),
 ('        parents += [Item("dir", q, 0o755', '        parents += [Item("dir", q, 0o700', "parent mode changed"),
 ('CREATE, SAME, CONFLICT = ', 'CREATE, SAME, CONFLICT =  ', "(control: no-op, must survive)"),
]
tree, scratch = sys.argv[1], sys.argv[2]
for i, (a, b, what) in enumerate(M):
    d = os.path.join(scratch, "k%d" % i); shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(tree, d, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    f = D if a in open(os.path.join(d, D)).read() else C
    s = open(os.path.join(d, f)).read()
    if s.count(a) != 1: print("SKIP(%d) %s" % (s.count(a), what)); continue
    open(os.path.join(d, f), "w").write(s.replace(a, b))
    try:
        r = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], cwd=d, capture_output=True, timeout=200)
        st = "killed" if r.returncode else "SURVIVED"
    except subprocess.TimeoutExpired:
        st = "TIMEOUT"
    print("%-8s %s" % (st, what), flush=True); shutil.rmtree(d)
