import os, shutil, subprocess, sys
L, R, H = "arh/leakcheck.py", "arh/leak_rules.toml", "arh/hooks/pre-push"
M = [
 (R, "pattern = '(?:ghp|gho|ghu|ghs|ghr)_", "pattern = '\\b(?:ghp|gho|ghu|ghs|ghr)_", "word boundary back (token)"),
 (R, "pattern = '(?:session|cse)_[0-9A-Za-z]{16,}'", "pattern = '\\b(?:session|cse)_[0-9A-Za-z]{16,}\\b'", "word boundary back (session id)"),
 (L, 'return Rule("forbidden-value", re.compile(alts))', 'return Rule("forbidden-value", re.compile(rf"(?<![A-Za-z0-9_])(?:{alts})(?![A-Za-z0-9_])"))', "forbidden value boundary back"),
 (L, 'p = _Parser(prog="leakcheck")', 'p = argparse.ArgumentParser(prog="leakcheck")', "argparse echo back (top)"),
 (L, 'if not forbidden and a.mode in ("push", "pre-push") and not a.allow_no_local:', 'if False:', "push without local list passes"),
 (H, "exec python3 -I ", "exec python3 ", "hook without -I"),
 (H, "  exit 2\nfi", "  exit 0\nfi", "tool missing passes"),
 (L, '"--no-textconv", ', "", "textconv allowed"),
]
tree, scratch = sys.argv[1], sys.argv[2]
for i, (f, a, b, what) in enumerate(M):
    d = os.path.join(scratch, "k%d" % i); shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(tree, d, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    s = open(os.path.join(d, f)).read()
    if s.count(a) != 1: print("SKIP(%d) %s" % (s.count(a), what)); continue
    open(os.path.join(d, f), "w").write(s.replace(a, b))
    r = subprocess.run([sys.executable, "-m", "unittest", "tests.test_leakcheck"], cwd=d, capture_output=True, timeout=250,
                       env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    print("%-8s %s" % ("killed" if r.returncode else "SURVIVED", what)); shutil.rmtree(d)
