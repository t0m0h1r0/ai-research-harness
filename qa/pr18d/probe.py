"""E (QA) of PR #18 (761933a): new blob-reading path. Synthetic values only. cwd = the PR's tree."""
import json, os, random, subprocess, sys, tempfile, time, zlib
TREE = os.getcwd(); TOK = ("gh" + "p_" + "A1b2" * 9).encode()
d = tempfile.mkdtemp(); local = os.path.join(d, "local.toml"); open(local, "w").write('forbidden = ["zz-secret-root"]\n')
def tool(*a, timeout=600):
    p = subprocess.run([sys.executable, "-I", os.path.join(TREE, "arh", "leakcheck.py"), "--local", local, *a], capture_output=True, timeout=timeout)
    return p.returncode
def git(r, *a): return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=1+t@users.noreply.github.com", "-c", "init.defaultBranch=main", *a], cwd=r, capture_output=True, check=True)
def repo():
    r = tempfile.mkdtemp(); git(r, "init"); open(os.path.join(r, "a"), "w").write("a\n"); git(r, "add", "-A"); git(r, "commit", "-m", "base"); return r
def commit(r, files):
    for n, b in files.items(): open(os.path.join(os.fsencode(r), n), "wb").write(b)
    git(r, "add", "-A"); git(r, "commit", "-m", "m")
def push(r): return tool("--repo", r, "push", "--range", "HEAD^..HEAD")

print("== 1. a compressed binary without a NUL byte (a small PDF with a FlateDecode stream)")
for salt in range(20000):
    z = zlib.compress(b"note %d " % salt + TOK, 9)
    pdf = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj\n<</Filter/FlateDecode>>\nstream\n" + z + b"\nendstream\nendobj\n%%EOF\n"
    if b"\0" not in pdf: break
r = repo(); commit(r, {b"fig.pdf": pdf}); print("push exit %d | files exit %d (0 = passed as clean)" % (push(r), tool("files", os.path.join(r, "fig.pdf"))))
r = repo(); commit(r, {b"fig.pdf": pdf + b"\0"}); print("control (same + one NUL): push exit %d" % push(r))

print("== 2. two file names that differ only in non-UTF-8 bytes")
r = repo(); commit(r, {b"k\xfe.txt": TOK + b"\n", b"k\xff.txt": b"clean\n"}); print("token in one of them: push exit %d" % push(r))
r = repo(); commit(r, {b"k\xfe.txt": TOK + b"\n"}); print("control (that file alone): push exit %d" % push(r))

print("== 3. time to check a modification of a large indented JSON (every 10th number changed)")
for n in (5000, 20000, 40000):
    random.seed(1); data = {"series": [[i, random.random()] for i in range(n)]}
    r = repo(); commit(r, {b"d.json": json.dumps(data, indent=1).encode()})
    for row in data["series"][::10]: row[1] = random.random()
    commit(r, {b"d.json": json.dumps(data, indent=1).encode()})
    lines = json.dumps(data, indent=1).count("\n") + 1
    t = time.time()
    try: rc = push(r)
    except subprocess.TimeoutExpired: rc = "TIMEOUT"
    t1 = time.time() - t
    t = time.time(); git(r, "show", "--unified=0", "HEAD"); t2 = time.time() - t
    print("%7d lines (%.1f MB): exit %s, %6.1f s (git show of the same commit: %.2f s)" % (lines, os.path.getsize(os.path.join(r, "d.json")) / 1e6, rc, t1, t2), flush=True)
