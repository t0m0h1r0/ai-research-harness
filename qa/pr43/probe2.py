"""E: the findings on PR 40 again, at cf812b3. Run ONLY through sandbox.sh (real commands unreachable)."""
import contextlib, io, json, os, shutil, subprocess, sys, tempfile
sys.path.insert(0, ".")
from arh import admin as ad, config, deploy as dp, __main__ as m
import tests.test_admin as T
CALLS = []
def rec(argv, **k):
    CALLS.append(argv); return subprocess.CompletedProcess(argv, 0, "", "")
assert os.path.getsize("/usr/sbin/useradd") < 200, "not in the sandbox"
t = tempfile.mkdtemp(); os.chmod(t, 0o755)
def layout(name, umask=0o022):
    old = os.umask(umask)
    try:
        d = os.path.join(t, name); os.makedirs(d); os.chmod(d, 0o755)
        dp.deploy(T.PROFILE, None, d + "/rt", claude_home=d + "/c", home=d + "/h", run_doctor=False)
    finally:
        os.umask(old)
    return d + "/rt"
c = T.cfg()
print("== 1. no local override, deploy under umask 077")
root = layout("a", 0o077); conf = root + c["deploy"]["config"]; state = root + c["deploy"]["state"]
for n in ("local.toml", "profile.toml"):
    p = subprocess.run(["setpriv", "--reuid=65534", "--regid=65534", "--clear-groups", "cat", conf + "/" + n], capture_output=True)
    print("   %s mode %o, read by another user: exit %d" % (n, os.stat(conf + "/" + n).st_mode & 0o777, p.returncode))
p = subprocess.run([sys.executable, "-I", "bin/arh", "role-record", "start", "a", "--profile", conf + "/profile.toml",
    "--local", conf + "/local.toml", "--state", state], capture_output=True, text=True, env=dict(os.environ, INVOCATION_ID="x"))
print("   ExecStartPre against that layout: exit", p.returncode)
print("== 2. --root that is not /")
for r in (root, "//", "/.", ""):
    CALLS.clear(); real = m.admin.Sys
    m.admin.Sys = lambda root: ad.Sys(root=root, run=rec)
    try:
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            rc = m.main(["deploy-admin", "--profile", T.PROFILE, "--root", r])
    finally:
        m.admin.Sys = real
    print("   --root %-12s exit %s, commands %d" % (repr(r if r != root else "<temp>"), rc, len(CALLS)))
print("== 3. trust stage")
def fake(root):
    s = T.FakeSys(root); return s
def other_writable(p):
    os.chown(p, 65534, 65534)
def run(label, root, prep=None, **kw):
    s = fake(root)
    tool = os.path.join(t, "tool-" + str(len(os.listdir(t)))); shutil.copytree(".", tool, ignore=shutil.ignore_patterns(".git", "__pycache__", "tests", "qa"))
    for d, ds, fs in os.walk(tool):
        os.chmod(d, 0o755)
    kw.setdefault("tool", tool)
    if prep:
        kw.update(prep(root, tool) or {})
    rep = ad.run_admin(c, sysx=s, require_root=False, **kw)
    st = [x for x in rep["stages"] if x["stage"] == "trust"][0]
    print("   %-62s trust %-6s unit placed: %s" % (label, st["status"], os.path.exists(s.path(ad.UNIT_DIR + "/arh-role@.service"))))
conf_of = lambda r: r + c["deploy"]["config"]
run("as it should be", layout("b"))
run("profile.toml owned by another user", layout("c"), lambda r, tool: other_writable(conf_of(r) + "/profile.toml"))
run("config dir 0777", layout("d"), lambda r, tool: os.chmod(conf_of(r), 0o777))
run("tool module owned by another user", layout("e"), lambda r, tool: other_writable(tool + "/arh/config.py"))
def mk_other():
    d = tempfile.mkdtemp(dir=t); os.chmod(d, 0o755); other_writable(d); return d
def p1(r, tool):
    d = mk_other(); shutil.copytree(tool, d + "/tool"); other_writable(d + "/tool/arh/config.py")
    ln = os.path.join(t, "link-tool"); os.symlink(d + "/tool", ln); return {"tool": ln}
def p1b(r, tool):
    d = mk_other(); shutil.copytree(tool, d + "/tool"); ln = os.path.join(t, "link-tool2"); os.symlink(d + "/tool", ln); return {"tool": ln}
def p2(r, tool):
    d = mk_other(); shutil.copy(tool + "/arh/config.py", d + "/config.py"); other_writable(d + "/config.py")
    os.remove(tool + "/arh/config.py"); os.symlink(d + "/config.py", tool + "/arh/config.py")
def p3(r, tool):
    d = mk_other(); os.symlink("/usr/bin/python3", d + "/python3"); return {"python": d + "/python3"}
def p4(r, tool):
    d = mk_other(); f = conf_of(r) + "/profile.toml"; shutil.copy(f, d + "/profile.toml"); other_writable(d + "/profile.toml")
    os.remove(f); os.symlink(d + "/profile.toml", f)
run("LINK: tool named through a root-owned link to a writable place", layout("f"), p1)
run("LINK: same, files root-owned, only the parent is another user's", layout("f2"), p1b)
run("LINK: a module inside the tool is a link to another user's file", layout("g"), p2)
run("LINK: --python is a link inside another user's directory", layout("h"), p3)
run("LINK: config/profile.toml is a link to another user's file", layout("i"), p4)
def p5(r, tool):
    d = mk_other(); a = os.path.join(t, "py-a"); os.symlink("/usr/bin/python3", d + "/mid"); os.symlink(d + "/mid", a); return {"python": a}
def p6(r, tool):
    d = mk_other(); os.makedirs(d + "/real"); os.symlink("/usr/bin/python3", d + "/real/python3"); a = os.path.join(t, "pydir"); os.symlink(d + "/real", a); return {"python": a + "/python3"}
def p7(r, tool):
    v = os.path.join(t, "venv"); subprocess.run([sys.executable, "-m", "venv", "--without-pip", v], check=True)
    sp = [os.path.join(v, "lib", x, "site-packages") for x in os.listdir(v + "/lib")][0]; os.chmod(sp, 0o777); return {"python": v + "/bin/python"}
run("CHAIN: root-owned link -> link in another user's directory -> real", layout("j"), p5)
run("CHAIN: a directory of --python is a link into another user's place", layout("k"), p6)
run("VENV: --python of a venv whose site-packages every user can write", layout("l"), p7)
print("== 4. existing users")
for label, uid, groups in (("uid 0 alias", 0, {"arh-b"}), ("primary group root", 60001, {"arh-b", "root"})):
    r = layout("u%d" % uid); s = T.FakeSys(r); s.users["arh-b"] = T.User("arh-b", uid); s.groups["arh-b"] = groups
    rep = ad.run_admin(c, sysx=s, require_root=False)
    print("   %-20s ok=%s commands=%d" % (label, rep["ok"], len(s.calls)))
shutil.rmtree(t, ignore_errors=True)
