"""E: the new conditions of PR 43 broken one at a time; tests.test_admin inside sandbox.sh."""
import os, shutil, subprocess, sys
repo, here = sys.argv[1], os.path.dirname(os.path.abspath(__file__))
CASES = [
    ("role unit gets the given path again", 'reps = {"@PYTHON@": real_python(python), "@TOOL@": tool, "@PROFILE@": os.path.join(conf, "profile.toml"),\n            "@LOCAL@": local', 'reps = {"@PYTHON@": python, "@TOOL@": tool, "@PROFILE@": os.path.join(conf, "profile.toml"),\n            "@LOCAL@": local'),
    ("dispatch unit gets the given path again", 'reps = {"@PYTHON@": real_python(python), "@TOOL@": tool, "@PROFILE@": os.path.join(conf, "profile.toml"),\n            "@LOCAL@": os.path', 'reps = {"@PYTHON@": python, "@TOOL@": tool, "@PROFILE@": os.path.join(conf, "profile.toml"),\n            "@LOCAL@": os.path'),
    ("venv python accepted", "    if _is_venv_python(python):\n", "    if False:\n"),
    ("parents of the real path not checked", '    bad += [f"解釈系の上の階層 {x}" for x in _parents_real(exe, uid)]\n', ""),
    ("real file's own mode not checked", "        if st_.st_uid != uid or st_.st_mode & 0o022:\n            bad.append(f\"解釈系 {exe}", "        if False:\n            bad.append(f\"解釈系 {exe}"),
    ("control: no change", "ADMIN_GROUPS = {", "ADMIN_GROUPS = {"),
]
for name, a, b in CASES:
    d = os.path.join(here, "m"); shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(repo, d, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    p = os.path.join(d, "arh/admin.py"); s = open(p).read(); assert s.count(a) == 1, name; open(p, "w").write(s.replace(a, b))
    r = subprocess.run([os.path.join(here, "sandbox.sh"), d, "python3", "-m", "unittest", "tests.test_admin"],
                       capture_output=True, text=True, timeout=300)
    print("%-9s %-42s (%s)" % ("SURVIVED" if "OK" in (r.stdout + r.stderr).splitlines() else "killed", name,
                              next((l for l in r.stdout.splitlines() if l.startswith("--- exit")), "?")))
shutil.rmtree(os.path.join(here, "m"), ignore_errors=True)
