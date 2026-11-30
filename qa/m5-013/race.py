"""E: M5 0.12 — the preconditions of every `arh job run` in the procedure, with the real job.py. The state layout is
what the deploy's own plan() creates (in a temporary prefix, as the current user), the research clone is placed where
repos.clone_dir says; systemd-run / systemctl are recording fakes first on PATH, and the user bus is made unreachable
so no real unit can be started. usage: jobs_pre.py LOCAL_TOML RESEARCH_REPO ; cwd = harness at the pinned commit."""
import json, os, subprocess, sys, tempfile
H = os.getcwd(); sys.path.insert(0, H)
from arh import config, deploy, repos
local, research = sys.argv[1], sys.argv[2]
cfg = config.load("profiles/basilisk-cupy/project.toml", local)
top = tempfile.mkdtemp(dir=os.environ["SBASE"], prefix="pre.")
items = deploy.plan(cfg, top, "profiles/basilisk-cupy/project.toml", local, system=True)
for it in items:
    deploy._create(it)
under = lambda p: os.path.join(top, p.lstrip("/"))
ST, RT = under(cfg["deploy"]["state"]), under(cfg["deploy"]["root"])
fake = os.path.join(top, "fakebin"); os.makedirs(fake); log = os.path.join(top, "calls.log")
open(fake + "/systemd-run", "w").write("#!/usr/bin/python3\nimport subprocess,sys\na=sys.argv[1:]; wd=[x.split('=',1)[1] for x in a if x.startswith('--working-directory=')][0]\nsubprocess.Popen(a[a.index('--')+1:], cwd=wd, start_new_session=True, stdin=-3, stdout=-3, stderr=-3)\n")
open(fake + "/systemctl", "w").write("#!/bin/sh\necho systemctl $2 >> %s\ncase \"$2\" in is-active) echo inactive; exit 3;; esac\nexit 0\n" % log)
for f in os.listdir(fake): os.chmod(fake + "/" + f, 0o755)
env = {"PATH": fake + ":/usr/bin:/bin", "HOME": top, "USER": "x", "LANG": "C.UTF-8", "XDG_RUNTIME_DIR": top + "/no-runtime", "DBUS_SESSION_BUS_ADDRESS": "unix:path=" + top + "/no-bus"}
wa = os.path.join(RT, cfg["roles"]["a"]["workdir"]); rcl = under(repos.clone_dir(cfg, "a", "research"))
subprocess.run(["git", "clone", "-q", "--no-local", research, rcl], check=True)
open(wa + "/m5-keep.txt", "w").write("m5\n")
w = os.path.join(top, "jobwork"); os.makedirs(w)
subprocess.run("git init -q; echo v1 > s.txt; git add s.txt; git -c user.name=t -c user.email=t""@""example.invalid commit -qm c", shell=True, cwd=w, check=True)
def job(role, cwd, *args):
    p = subprocess.run([sys.executable, "-I", H + "/arh/job.py", "--state", ST, "--role", role, *args], cwd=cwd, env=env, capture_output=True, text=True, timeout=300)
    try: o = json.loads(p.stdout.strip() or p.stderr.strip().splitlines()[-1])
    except Exception: o = {"raw": (p.stdout + p.stderr)[-200:]}
    return p.returncode, o
import time
res, lat = [], []
for i in range(20):
    rc, o = job("a", rcl, "run", "--label", "t%d" % i, "--", "sleep", "3")
    jr = o["id"]; t0 = time.time()
    rc, st = job("a", wa, "status"); first = {j["id"]: j for j in st["jobs"]}[jr]
    res.append("%s %s" % (first["status"], first["alive"]))
    while True:
        rec = json.load(open(os.path.join(ST, "a", "jobs", jr + ".json")))
        if rec.get("status") == "running" or time.time() - t0 > 10: break
        time.sleep(0.005)
    lat.append(time.time() - t0)
import collections
print("first status read right after `job run` returns (20 trials):", dict(collections.Counter(res)))
print("record running at the latest %.2f s after the return" % max(lat))
time.sleep(4)
