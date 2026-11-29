"""E: safety conditions of PR 44 broken one at a time; the two test files run inside sandbox2.sh (real "/" read-only).
"tried to write the real /" = the run printed a read-only file system error."""
import os, shutil, subprocess, sys
repo, here = sys.argv[1], os.path.dirname(os.path.abspath(__file__))
D, A, Ts = "arh/deploy.py", "arh/admin.py", "tests/test_deploy_system.py"
CASES = [
    ("dispatch unit gets the given path (E on PR 43)", A, '"@PYTHON@": python or real_python("/usr/bin/python3"), "@TOOL@": tool, "@PROFILE@": os.path.join(conf, "profile.toml"),\n            "@LOCAL@": os.path', '"@PYTHON@": "/other/python3", "@TOOL@": tool, "@PROFILE@": os.path.join(conf, "profile.toml"),\n            "@LOCAL@": os.path'),
    ("interpreter file's own mode not checked (E on PR 43)", A, "        if st_.st_uid != uid or st_.st_mode & 0o022:\n            bad.append(f\"解釈系 {exe}", "        if False:\n            bad.append(f\"解釈系 {exe}"),
]
for name, f, a, b in CASES:
    d = os.path.join(here, "m"); shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(repo, d, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    p = os.path.join(d, f); s = open(p).read(); assert s.count(a) == 1, (name, s.count(a)); open(p, "w").write(s.replace(a, b))
    r = subprocess.run([os.path.join(here, "sandbox2.sh"), d, "python3", "-m", "unittest", "tests.test_admin", "tests.test_deploy_system"],
                       capture_output=True, text=True, timeout=300)
    o = r.stdout + r.stderr
    ro = sorted({l.strip()[:110] for l in o.splitlines() if ("Read-only file system" in l or "読み込み専用" in l)})
    ex = next((l for l in r.stdout.splitlines() if l.startswith("--- exit")), "?")
    print("%-9s %-60s (%s)" % ("SURVIVED" if "OK" in o.splitlines() else "killed", name, ex), flush=True)
    for l in ro[:3]:
        print("          tried to write the real / :", l)
shutil.rmtree(os.path.join(here, "m"), ignore_errors=True)
