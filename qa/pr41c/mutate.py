"""E: safety conditions of PR 41 broken one at a time; tests.test_admin run inside sandbox.sh."""
import os, shutil, subprocess, sys
repo, here = sys.argv[1], os.path.dirname(os.path.abspath(__file__))
R, A = "arh/units/50-arh.rules", "arh/admin.py"
CASES = [
    ("timer enabled without the flag", A, "    if enable_timer:\n", "    if True:\n"),
    ("polkit: verb condition dropped", R, 'verb == "start" && ', ""),
    ("polkit: user condition dropped", R, ' && subject.user == "arh-orch"', ""),
    ("polkit: any unit", R, "&& unit && /^arh-role@[a-z0-9][a-z0-9-]*\\.service$/.test(unit)", ""),
    ("polkit: every other action returns YES", R, "    }\n});", "    }\n    return polkit.Result.YES;\n});"),
    ("--no-lease always passed", A, '" --no-lease" if no_lease else ""', '" --no-lease"'),
    ("disable does nothing", A, '    elif disable_timer:\n        _cmd', '    elif False:\n        _cmd'),
    ("is-enabled through sysx.run again", A, 'p = sysx.call(["systemctl", "is-enabled"', 'p = sysx.run(["systemctl", "is-enabled"'),
    ("alternate root asks the real machine", A, 'if sysx.root != "/" and not sysx.fake:\n        now', 'if False:\n        now'),
    ("control: no change", A, "JUDGE_USER = \"arh-orch\"", "JUDGE_USER = \"arh-orch\""),
]
for name, f, a, b in CASES:
    d = os.path.join(here, "m"); shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(repo, d, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    p = os.path.join(d, f); s = open(p).read(); assert s.count(a) == 1, name; open(p, "w").write(s.replace(a, b))
    r = subprocess.run([os.path.join(here, "sandbox.sh"), d, "python3", "-m", "unittest", "tests.test_admin"],
                       capture_output=True, text=True, timeout=300)
    out = r.stdout.splitlines()
    print("%-9s %-42s (%s)" % ("SURVIVED" if "OK" in (r.stdout + r.stderr).splitlines() else "killed", name,
                              next((l for l in out if l.startswith("--- exit")), "?")))
shutil.rmtree(os.path.join(here, "m"), ignore_errors=True)
