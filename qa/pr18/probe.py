"""E (QA) probes of PR #18 (3b7b0d4). Synthetic values only, assembled at run time. cwd = the PR's tree.
Prints, per probe, the exit status and whether the value appears in stdout/stderr -- never the value itself."""
import json, os, subprocess, sys, tempfile
TREE = os.getcwd()
TOK = "gh" + "p_" + "A1b2" * 9
SID = "sess" + "ion_" + "01Ab" * 6
HOST = "gpubox" + "-77"
ENV = dict(os.environ, PYTHONPATH=TREE, PYTHONDONTWRITEBYTECODE="1")

def cli(*args, stdin=None, cwd=None, env=ENV):
    p = subprocess.run([sys.executable, "-m", "arh.leakcheck", *args], input=stdin, capture_output=True, text=True,
                       cwd=cwd or TREE, env=env)
    return p.returncode, p.stdout + p.stderr

def show(label, rc, out, value):
    print("%-72s exit %d | value printed: %s" % (label, rc, value in out))

d = tempfile.mkdtemp()
local = os.path.join(d, "local.toml")
open(local, "w").write('forbidden = ["%s"]\n' % HOST)

print("== the tool itself: can a value reach its own output?")
for label, args in (("value as a wrong sub-command (argparse)", [TOK]),
                    ("value as an unknown option (argparse)", ["text", "--note=" + TOK]),
                    ("value as a bad --max (argparse)", ["history", "--max", TOK])):
    show(label, *cli(*args), TOK)
for name in ("log_" + SID + ".txt", "run_" + HOST + "_1.log"):
    p = os.path.join(d, name); open(p, "w").write("x\n" + TOK + "\n")
    rc, out = cli("--local", local, "files", p)
    show("files: name = %s joined by '_' (name itself holds a value)" % ("session id" if SID in name else "forbidden value"),
         rc, out, SID if SID in name else HOST)

print("== misses: a value next to '_' or letters")
for label, text, v in (("token after '_'", "my_" + TOK, TOK), ("session id after '_'", "log_" + SID, SID),
                       ("session id followed by '_'", SID + "_trace", SID), ("forbidden value followed by '_'", HOST + "_x", HOST),
                       ("forbidden value after a letter-ending prefix", "x" + HOST, HOST), ("control: token alone", TOK, TOK),
                       ("bare host name of this machine, no local list (documented)", "host is " + os.uname().nodename.split('.')[0], None),
                       ("IPv6 address", "addr fd12:3456:789a::1", None), ("cloud / API keys of other kinds", "AKIA" + "ABCD" * 4, None)):
    rc, _ = cli("--local", local, "text", "-", stdin=text + "\n")
    print("%-72s exit %d" % (label, rc))
rc, out = cli("--local", os.devnull, "text", "-", stdin="ok\n")
rc2, out2 = cli("text", "-", stdin="ok\n", env=dict(ENV, HOME=d))
print("%-72s exit %d | %s" % ("no local forbidden list at all", rc2, json.loads(out2)["local_forbidden"][:20]))

def git(repo, *a):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=1+t@users.noreply.github.com", "-c",
                           "init.defaultBranch=main", *a], cwd=repo, capture_output=True, text=True)

print("== git: content that enters only through a merge commit")
r = tempfile.mkdtemp(); git(r, "init")
def commit(name, text, msg):
    open(os.path.join(r, name), "w").write(text); git(r, "add", "-A"); git(r, "commit", "-m", msg)
commit("f", "a\n", "base"); git(r, "checkout", "-b", "side"); commit("f", "side\n", "side")
git(r, "checkout", "main"); commit("f", "main\n", "main"); git(r, "merge", "side")
open(os.path.join(r, "f"), "w").write("resolved " + TOK + "\n"); git(r, "add", "f"); git(r, "commit", "--no-edit")
rc, out = cli("--repo", r, "push", "--range", "HEAD~1..HEAD"); show("token written while resolving a merge conflict", rc, out, TOK)
git(r, "checkout", "-b", "s2"); commit("g", "x\n", "g"); git(r, "checkout", "main"); commit("h", "y\n", "h")
git(r, "merge", "--no-commit", "s2"); open(os.path.join(r, "g"), "w").write("x\nedited in merge " + TOK + "\n")
git(r, "add", "g"); git(r, "commit", "-m", "merge s2")
rc, out = cli("--repo", r, "push", "--range", "HEAD^1..HEAD"); show("token added to one side's file inside the merge commit", rc, out, TOK)

print("== the documented pre-push hook, run in a repository other than the harness")
env = {k: v for k, v in ENV.items() if k != "PYTHONPATH"}
other = tempfile.mkdtemp(); git(other, "init")
rc, out = cli("--repo", other, "pre-push", stdin="", cwd=other, env=env)
print("%-72s exit %d | %s" % ("python3 -m arh.leakcheck from the target repository", rc, out.strip().splitlines()[-1][-50:]))
os.makedirs(os.path.join(other, "arh")); open(os.path.join(other, "arh", "__init__.py"), "w").write("")
open(os.path.join(other, "arh", "leakcheck.py"), "w").write("print('replaced checker'); raise SystemExit(0)\n")
rc, out = cli("--repo", other, "pre-push", stdin="", cwd=other, env=ENV)
print("%-72s exit %d | %s" % ("target repository contains its own arh/ (PYTHONPATH set)", rc, out.strip()[:30]))
