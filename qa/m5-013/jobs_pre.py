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
open(fake + "/systemd-run", "w").write("#!/bin/sh\necho systemd-run >> %s\nexit 0\n" % log)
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
def show(label, rc, o): print("  %-52s rc %d %s" % (label, rc, ("started (id)" if "id" in o else o.get("error", o.get("raw", o)))))
print("clone at", os.path.relpath(rcl, top), "| inside a work tree:", subprocess.run(["git", "-C", rcl, "rev-parse", "--is-inside-work-tree"], capture_output=True).returncode == 0)
show("0.11's place (role a's work root): T-14", *job("a", wa, "run", "--label", "m5keep", "--", "sleep", "7200"))
rc, o = job("a", rcl, "run", "--label", "m5keep", "--", "sleep", "7200"); show("T-14  m5keep in the research clone", rc, o); jr = o.get("id")
rc, o = job("a", wa, "status"); print("  T-14  status read from the work root: rc %d, the job listed %s" % (rc, any(j["id"] == jr for j in o.get("jobs", []))))
rec = json.load(open(os.path.join(ST, "a", "jobs", jr + ".json"))); print("  T-14/T-41 record: label %s, status %s, has pid %s" % (rec.get("label"), rec.get("status"), "pid" in rec))
show("T-32  role a  --gpu (the clone)", *job("a", rcl, "run", "--label", "gpua", "--gpu", "--gpu-wait", "0", "--", "true"))
show("T-30  role c  snap", *job("c", w, "run", "--label", "snap", "--", "sh", "-c", "sleep 3; cat s.txt > $ARH_JOB_OUTPUT/out.txt"))
show("T-30  the same again (duplicate)", *job("c", w, "run", "--label", "snap", "--", "sh", "-c", "sleep 3; cat s.txt > $ARH_JOB_OUTPUT/out.txt"))
show("T-31  role c  mem", *job("c", w, "run", "--label", "mem", "--mem", "64M", "--", "python3", "-c", "b=bytearray(256*1024*1024)"))
show("T-32  role c  --gpu", *job("c", w, "run", "--label", "gpuc", "--gpu", "--", "sleep", "15"))
show("T-33  role c  kill", *job("c", w, "run", "--label", "kill", "--", "sh", "-c", "sleep 300 & sleep 300 & wait"))
st = subprocess.run(["git", "-C", rcl, "status", "--porcelain"], capture_output=True, text=True).stdout.strip()
print("research clone clean after the jobs:", not st)
print("fake calls:", {l: open(log).read().split("\n").count(l) for l in set(open(log).read().split("\n")) if l})
