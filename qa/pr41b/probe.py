"""E: PR 41 at 17c30f8. Run ONLY through sandbox.sh."""
import contextlib, io, os, shutil, subprocess, sys, tempfile, traceback
sys.path.insert(0, ".")
from arh import admin as ad, deploy as dp, __main__ as m
import tests.test_admin as T
assert os.path.getsize("/usr/sbin/useradd") < 200
c = T.cfg(); os.chmod("/mnt", 0o755)
def layout(name, local=None):
    d = "/mnt/" + name; os.makedirs(d + "/rt"); os.chmod(d, 0o755); os.chmod(d + "/rt", 0o755)
    old = os.umask(0o077)
    dp.deploy(T.PROFILE, local, d + "/rt", claude_home=d + "/c", home=d + "/h", run_doctor=False)
    os.umask(old); return d + "/rt"
print("== 1. the command line as shipped (no Sys.run given), --dry-run, temp root")
root = layout("a")
for extra in ([], ["--enable-timer"], ["--disable-timer"]):
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            rc = m.main(["deploy-admin", "--profile", T.PROFILE, "--root", root, "--dry-run"] + extra)
        print("   %-18s exit %s" % (extra or "-", rc))
    except Exception as e:
        print("   %-18s %s: %s" % (extra or "-", type(e).__name__, e))
print("== 2. the same through run_admin, applying, with fake users and no run given (subprocess.run replaced by a recorder)")
calls = []
def rec(argv, **k):
    calls.append(argv[:3]); return subprocess.CompletedProcess(argv, 0, "", "")
s = T.FakeSys(layout("b")); s.run = None; real = ad.subprocess.run
def fake(argv, **k):
    s.fake_run(argv); return rec(argv)
ad.subprocess.run = fake
try:
    ad.run_admin(c, sysx=s, require_root=False, enable_timer=True)
    print("   completed")
except Exception as e:
    print("   %s: %s | last commands before it: %s" % (type(e).__name__, e, calls[-2:]))
finally:
    ad.subprocess.run = real
print("== 3. local override: read by the unit users (deploy under umask 077)")
with open("/mnt/override.toml", "w") as f:
    f.write("")
root = layout("c", "/mnt/override.toml"); conf = root + c["deploy"]["config"]
shutil.copytree("arh", "/mnt/tool/arh", ignore=shutil.ignore_patterns("__pycache__"))
for d, _, fs in os.walk("/mnt/tool"):
    os.chmod(d, 0o755)
    for f in fs: os.chmod(os.path.join(d, f), 0o644)
code = "import sys; sys.path.insert(0,'/mnt/tool'); from arh import config; config.load(sys.argv[1], sys.argv[2]); print('loaded')"
p = subprocess.run(["setpriv", "--reuid=65534", "--regid=65534", "--clear-groups", "python3", "-I", "-c", code,
                    conf + "/profile.toml", conf + "/local.toml"], capture_output=True, text=True, cwd="/mnt")
print("   local.toml mode %o | load as another user: exit %d %s" % (os.stat(conf + "/local.toml").st_mode & 0o777, p.returncode, (p.stdout + p.stderr).strip().splitlines()[-1:]))
print("== 4. is-enabled with a temp root and --dry-run asks which machine?")
s = T.FakeSys(layout("d")); ad.run_admin(c, dry_run=True, sysx=s, require_root=False)
print("   commands in a dry run:", s.calls)
