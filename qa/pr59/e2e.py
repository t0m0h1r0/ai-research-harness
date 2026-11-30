"""E: PR 59 — the single entry with the REAL admin stage (fake users / recorded commands) on a temp system root, and
the cases the tests fake. Run ONLY through sandbox2.sh."""
import contextlib, io, json, os, subprocess, sys, tempfile
sys.path.insert(0, ".")
from arh import deploy as dp, admin as ad, __main__ as m, doctor
import tests.test_admin as T
assert os.statvfs("/").f_flag & os.ST_RDONLY
t = tempfile.mkdtemp(); os.chmod(t, 0o755); os.makedirs(t + "/ch/sessions")
def root(n):
    r = t + "/" + n; os.makedirs(r + "/etc"); os.chmod(r, 0o755); return r
class Sys(T.FakeSys):
    pass
state = {}
def admin_real(cfg, dry_run, system_root, **kw):
    s = state.setdefault(system_root, Sys(system_root))
    return ad.run_admin(cfg, dry_run=dry_run, sysx=s, require_root=False, **kw)
def deploy(r, apply=True, **kw):
    return dp.deploy(T.PROFILE, None, None, claude_home=t + "/ch", system=True, apply=apply, system_root=r,
                     homes_fn=lambda: [], admin_fn=admin_real, **kw)
def show(label, rep):
    st = {x["stage"]: x["status"] for x in rep["stages"]}
    print("  %-48s os-users %s, scheduling %s, verification %s, ready %s%s" % (label, st["os-users"], st["scheduling"], st["verification"],
          rep["ready_to_start"], (", timer_enabled %s" % rep["timer_enabled"]) if "timer_enabled" in rep else ""))
r = root("a")
print("== 1. real admin stage through the entry")
show("apply", deploy(r, run_doctor=False))
show("apply again", deploy(r, run_doctor=False))
show("dry-run after layout", deploy(r, apply=False, run_doctor=False))
print("== 2. --enable-timer when the timer is already enabled and the verification does not pass")
s = state[r]
real = s.fake_run
def run(argv, **k):
    res = real(argv, **k)
    if argv[:2] == ["systemctl", "is-enabled"]:
        return subprocess.CompletedProcess(argv, 0, "enabled\n", "")
    return res
s.run = run
rep = deploy(r, run_doctor=False, enable_timer=True)
print("  timer_enabled %s | timer_refused %r" % (rep["timer_enabled"], rep["timer_refused"][-30:]))
print("  admin report's timer state: %s | disable called: %s" % (rep["admin"]["stages"][-1].get("timer"), any(c[:2] == ["systemctl", "disable"] for c in s.calls)))
print("== 3. the verification items with --offline (no GitHub checks) and with the doctor skipped")
ch = [doctor.Check("claude:auth", doctor.PASS, ""), doctor.Check("claude:version", doctor.PASS, "")]
import arh.config as cfgmod
print("  offline:", [(v["item"], v["result"]) for v in dp.verify_items(cfgmod.load(T.PROFILE), ch)][:2])
print("== 4. the command line on the real '/' (read-only here): --system, and --system --enable-timer, without --apply")
for extra in ([], ["--enable-timer"]):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        rc = m.main(["deploy", "--profile", T.PROFILE, "--system", "--skip-doctor"] + extra)
    d = json.loads(out.getvalue())
    print("  %-18s exit %s, dry_run %s, admin %s, timer_enabled %s" % (extra or "-", rc, d.get("dry_run"), str(d.get("admin"))[:60], d.get("timer_enabled")))
print("  created:", [p for p in ("/etc/arh", "/var/lib/arh", "/srv/arh") if os.path.exists(p)])
