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
        print("  %-52s ACCEPTED %s live_source=%s imported=%s" % (label, rec["end_reason"], rec["live_source"], open(o).read() if os.path.exists(o) else "-"))
    finally:
        os.environ.pop("VIRTUAL_ENV", None); os.environ["PATH"] = base_path
R = " tools/run.py"
print("== 1. the venv ACTIVATED (VIRTUAL_ENV set), editable install of the work tree")
open("/dev/null").close()
def sh_script(v):
    p = os.path.dirname(v) + "/launch.sh"; open(p, "w").write("#!/bin/sh\nexec python3 tools/run.py\n"); os.chmod(p, 0o755); return p
for label, f in (("python3 tools/run.py", lambda v: ["python3", "tools/run.py"]),
                 ("sh launch.sh (outside the tree)", lambda v: ["sh", sh_script(v)]),
                 ("sh -c '<launch.sh>'", lambda v: ["sh", "-c", sh_script(v)]),
                 ("bash -c 'exec $PY …' (interpreter in a variable)", lambda v: ["bash", "-c", "PY=py; PY=${PY}thon3; exec $PY" + R]),
                 ("env -S 'python3 tools/run.py'", lambda v: ["env", "-S", "python3" + R])):
    case(label, f, True)
print("== 2. not activated, the interpreter inside a wrapper")
for label, f in (("env <venv>/bin/python", lambda v: ["env", v + "/bin/python", "tools/run.py"]),
                 ("sh -c '<venv>/bin/python …'", lambda v: ["sh", "-c", v + "/bin/python" + R]),
                 ("bash -lc '<venv>/bin/python …'", lambda v: ["bash", "-lc", v + "/bin/python" + R]),
                 ("bash -ec '<venv>/bin/python …'", lambda v: ["bash", "-ec", v + "/bin/python" + R]),
                 ("sh -c 'true;<venv>/bin/python …' (no space)", lambda v: ["sh", "-c", "true;" + v + "/bin/python" + R]),
                 ("timeout 60 <venv>/bin/python", lambda v: ["timeout", "60", v + "/bin/python", "tools/run.py"])):
    case(label, f, False)
print("== 3. a file whose name starts with python, named inside sh -c: run at submission?")
d, src, v, st = repo()
mark = d + "/ran"
open(src + "/tools/python_job.sh", "w").write("#!/bin/sh\necho ran >> %s\n" % mark); os.chmod(src + "/tools/python_job.sh", 0o755)
git(src, "add", "-A"); git(src, "commit", "-qm", "s")
open(d + "/hold", "w").close()
j = J.run_job(st, ["sh", "-c", "sleep 1; tools/python_job.sh"], src, "p", launcher="direct")
at_submit = len(open(mark).readlines()) if os.path.exists(mark) else 0
j["_proc"].wait(30)
print("  executions at submission (before the job reached it): %d | in all: %d" % (at_submit, len(open(mark).readlines())))
print("== 4. --fresh that fails midway with an error other than a refusal (disk full while copying)")
d, src, v, st = repo()
open(src + "/u.txt", "w").write("u1")
cmd = ["sh", "-c", 'echo r > result.txt; echo o > "$ARH_JOB_OUTPUT/out.txt"']
a = J.run_job(st, cmd, src, "fr", launcher="direct"); a["_proc"].wait(30)
real = J.shutil.copy2
def full(*a_, **k): raise OSError(28, "No space left on device")
J.shutil.copy2 = full
try:
    J.run_job(st, cmd, src, "fr", launcher="direct", fresh=True)
except Exception as e:
    print("  raised:", type(e).__name__)
J.shutil.copy2 = real
print("  previous snapshot at its name: %s | previous output at its name: %s | renamed copies left: %d" % (
    os.path.exists(st.src(a["id"]) + "/result.txt"), os.path.exists(st.out(a["id"]) + "/out.txt"), sum(".prev-" in n for n in os.listdir(st.jobs))))
