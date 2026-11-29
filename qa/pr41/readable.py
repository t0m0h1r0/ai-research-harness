"""E (QA) of PR #41 (2f3d5e4) on top of #40: can the users the units run as read the configuration the units pass them?
Deploys into a temp root as root, then tries to open the files as an unprivileged uid (nobody). Nothing is installed.
cwd = the PR's tree. Must run as root."""
import os, stat, subprocess, sys, tempfile
sys.path.insert(0, ".")
from arh import deploy as dp, config, admin as ad
PROFILE = "profiles/basilisk-cupy/project.toml"
t = tempfile.mkdtemp(); os.makedirs(os.path.join(t, "ch", "sessions")); root = os.path.join(t, "root")
local = os.path.join(t, "local.toml"); open(local, "w").write("[resources]\ncpu_cores_max = 4\n")
dp.deploy(PROFILE, local, root, claude_home=os.path.join(t, "ch"), home=os.path.join(t, "h"), run_doctor=False)
for p in (t,):
    os.chmod(p, 0o755)                      # only the temp dir itself: let the other uid traverse to the layout
cfg = config.load(PROFILE, local); conf = os.path.join(root, cfg["deploy"]["config"].lstrip("/"))
texts = ad.scheduling_texts(cfg)
exec_line = next(l for l in texts["/etc/systemd/system/arh-dispatch.service"].splitlines() if l.startswith("ExecStart="))
print("dispatch unit runs as arh-orch and passes --local: %s" % ("--local " in exec_line))
for name in ("profile.toml", "local.toml"):
    f = os.path.join(conf, name); s = os.stat(f)
    r = subprocess.run(["setpriv", "--reuid=65534", "--regid=65534", "--clear-groups", "cat", f], capture_output=True)
    print("%-13s mode %s uid %d gid %d | readable by an unprivileged user: %s" % (name, oct(stat.S_IMODE(s.st_mode)), s.st_uid, s.st_gid, r.returncode == 0))
