"""E (QA) of PR #18 (c0c2b4b): binary handling. Synthetic values only. cwd = the PR's tree."""
import os, subprocess, sys, tempfile, zlib, struct
TREE = os.getcwd(); TOK = ("gh" + "p_" + "A1b2" * 9).encode()
d = tempfile.mkdtemp(); local = os.path.join(d, "local.toml"); open(local, "w").write('forbidden = ["zz-secret-root"]\n')
def chunk(k, b): return struct.pack(">I", len(b)) + k + b + struct.pack(">I", zlib.crc32(k + b) & 0xffffffff)
SIG = b"\x89PNG\r\n\x1a\n"; IHDR = chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)); IDAT = zlib.compress(b"\0\0\0\0"); END = chunk(b"IEND", b"")
def png(*mid, idat=IDAT): return SIG + IHDR + b"".join(mid) + chunk(b"IDAT", idat) + END
def tool(*a, cwd=TREE):
    p = subprocess.run([sys.executable, "-I", os.path.join(TREE, "arh", "leakcheck.py"), "--local", local, *a], capture_output=True, cwd=cwd)
    return p.returncode, TOK in p.stdout + p.stderr
print("== files mode (exit 0 = passed as clean)")
for label, data in (("clean PNG", png()), ("token in a tEXt chunk (control)", png(chunk(b"tEXt", b"k\0" + TOK))),
                    ("token in a PLTE chunk (raw bytes)", png(chunk(b"PLTE", TOK[:39]))),
                    ("token raw in IDAT after the end of the zlib stream", png(idat=IDAT + TOK)),
                    ("token raw in a tIME chunk", png(chunk(b"tIME", TOK))), ("token appended after IEND", png() + TOK)):
    p = os.path.join(d, "f.png"); open(p, "wb").write(data); rc, printed = tool("files", p)
    print("%-58s exit %d" % (label, rc))
print("== a binary that enters only through a merge commit (push)")
def git(r, *a): return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=1+t@users.noreply.github.com", "-c", "init.defaultBranch=main", *a], cwd=r, capture_output=True, text=True)
for label, content in (("unknown binary with a token, added in the merge commit", b"\0\1" + TOK), ("same file added in an ordinary commit (control)", b"\0\1" + TOK)):
    r = tempfile.mkdtemp(); git(r, "init")
    def commit(n, t, m): open(os.path.join(r, n), "w").write(t); git(r, "add", "-A"); git(r, "commit", "-m", m)
    commit("a", "a\n", "base"); git(r, "checkout", "-b", "side"); commit("s", "s\n", "side"); git(r, "checkout", "main"); commit("m", "m\n", "main")
    if "merge commit" in label:
        git(r, "merge", "--no-commit", "side"); open(os.path.join(r, "x.bin"), "wb").write(content); git(r, "add", "-A"); git(r, "commit", "-m", "merge")
    else:
        open(os.path.join(r, "x.bin"), "wb").write(content); git(r, "add", "-A"); git(r, "commit", "-m", "plain")
    rc, printed = tool("--repo", r, "push", "--range", "HEAD^1..HEAD")
    print("%-58s exit %d" % (label, rc))
    if "merge commit" in label: print("   git show of the merge:", [l for l in git(r, "show", "--format=", "--unified=0", "HEAD").stdout.splitlines()][:4])
