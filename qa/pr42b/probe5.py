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
            j = J.run_job(st, argv_of(v), src, "j", launcher="direct")
        except J.JobError as e:
            print("  %-52s refused (%d)" % (label, e.code)); return
        open(src + "/lib/mylib/__init__.py", "w").write('V = "EDITED"\n')
        j["_proc"].wait(60); rec = J.read_json(st.rec(j["id"])); o = st.out(j["id"]) + "/v"
        print("  %-52s ACCEPTED %s live_source=%s checked_all=%s imported=%s" % (label, rec["end_reason"], rec["live_source"], rec.get("interpreters_checked_all"), open(o).read() if os.path.exists(o) else "-"))
    finally:
        os.environ.pop("VIRTUAL_ENV", None); os.environ["PATH"] = base_path
def script(body):
    def f(v):
        p = os.path.dirname(v) + "/launch.sh"; open(p, "w").write("#!/bin/sh\n" + body.format(v=v) + "\n"); os.chmod(p, 0o755); return p
    return f
R = "{v}/bin/python tools/run.py"
print("== not activated: forms that hide the interpreter")
for label, f in (("sh launch.sh (calls <venv>/bin/python)", lambda v: ["sh", script(R)(v)]),
                 ("<launch.sh> directly", lambda v: [script(R)(v)]),
                 ("setsid <venv>/bin/python", lambda v: ["setsid", "-w", v + "/bin/python", "tools/run.py"]),
                 ("xargs <venv>/bin/python", lambda v: ["xargs", "-a", "/dev/null", v + "/bin/python", "tools/run.py"]),
                 ("time -o log <venv>/bin/python", lambda v: ["time", "-o", "/dev/null", v + "/bin/python", "tools/run.py"]),
                 ("sh -c 'P=<venv>/bin/python; $P …'", lambda v: ["sh", "-c", "P=" + v + "/bin/python; $P tools/run.py"]),
                 ("bash -o pipefail -c '<venv>/bin/python …'", lambda v: ["bash", "-o", "pipefail", "-c", v + "/bin/python tools/run.py"]),
                 ("env -i <venv>/bin/python", lambda v: ["env", "-i", v + "/bin/python", "tools/run.py"]),
                 ("nohup nice -n5 timeout -k 1 60 <venv>/bin/python", lambda v: ["nohup", "nice", "-n5", "timeout", "-k", "1", "60", v + "/bin/python", "tools/run.py"])):
    case(label, f, False)
sys.path.insert(0, ".")
if len(J.interpreters(["true"], ".")) == 2:
    print("== odd inputs of interpreters(): no exception, no endless loop")
    for a in (["env"], ["env", "-S"], ["env", "-S", ""], ["env", "-S", "env -S x"], ["timeout"], ["nice", "-n"], ["sh", "-c"], ["sh"], ["sh", "-c", "'"], [""]):
        print("  %-32r %r" % (a, J.interpreters(a, "/tmp")))
