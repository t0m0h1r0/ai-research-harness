"""E (QA) of PR #40 (5044f6f): the administrator stage. NO real command is run: Sys.run is replaced by a recorder (and
the script refuses to go on if it is not). Temp dirs only. cwd = the PR's tree."""
import contextlib, io, json, os, subprocess, sys, tempfile
sys.path.insert(0, ".")
from arh import admin as ad, config, deploy as dp, dispatch as disp
from arh.__main__ import main
PROFILE = "profiles/basilisk-cupy/project.toml"
CALLS = []
def rec(argv, **k):
    CALLS.append(argv); return subprocess.CompletedProcess(argv, 0, "", "")
class Recorder(ad.Sys):
    def __init__(self, root="/", run=None):
        super().__init__(root=root, run=rec)
assert Recorder("/x").run is rec
def layout():
    t = tempfile.mkdtemp(); os.makedirs(os.path.join(t, "ch", "sessions")); root = os.path.join(t, "root")
    dp.deploy(PROFILE, None, root, claude_home=os.path.join(t, "ch"), home=os.path.join(t, "h"), run_doctor=False)
    return t, root
print("== 1. the command line with --root <temp dir> (as root, not --dry-run): which commands would go to the system?")
t, root = layout(); real_sys = ad.Sys; ad.Sys = Recorder
try:
    with contextlib.redirect_stdout(io.StringIO()):
        main(["deploy-admin", "--profile", PROFILE, "--root", root])
finally:
    ad.Sys = real_sys
for a in [CALLS[0], CALLS[-1]]: print("  would run on the real system:", " ".join(a[:6]))
print("  commands in all: %d, of which useradd %d, loginctl %d, systemctl %d; any of them mentions the temp root: %s" % (
    len(CALLS), sum(a[0] == "useradd" for a in CALLS), sum(a[0] == "loginctl" for a in CALLS), sum(a[0] == "systemctl" for a in CALLS),
    any(root in x for a in CALLS for x in a)))
print("== 2. a deployment without a local override: the unit's --local")
cfg = config.load(PROFILE)
unit = ad.unit_text(cfg)
local = next(w for w in unit.split() if w.endswith("local.toml"))
print("  unit passes --local <config>/local.toml: True | the layout stage wrote it: %s" % os.path.exists(root + local))
conf = os.path.join(root, cfg["deploy"]["config"].lstrip("/")); state = os.path.join(root, cfg["deploy"]["state"].lstrip("/"))
env = dict(os.environ, INVOCATION_ID="x", PYTHONPATH="")
p = subprocess.run([sys.executable, "-I", "bin/arh", "role-record", "start", "a", "--profile", conf + "/profile.toml", "--local", conf + "/local.toml", "--state", state], capture_output=True, text=True, env=env)
print("  the unit's ExecStartPre against that layout: exit %d (%s)" % (p.returncode, (p.stderr.strip().splitlines() or ["-"])[-1].split(":")[1].strip()[:40]))
print("== 3. what the root steps execute and read is not checked")
t, root = layout(); c = config.load(PROFILE); conf = os.path.join(root, c["deploy"]["config"].lstrip("/"))
os.chmod(conf, 0o777); os.chmod(os.path.join(conf, "profile.toml"), 0o666); os.chown(os.path.join(conf, "profile.toml"), 61999, 61999)
class Fake(ad.Sys):
    def __init__(s): super().__init__(root=root, run=rec); s.made = {}
    def user(s, n): return s.made.get(n)
    def groups_of(s, n): return {n}
    def root_ids(s): return os.getuid(), os.getgid()
    def uid_gid(s, n): return 61000, 61000
f = Fake()
for n in ["arh-orch"] + ["arh-" + r for r in c["roles"]]: f.made[n] = type("U", (), {"pw_uid": 61000, "pw_gid": 61000})()
rep = ad.run_admin(c, sysx=f, require_root=False)
print("  config dir 0777 and profile.toml owned by another user, mode 0666: the stage reports ok=%s" % rep["ok"])
print("  tool directory named in the unit's root steps: the directory this code runs from; its ownership checked: %s" % ("TOOL" in open("arh/admin.py").read().split("def _parents_safe")[1].split("def unit_text")[0]))
