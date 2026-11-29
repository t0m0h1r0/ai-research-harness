"""E (QA): a token that REPLACES an existing line (not a pure insert). cwd = the PR's tree."""
import os, subprocess, sys, tempfile
sys.path.insert(0, "."); from arh import leakcheck as L
TOK = "gh" + "p_" + "A1b2" * 9
r = tempfile.mkdtemp()
def git(*a): subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=1+t@users.noreply.github.com", *a], cwd=r, capture_output=True, check=True)
git("init")
for text in ("a\nb\nc\n", "a\n%s\nc\n" % TOK):
    open(os.path.join(r, "f"), "w").write(text); git("add", "-A"); git("commit", "-m", "m")
head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=r, capture_output=True, text=True).stdout.strip()
print("findings on the replaced line:", len(L.scan_commits([head], L.load_rules(), r)), "(the PR's code; expected >= 1)")
