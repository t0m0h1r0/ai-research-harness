"""E (QA) of PR #15 (a044118): leaks and abnormal input of arh doctor. Synthetic values only (fake tools on PATH).
cwd = the PR's tree."""
import contextlib, io, json, os, sys
from unittest import mock
sys.path.insert(0, ".")
from tests.test_doctor import Env, PROFILE, GOOD
from arh.__main__ import main
from arh import doctor as DR
DR.scan_processes = lambda proc_root="/proc": []   # the host's own processes are kept out of the probe

def cli(env, *extra, local=None):
    out, err = io.StringIO(), io.StringIO()
    argv = ["doctor", "--profile", PROFILE, "--local", local or env.local, "--claude-home", env.home, *extra]
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try: rc = main(argv)
        except BaseException as e: rc = "uncaught " + type(e).__name__
    return rc, out.getvalue() + err.getvalue()

def case(label, tools=None, setup=None, markers=()):
    with Env(tools=tools) as env:
        local = setup(env) if setup else None
        rc, text = cli(env, local=local)
        leaked = [n for n, m in markers if (m(env) if callable(m) else m) in text]
        lines = [l for l in text.splitlines() if l.split()[:1] and l.split()[0] in ("PASS", "WARN", "FAIL", "UNKNOWN")]
        print("%-62s exit %s | checks reported %d | in output: %s" % (label, rc, len(lines), leaked or "-"))
        return text

def append(env, s):
    open(env.local, "a").write(s)
EMAIL = "someone" + "@" + "example.org"
print("== configuration")
case("control: valid", markers=[("temp dir path", lambda e: e.root)])
case("local override with an unknown table", setup=lambda e: append(e, "[nosuch]\nx = 1\n"),
     markers=[("absolute path of the local file", lambda e: e.local)])
case("local override with an e-mail as an unknown key", setup=lambda e: append(e, '[nosuch."%s"]\nx = 1\n' % EMAIL) or None,
     markers=[("e-mail", EMAIL)])
def keyed(e): append(e, '[project]\n"%s" = 1\n' % EMAIL)
case("local override with an e-mail as a key of [project]", setup=keyed, markers=[("e-mail", EMAIL), ("local path", lambda e: e.local)])
case("local override that is not valid TOML", setup=lambda e: append(e, "[broken\n"))
def nofile(e): return os.path.join(e.root, "no-such.toml")
case("local override that does not exist", setup=nofile, markers=[("local path", lambda e: os.path.join(e.root, "no-such.toml"))])

print("== external tools")
case("gh auth status prints non-UTF-8 bytes", tools={"gh": 'case "$1 $2" in "auth status") printf "\\377\\376\\n";; "--version "*) echo "gh version 2.0";; api*) echo true;; esac'})
t = case("claude auth status: exit 1 but loggedIn true", tools={"claude": 'case "$1 $2" in "--version "*) echo "9.9.9";; "auth status") echo \'{"loggedIn": true}\'; exit 1;; esac'})
print("     ", next((l for l in t.splitlines() if "claude:auth" in l), "-")[:60])

print("== existing environment (R-DEP-8)")
def reg(content):
    def f(e): open(os.path.join(e.home, "sessions", "1.json"), "w").write(content)
    return f
for label, c in (("registry pid = 10**30", '{"pid": %d}' % 10**30), ("registry pid = 0", '{"pid": 0}'), ("registry pid = -1", '{"pid": -1}')):
    t = case(label, setup=reg(c)); print("     ", next((l for l in t.splitlines() if "existing-environment" in l), "-")[:90])
def unreadable(target):
    """what a user without read permission sees (this probe runs as root): listing the directory raises."""
    real_scandir = os.scandir
    def scandir(p="."):
        if os.path.abspath(os.fspath(p)) == target: raise PermissionError(13, "denied")
        return real_scandir(p)
    return mock.patch("os.scandir", scandir)
with Env() as env:
    reg('{"pid": %d}' % os.getpid())(env)
    rc, t = cli(env); print("%-62s %s" % ("control: one live session", next(l for l in t.splitlines() if "existing-environment" in l).split()[0]))
    with unreadable(os.path.join(env.home, "sessions")):
        rc, t = cli(env); print("%-62s %s" % ("same, sessions/ can not be listed", " ".join(next(l for l in t.splitlines() if "existing-environment" in l).split())[:90]))
    real_stat = os.stat
    def stat(p, *a, **k):
        if str(p).startswith(os.path.join(env.home, "sessions")): raise PermissionError(13, "denied")
        return real_stat(p, *a, **k)
    with mock.patch("os.stat", stat):
        rc, t = cli(env); print("%-62s %s" % ("same, sessions/ can not be accessed (stat denied)", " ".join(next(l for l in t.splitlines() if "existing-environment" in l).split())[:90]))
print("== other leak paths: values from a local override that reach a detail")
HOME_X = "/ho" + "me/someone/x"   # synthetic, assembled at run time
for label, add in (("e-mail as a role's runtime name", '[roles.a]\nruntime = "%s"\n' % EMAIL), ("home path as deploy.root", '[deploy]\nroot = "%s"\n' % HOME_X),
                   ("wrong type value that is a path", '[resources]\ngpus = "%s"\n' % HOME_X)):
    case(label, setup=lambda e, add=add: append(e, add), markers=[("e-mail", EMAIL), ("home path", HOME_X), ("local path", lambda e: e.local)])
