"""E: PR 42. 'direct' launcher only (no systemd), temp dirs. usage: cwd = the tree under test."""
import os, subprocess, sys, tempfile, venv
sys.path.insert(0, ".")
from arh import job as J
os.environ[J.DIRECT_ENV] = "1"
for k in ("VIRTUAL_ENV", "PYTHONPATH"):
    os.environ.pop(k, None)
base_path = os.environ["PATH"]
def git(r, *a): subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=1+t@users.noreply.github.com", *a], cwd=r, check=True, capture_output=True)
def repo():
    d = tempfile.mkdtemp(); src = d + "/src"; os.makedirs(src + "/lib/mylib"); os.makedirs(src + "/tools")
    open(src + "/lib/mylib/__init__.py", "w").write('V = "ONE"\n')
    open(src + "/tools/run.py", "w").write('import os, time, mylib\ntime.sleep(1)\nopen(os.path.join(os.environ["ARH_JOB_OUTPUT"], "v"), "w").write(mylib.V)\n')
    git(src, "init", "-q"); git(src, "add", "-A"); git(src, "commit", "-qm", "v1")
    v = d + "/venv"; venv.create(v, with_pip=False, symlinks=True)
    sp = [os.path.join(v, "lib", x, "site-packages") for x in os.listdir(v + "/lib")][0]
    open(sp + "/__editable__.mylib.pth", "w").write(src + "/lib\n")
    return d, src, v, J.State(d + "/state", "a")
def case(label, argv_of, activated):
    d, src, v, st = repo()
    if activated:
        os.environ["VIRTUAL_ENV"] = v; os.environ["PATH"] = v + "/bin:" + base_path
    try:
        try:
            j = J.run_job(st, argv_of(v), src, "j", launcher="direct", **KW.get(label, {}))
        except J.JobError as e:
            print("  %-52s refused (%d)" % (label, e.code)); return
        open(src + "/lib/mylib/__init__.py", "w").write('V = "EDITED"\n')
        j["_proc"].wait(60); rec = J.read_json(st.rec(j["id"])); o = st.out(j["id"]) + "/v"
        print("  %-52s ACCEPTED %s live_source=%s checked_all=%s imported=%s" % (label, rec["end_reason"], rec["live_source"], rec.get("interpreters_checked_all"), open(o).read() if os.path.exists(o) else "-"))
    finally:
        os.environ.pop("VIRTUAL_ENV", None); os.environ["PATH"] = base_path
KW = {"--no-snapshot, <venv>/bin/python": {"snapshot": False}}
print("== the head is python: can the field still be true while nothing / the wrong thing was looked at?")
SRC = lambda v: os.path.dirname(v) + "/src"
case("env PATH=<venv>/bin:$PATH python3", lambda v: ["env", "PATH=" + v + "/bin:" + base_path, "python3", "tools/run.py"], False)
case("env PYTHONPATH=<tree>/lib python3", lambda v: ["env", "PYTHONPATH=" + SRC(v) + "/lib", "python3", "tools/run.py"], False)
case("--no-snapshot, <venv>/bin/python", lambda v: [v + "/bin/python", SRC(v) + "/tools/run.py"], False)
def runner(v):
    p = os.path.dirname(v) + "/runner.py"; open(p, "w").write("import subprocess, sys\nsys.exit(subprocess.call([%r, 'tools/run.py']))\n" % (v + "/bin/python")); return ["python3", p]
case("python3 runner.py (starts <venv>/bin/python)", runner, False)
def userbase(v):
    ub = os.path.dirname(v) + "/ub"; sp = ub + "/lib/python%d.%d/site-packages" % sys.version_info[:2]; os.makedirs(sp)
    open(sp + "/e.pth", "w").write(SRC(v) + "/lib\n"); return ["env", "PYTHONUSERBASE=" + ub, "python3", "tools/run.py"]
case("env PYTHONUSERBASE=<editable> python3", userbase, False)
case("env -S 'PYTHONPATH=<tree>/lib python3 …'", lambda v: ["env", "-S", "PYTHONPATH=" + SRC(v) + "/lib python3 tools/run.py"], False)
case("timeout 60 env PYTHONPATH=<tree>/lib python3", lambda v: ["timeout", "60", "env", "PYTHONPATH=" + SRC(v) + "/lib", "python3", "tools/run.py"], False)
def cdir(v):
    return ["env", "-C", v + "/bin", "./python", SRC(v) + "/tools/run.py"]
case("env -C <venv>/bin ./python …", cdir, False)
print("== what interpreters() says")
for a in (["env", "-i", "python3"], ["env", "-u", "PYTHONPATH", "python3"], ["env", "--unset=VIRTUAL_ENV", "python3"], ["env", "-C", "/x", "python3"], ["env", "FOO=1", "python3"], ["python3", "x"]):
    print("  %-46r checked_all=%s" % (a, J.interpreters(a, "/tmp")[1]))
print("== further forms")
for a in (["env", "python3"], ["/usr/bin/env", "-i", "python3"], ["env", "env", "X=1", "python3"], ["timeout", "60", "env", "-C", "/x", "python3"], ["nice", "-n", "5", "python3"], ["env", "--", "python3"], ["stdbuf", "-oL", "python3"], ["env", "-", "python3"]):
    print("  %-52r checked_all=%s" % (a, J.interpreters(a, "/tmp")[1]))
