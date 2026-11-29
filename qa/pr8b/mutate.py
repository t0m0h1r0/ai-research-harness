import os, shutil, subprocess, sys
A, S = "arh/__main__.py", "arh/sessionstate.py"
M = [
 (A, 'problems.append("役割が 1 つも見つからない', 'str("役割が 1 つも見つからない', "no roles -> exit 0"),
 (A, "problems = list(errors)", "problems = []", "registry errors -> exit 0"),
 (S, 'return entries, ["セッションの登録の場所が無い', 'return entries, [] and ["', "missing sessions dir silent"),
 (S, "if entry.pid is None or alive is None:", "if False:", "pid missing treated alive"),
 (S, 'base = f"登録 {n} 番目"', "base = os.path.basename(path)", "file name (pid) in output"),
 (S, "return v if isinstance(v, str) and _TOKEN.match(v) else UNKNOWN_VALUE", "return v", "free text copied (token)"),
 (S, "return v if isinstance(v, str) and _VERSION.match(v) else UNKNOWN_VALUE", "return v", "free text copied (version)"),
 (S, "return v if isinstance(v, str) and _MODEL.match(v) else UNKNOWN_VALUE", "return v", "free text copied (model)"),
 (S, "return _iso(parse_ts(v)) or UNKNOWN_VALUE", "return v", "free text copied (timestamp)"),
 (A, "os.fchmod(fd, 0o600)", "pass", "existing file mode kept"),
 (S, "if age is None:\n            res.attention = True", "if False:\n            res.attention = True", "busy without time silent"),
]
tree, scratch = sys.argv[1], sys.argv[2]
for i, (f, a, b, what) in enumerate(M):
    d = os.path.join(scratch, "m%d" % i); shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(tree, d, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    s = open(os.path.join(d, f)).read()
    if s.count(a) != 1: print("SKIP(%d) %s" % (s.count(a), what)); continue
    open(os.path.join(d, f), "w").write(s.replace(a, b))
    r = subprocess.run([sys.executable, "-m", "unittest", "tests.test_sessionstate"], cwd=d, capture_output=True, timeout=200,
                       env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    print("%-8s %s" % ("killed" if r.returncode else "SURVIVED", what)); shutil.rmtree(d)
