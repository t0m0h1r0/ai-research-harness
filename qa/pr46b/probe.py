"""E: PR 44 at cd5eeea. Run ONLY through sandbox2.sh (the real "/" is read-only there)."""
import contextlib, io, json, os, shutil, stat, subprocess, sys, tempfile
sys.path.insert(0, ".")
from arh import admin as ad, deploy as dp, __main__ as m
import tests.test_admin as T
assert os.path.getsize("/usr/sbin/useradd") < 200 and not os.access("/", os.W_OK) or os.statvfs("/").f_flag & os.ST_RDONLY
P, c = T.PROFILE, T.cfg()
print("== 1. the command line, --system without --apply, on the real '/' (read-only here)")
for extra in ([], ["--dry-run"]):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        rc = m.main(["deploy", "--profile", P, "--system", "--offline", "--skip-doctor"] + extra)
    d = json.loads(out.getvalue())
    print("   %s exit %s dry_run=%s steps=%s %s" % (extra or "-", rc, d.get("dry_run"), [(s["step"], s["ok"]) for s in d.get("steps", [])] if d.get("steps") and "step" in d["steps"][0] else d.get("steps", "")[:0], d.get("failed_step", "")))
print("   anything created: %s" % [p for p in ("/etc/arh", "/var/lib/arh", "/srv/arh") if os.path.exists(p)])
t = tempfile.mkdtemp(); os.chmod(t, 0o755)
os.makedirs(t + "/ch/sessions")
def sysdep(root, apply=True, homes=(), claude=None):
    return dp.deploy(P, None, None, claude_home=claude or t + "/ch", run_doctor=False, system=True, apply=apply,
                     system_root=root, homes_fn=lambda: list(homes))
def newroot(n):
    r = t + "/" + n; os.makedirs(r); os.chmod(r, 0o755); return r
print("== 2. temp root, umask 077: deploy --system -> deploy-admin (fake users) -> deploy --system again")
r = newroot("e2e"); os.umask(0o077)
sysdep(r)
s = T.FakeSys(r); rep = ad.run_admin(c, sysx=s, require_root=False)
print("   deploy-admin ok=%s %s" % (rep["ok"], [x["problems"] for x in rep["stages"] if x["problems"]]))
try:
    again = sysdep(r)
    print("   second deploy --system: all steps ok=%s" % all(x["ok"] for x in again["steps"]))
except dp.DeployError as e:
    print("   second deploy --system refused:", e.problems[:3])
os.umask(0o022)
def as_user(uid, cmd):
    return subprocess.run(["setpriv", "--reuid=%d" % uid, "--regid=%d" % uid, "--clear-groups"] + cmd, capture_output=True, text=True, cwd="/").returncode
dep = c["deploy"]; uid_a = s.users["arh-a"].pw_uid; wd = r + os.path.join(dep["root"], c["roles"]["a"]["workdir"])
print("   role a: reads profile.toml %s, local.toml %s | enters its workdir %s | enters role b's workdir %s" % (
    as_user(uid_a, ["cat", r + dep["config"] + "/profile.toml"]) == 0, as_user(uid_a, ["cat", r + dep["config"] + "/local.toml"]) == 0,
    as_user(uid_a, ["sh", "-c", "cd %s && touch f" % wd]) == 0, as_user(uid_a, ["ls", r + os.path.join(dep["root"], "b")]) == 0))
print("== 3. protected places")
def tryit(label, root, **kw):
    before = sorted(os.listdir(root))
    try:
        sysdep(root, **kw); print("   %-66s ACCEPTED" % label)
    except dp.DeployError as e:
        print("   %-66s refused (%s)" % (label, e.step))
tryit("a home that is a link to /srv", newroot("h1"), homes=(os.path.join(t, "lnhome"),)) if os.symlink("/srv", t + "/lnhome") is None else None
tryit("claude_home that does not exist", newroot("h2"), claude=t + "/nowhere")
r = newroot("h3"); os.makedirs(r + "/srv"); other = t + "/elsewhere"; os.makedirs(other); os.symlink(other, r + "/srv/arh")
tryit("<root>/srv/arh is a link to another place", r)
print("      written behind the link: %s" % os.listdir(other))
print("== 4. the interpreter's own library (real root ids)")
exe = ad.real_python("/usr/bin/python3")
def trust_interp(label, python):
    rr = newroot("i%d" % len(os.listdir(t))); sysdep(rr); sx = T.FakeSys(rr)
    rep = ad.run_admin(c, sysx=sx, require_root=False, python=python)
    st = [x for x in rep["stages"] if x["stage"] == "trust"][0]
    print("   %-66s trust %s" % (label, st["status"]))
trust_interp("the shipped default /usr/bin/python3", "/usr/bin/python3")
def own(name, sitemode=0o755, modmode=None):
    o = tempfile.mkdtemp(dir=t); os.chmod(o, 0o755); os.makedirs(o + "/bin"); shutil.copy2(exe, o + "/bin/" + name)
    lib = o + "/lib/python%d.%d" % sys.version_info[:2]; os.makedirs(lib + "/site-packages"); os.chmod(lib + "/site-packages", sitemode)
    if modmode:
        open(lib + "/os.py", "w").write("x=1\n"); os.chmod(lib + "/os.py", modmode)
    return o + "/bin/" + name
v = "python%d.%d" % sys.version_info[:2]
trust_interp("own tree, %s, writable site-packages" % v, own(v, 0o777))
trust_interp("own tree, real file named python3, writable site-packages", own("python3", 0o777))
trust_interp("own tree, %s, a standard library module every user can write" % v, own(v, modmode=0o666))
shutil.rmtree(t)
