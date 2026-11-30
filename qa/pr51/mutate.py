"""E: conditions of PR 51 broken one at a time; tests/test_dispatch.py with a time limit."""
import os, shutil, subprocess, sys
repo, work = sys.argv[1], sys.argv[2]
CASES = [
    ("a start in the same second not counted", "if t is not None and t >= at:", "if t is not None and t > at:"),
    ("start request written after systemctl start", "                write_json(paths.launch(r), {\"at\": iso(now), \"attempts\": attempts, \"reported\": None}, mode=0o644)\n", ""),
    ("attempts of a confirmed request carried on", '(h["attempts"] if h and not h["started"] else 0) + 1', '(h["attempts"] if h else 0) + 1'),
    ("unparsable time in the launch file read as 1 attempt", '"attempts": attempts if at is not None else HANDOFF_MAX', '"attempts": attempts'),
    ("handoff removed even in dry-run", "                if not dry_run:       # dry-run は何も書かない・消さない\n", "                if True:\n"),
    ("pending without time accepted", "if isinstance(d, dict) and at is not None and now - ttl <= at <= now + 60:", "if isinstance(d, dict) and (at is None or now - ttl <= at <= now + 60):"),
    ("control: no change", "HANDOFF_MAX = 3", "HANDOFF_MAX = 3"),
]
for name, a, b in CASES:
    d = os.path.join(work, "m"); shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(repo, d, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    p = os.path.join(d, "arh/dispatch.py"); s = open(p).read(); assert s.count(a) == 1, (name, s.count(a)); open(p, "w").write(s.replace(a, b))
    try:
        r = subprocess.run([sys.executable, "-m", "unittest", "tests.test_dispatch"], cwd=d, capture_output=True, text=True, timeout=200)
        v = "SURVIVED" if r.returncode == 0 else "killed"
    except subprocess.TimeoutExpired:
        v = "killed (timeout)"
    print("%-17s %s" % (v, name), flush=True)
shutil.rmtree(os.path.join(work, "m"), ignore_errors=True)
