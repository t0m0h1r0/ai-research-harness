"""E: safety conditions of PR 59 broken one at a time; deploy/admin tests inside sandbox2.sh."""
import os, shutil, subprocess, sys
repo, here = sys.argv[1], os.path.dirname(os.path.abspath(__file__))
D, M, Ts = "arh/deploy.py", "arh/__main__.py", "tests/test_deploy_system.py"
CASES = [
    ("dry-run admin run as apply", D, "_admin_stage(report, stage, admin_fn(cfg, True, system_root, **admin_kw), dry=True)", "_admin_stage(report, stage, admin_fn(cfg, False, system_root, **admin_kw), dry=True)"),
    ("verification not required for the timer", D, '        if out["ready_to_start"]:\n', "        if True:\n"),
    ("first admin call enables the timer", D, '**{**admin_kw, "enable_timer": False})\n        _admin_stage', '**{**admin_kw, "enable_timer": enable_timer})\n        _admin_stage'),
    ("admin before the layout is verified", D, "        if not arep.get(\"ok\"):\n            raise DeployError(\"admin\", _admin_problems(arep))\n    out = _finish", "    out = _finish"),
    ("CLI: --enable-timer with --prefix accepted", M, "if not a.system and (a.enable_timer or", "if not a.system and (False or"),
    ("net on _run_admin not installed", Ts, "    for target, attr, fn in ((dp, \"_run_admin\", no_admin), (ad.subprocess, \"run\", no_run)):", "    for target, attr, fn in ((ad.subprocess, \"run\", no_run),):"),
    ("net on the admin commands not installed", Ts, "    for target, attr, fn in ((dp, \"_run_admin\", no_admin), (ad.subprocess, \"run\", no_run)):", "    for target, attr, fn in ((dp, \"_run_admin\", no_admin),):"),
    ("control: no change", D, "def _admin_stage", "def _admin_stage"),
]
for name, f, a, b in CASES:
    d = os.path.join(here, "m"); shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(repo, d, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    p = os.path.join(d, f); s = open(p).read(); assert s.count(a) == 1, (name, s.count(a)); open(p, "w").write(s.replace(a, b))
    r = subprocess.run([os.path.join(here, "sandbox2.sh"), d, "python3", "-m", "unittest", "tests.test_deploy_system", "tests.test_admin"],
                       capture_output=True, text=True, timeout=300)
    o = r.stdout + r.stderr
    ex = next((l for l in r.stdout.splitlines() if l.startswith("--- exit")), "?")
    print("%-9s %-48s (%s)" % ("SURVIVED" if "OK" in o.splitlines() else "killed", name, ex), flush=True)
shutil.rmtree(os.path.join(here, "m"), ignore_errors=True)
