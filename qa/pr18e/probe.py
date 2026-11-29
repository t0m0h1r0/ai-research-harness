"""E (QA) of PR #18 (2749e50): time, the time limit, and the previous cases. Synthetic values only. cwd = the PR's tree."""
import json, os, random, subprocess, sys, tempfile, time
TREE = os.getcwd(); TOK = "gh" + "p_" + "A1b2" * 9
d = tempfile.mkdtemp(); local = os.path.join(d, "local.toml"); open(local, "w").write('forbidden = ["zz-secret-root"]\n')
def tool(*a, limit=900):
    t = time.time()
    try: rc = subprocess.run([sys.executable, "-I", os.path.join(TREE, "arh", "leakcheck.py"), "--local", local, *a], capture_output=True, timeout=limit).returncode
    except subprocess.TimeoutExpired: rc = "KILLED by the probe"
    return rc, time.time() - t
def git(r, *a): subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=1+t@users.noreply.github.com", *a], cwd=r, capture_output=True, check=True)
def repo(*versions, name="d.json"):
    r = tempfile.mkdtemp(); git(r, "init")
    for v in ("a\n",) if not versions else versions:
        open(os.path.join(r, name), "w").write(v); git(r, "add", "-A"); git(r, "commit", "--allow-empty", "-m", "m")
    return r
def push(r, *g, **k): return tool("--repo", r, *g, "push", "--range", "HEAD^..HEAD", **k)

print("== 1. a modification of a large indented JSON (every 10th number changed), token on one changed line")
for n in (20000, 80000):
    random.seed(1); data = {"series": [[i, random.random()] for i in range(n)]}
    old = json.dumps(data, indent=1)
    for row in data["series"][::10]: row[1] = random.random()
    data["series"][5000][1] = TOK
    new = json.dumps(data, indent=1)
    rc, t = push(repo(old, new)); print("%7d lines: exit %s in %.1f s" % (new.count("\n") + 1, rc, t), flush=True)
print("== 2. is --timeout honoured?")
rc, t = push(repo("x\n", "x\n" + "value 0.1234567,\n" * 1500000), "--timeout", "2", limit=300)
print("1.5e6 added lines (%d MB), --timeout 2: exit %s after %.1f s" % (25, rc, t), flush=True)
for n in (50000, 100000, 200000):
    rc, t = push(repo("x\n", "x\n" + "a" * n + "\n"), "--timeout", "2", limit=600)
    print("one line of %6d letters, --timeout 2: exit %s after %.1f s" % (n, rc, t), flush=True)
    if rc == "KILLED by the probe" or t > 100: break
print("== 3. moved / replaced lines")
for label, a, b in (("token replaces a line", "a\nb\n", "a\n%s\n" % TOK), ("second copy of a token line already there", "%s\n" % TOK, "%s\n%s\n" % (TOK, TOK)),
                    ("lines only reordered", "%s\nb\n" % TOK, "b\n%s\n" % TOK)):
    print("%-44s exit %s" % (label, push(repo(a, b))[0]))
