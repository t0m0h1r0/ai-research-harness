"""E: new conditions of PR 42 broken one at a time; tests/test_job.py with a time limit."""
import os, shutil, subprocess, sys
repo, work = sys.argv[1], sys.argv[2]
CASES = [
    ("VIRTUAL_ENV not checked on its own", "live = (src.editable_installs(env, None) + sum(", "live = (0 + sum("),
    ("candidates not checked", "sum(src.editable_installs(env, [c]) for c in cands) if src else 0)", "0 if src else 0)"),
    ("any python* name is executed", "if argv and PYTHON_NAME.match(os.path.basename(argv[0])):", 'if argv and os.path.basename(argv[0]).startswith("python"):'),
    ("restore only on a refusal", "            except BaseException:\n                # --fresh", "            except JobError:\n                # --fresh"),
    ("only a bare -c", 'a.startswith("-") and not a.startswith("--") and "c" in a[1:]), None)', 'a == "-c"), None)'),
    ("no split at separators", 're.split(r"[;&|()]+", w)', '[w]'),
    ("no wrappers", "        if base in WRAPPERS:\n", "        if False:\n"),
    ("env -S skipped", 'if rest[i] in ("-S", "--split-string") and i + 1 < len(rest):', "if False:"),
    ("shell string reported complete", "                complete = False\n", "                pass\n"),
    ("control: no change", "SHELLS = (", "SHELLS = ("),
]
for name, a, b in CASES:
    d = os.path.join(work, "m"); shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(repo, d, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    p = os.path.join(d, "arh/job.py"); s = open(p).read(); assert s.count(a) == 1, name; open(p, "w").write(s.replace(a, b))
    try:
        r = subprocess.run([sys.executable, "-m", "unittest", "tests.test_job"], cwd=d, capture_output=True, text=True, timeout=200)
        v = "SURVIVED" if r.returncode == 0 else "killed"
    except subprocess.TimeoutExpired:
        v = "killed (timeout)"
    print("%-17s %s" % (v, name), flush=True)
shutil.rmtree(os.path.join(work, "m"), ignore_errors=True)
