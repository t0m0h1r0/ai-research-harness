"""E: new conditions of PR 32 broken one at a time; tests/test_job.py with a time limit."""
import os, shutil, subprocess, sys
repo, work = sys.argv[1], sys.argv[2]
CASES = [
    ("write all SHAs before reading (old deadlock)", "        writer.start()\n", "        writer.run()\n"),
    ("venv of the interpreter not looked at", "        if v and v not in out:\n", "        if False:\n"),
    ("sys.path not asked", 'if argv and os.path.basename(argv[0]).startswith("python"):', "if False:"),
    (".pth not read", "        for venv in venvs:\n            for pat in", "        for venv in []:\n            for pat in"),
    ("entries inside the venv counted again", "return not any(rp == os.path.realpath(v)", "return not any(False and rp == os.path.realpath(v)"),
    ("venv interpreter rewritten to the snapshot", "                run_argv[0] = abs0      #", "                pass      #"),
    ("missing command not refused", '            elif "/" in a0 and not os.path.exists(', '            elif False and not os.path.exists('),
    ("--fresh does not keep the outputs", "                if os.path.lexists(state.out(jid)):", "                if False:"),
    ("relative interpreter not resolved", 'abs0 = os.path.abspath(os.path.join(cwd, a0)) if ("/" in a0 and not os.path.isabs(a0)) else a0', "abs0 = a0"),
    ("control: no change", "THREAD_VARS = (", "THREAD_VARS = ("),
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
