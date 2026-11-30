"""E: PR 62 69179e3 — the REAL Runner (real lookup of runuser, real Popen), only the user name mapped to nobody and the
argv made harmless; role lock; timeout with a grandchild that ignores SIGTERM. sandbox2.sh only."""
import os, subprocess, sys, tempfile, time
sys.path.insert(0, ".")
from arh import verify as V, dispatch as dp
assert os.statvfs("/").f_flag & os.ST_RDONLY
os.environ.update(CLAUDE_CODE_OAUTH_TOKEN="fake-root-token", ANTHROPIC_API_KEY="fake-root-key", GH_TOKEN="fake-gh")
t = tempfile.mkdtemp(); os.chmod(t, 0o755); open(t + "/role-x", "w").close()
real = subprocess.Popen
def popen(argv, **k):
    assert argv[0] == "/usr/sbin/runuser" and argv[2] == "arh-x", argv[:3]
    return real([argv[0], "-u", "nobody", *argv[3:]], **k)
r = V.Runner(home=lambda r: "/tmp", locks=t, popen=popen)
p = r.as_role("x", ["/bin/sh", "-c", "env | sort; pwd"], None, 30); print("rc", p.returncode, p.stderr.strip()[:80]); print(p.stdout)
print("== role lock held by someone else")
with dp.try_lock(t + "/role-x") as got:
    assert got
    try: r.as_role("x", ["true"], None, 30); print("ran (BAD)")
    except V.RoleBusy: print("RoleBusy")
os.unlink(t + "/role-x")
try: r.as_role("x", ["true"], None, 30); print("ran (BAD)")
except V.RoleLockMissing: print("RoleLockMissing")
open(t + "/role-x", "w").close()
print("== timeout 1s, grace 5s")
for name, script in (("child obeys SIGTERM", "sleep 15"), ("grandchild ignores SIGTERM", "sh -c 'trap \"\" TERM; sleep 15' & wait")):
    a = time.time()
    try: r.as_role("x", ["/bin/sh", "-c", script], None, 1); print(name, "no timeout (BAD)")
    except subprocess.TimeoutExpired: print("%-28s returned after %.1f s" % (name, time.time() - a))
