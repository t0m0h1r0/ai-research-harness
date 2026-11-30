"""E: M5 draft 0.9 — items (e) and (f) as arh.verify runs them (clean environment as role_env builds it, in the clone,
the venv's python), then the clone's cleanliness by the harness's own commands. usage: ef.py HARNESS LOCAL DIR"""
import hashlib, os, subprocess, sys, time
harness, local, d = sys.argv[1:4]
sys.path.insert(0, harness); os.chdir(harness)
from arh import config, verify
cfg = config.load("profiles/basilisk-cupy/project.toml", local)
clone, py = os.path.join(d, "research"), os.path.join(d, ".venv-qa", "bin", "python")
env = dict(verify.role_env("e", d))
for key in ("research_tests", "reproduction"):
    sec = cfg["verification"][key]; out = os.path.join(d, "reproduction.out")
    argv = [py if a == "python" else a for a in sec["argv"]]; argv = [a.replace("{out}", out) for a in argv]
    t = time.time(); p = subprocess.run(argv, cwd=clone, env=env, capture_output=True, text=True, timeout=verify.seconds(sec["timeout"]))
    print("%s: rc %d in %.0f s | %s" % (key, p.returncode, time.time() - t, (p.stdout.strip().splitlines() or [p.stderr[-200:]])[-1][:80]))
    if key == "reproduction":
        got = hashlib.sha256(open(out, "rb").read()).hexdigest()
        print("  output sha256 == expect_sha256:", got == sec["expect_sha256"])
res = [subprocess.run(["git", *verify._GIT_C, "-C", clone, *sub], capture_output=True, text=True, env=env).stdout for sub in verify.CLEAN_CMDS]
print("clone clean by the harness's reading:", not res[0].strip() and not res[1].strip() and all(l.startswith("H ") for l in res[2].splitlines() if l.strip()))
