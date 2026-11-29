"""E: PR 49 — the numbers of the stage 14 record, recomputed at main 78856bb on a temp system root (sandbox2.sh only):
deploy --system (twice) and deploy-admin (dry-run, apply, again) with fake users."""
import os, sys, tempfile
sys.path.insert(0, ".")
from arh import admin as ad, deploy as dp
import tests.test_admin as T
assert os.statvfs("/").f_flag & os.ST_RDONLY
c = T.cfg(); t = tempfile.mkdtemp(); os.chmod(t, 0o755); os.makedirs(t + "/ch/sessions")
r = t + "/rt"; os.makedirs(r + "/etc"); os.makedirs(r + "/var/lib"); os.makedirs(r + "/srv")
def sysdep():
    rep = dp.deploy(T.PROFILE, None, None, claude_home=t + "/ch", run_doctor=False, system=True, apply=True, system_root=r, homes_fn=lambda: [])
    return [s["detail"] for s in rep["stages"] if s["stage"] == "layout"][0]
def found():
    return sum(1 + len(d) + len(f) for top in ("etc/arh/basilisk-cupy", "var/lib/arh/basilisk-cupy", "srv/arh/basilisk-cupy")
               for _ in [0] for d, f in [(sum((x[1] for x in os.walk(os.path.join(r, top))), []), sum((x[2] for x in os.walk(os.path.join(r, top))), []))])
print("first deploy --system --apply:", sysdep(), "| find over the three places:", found())
s = T.FakeSys(r)
def show(label, rep):
    print(label, "ok=%s" % rep["ok"], [(x["stage"], len(x["actions"]), x.get("timer", "")) for x in rep["stages"]])
show("deploy-admin --dry-run:", ad.run_admin(c, dry_run=True, sysx=s, require_root=False))
show("deploy-admin          :", ad.run_admin(c, sysx=s, require_root=False))
show("deploy-admin again    :", ad.run_admin(c, sysx=s, require_root=False))
print("second deploy --system --apply:", sysdep(), "| find:", found())
st = r + c["deploy"]["state"]
for p in (st, st + "/locks", st + "/locks/gpu", st + "/dispatch", st + "/a", st + "/a/out", st + "/a/jobs", st + "/a/record.json",
          r + c["deploy"]["root"], r + c["deploy"]["root"] + "/a", r + c["deploy"]["config"] + "/local.toml"):
    q = os.stat(p); print("  %-40s uid=%-5s %o" % (p.replace(r, ""), "root" if q.st_uid == 0 else q.st_uid, q.st_mode & 0o7777))
