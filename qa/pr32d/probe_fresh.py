"""E (QA) of PR #32 (1555e77). Only the 'direct' launcher (test switch), temp dirs. cwd = the PR's tree.
Usage: python3 probe.py many <nfiles> | rest"""
import json, os, subprocess, sys, tempfile, time, venv
sys.path.insert(0, ".")
from arh import job as J
os.environ[J.DIRECT_ENV] = "1"
def git(r, *a): subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=1+t@users.noreply.github.com", *a], cwd=r, check=True, capture_output=True)
d = tempfile.mkdtemp(); st = J.State(os.path.join(d, "state"), "a")
src = os.path.join(d, "src"); os.makedirs(src); git(src, "init", "-q")
if sys.argv[1] == "many":
    n = int(sys.argv[2])
    for i in range(n):
        open(os.path.join(src, "f%05d.txt" % i), "w").write("x" * 1024)
    git(src, "add", "-A"); git(src, "commit", "-qm", "many")
    t = time.time(); r = J.run_job(st, ["true"], src, "many", launcher="direct"); r["_proc"].wait(60)
    print("%5d committed files of 1 KB: submitted in %.1f s" % (n, time.time() - t))
    sys.exit(0)
print("== editable install in a virtual environment outside the tree, job calls <venv>/bin/python, VIRTUAL_ENV not set")
os.makedirs(os.path.join(src, "lib", "mylib")); os.makedirs(os.path.join(src, "tools"))
open(os.path.join(src, "lib", "mylib", "__init__.py"), "w").write('V = "ONE"\n')
open(os.path.join(src, "tools", "run.py"), "w").write('import time, os, mylib\nopen(os.path.join(os.environ["ARH_JOB_OUTPUT"], "v"), "w").write(mylib.V)\n')
git(src, "add", "-A"); git(src, "commit", "-qm", "v1")
vd = os.path.join(d, "venv"); venv.create(vd, with_pip=False)
sp = [os.path.join(vd, "lib", x, "site-packages") for x in os.listdir(os.path.join(vd, "lib"))][0]
open(os.path.join(sp, "__editable__.mylib.pth"), "w").write(os.path.join(src, "lib") + "\n")
os.environ.pop("VIRTUAL_ENV", None); os.environ.pop("PYTHONPATH", None)
os.makedirs(os.path.join(d, "state", "locks")); open(st.gpu_lock(), "w").close()
hold = J.run_job(st, ["sleep", "3"], d, "holder", gpu=True, launcher="direct", snapshot=False); time.sleep(0.5)
try:
    j = J.run_job(st, [os.path.join(vd, "bin", "python"), "tools/run.py"], src, "ed", gpu=True, gpu_wait=30, launcher="direct")
    open(os.path.join(src, "lib", "mylib", "__init__.py"), "w").write('V = "TWO-edited-after-submission"\n')
    hold["_proc"].wait(30); j["_proc"].wait(30); rec = J.read_json(st.rec(j["id"]))
    print("accepted | record: end=%s commit=%s dirty=%s live_source=%s | the job imported: %s" % (rec["end_reason"], rec["commit"][:7], rec["dirty"], rec["live_source"], open(os.path.join(st.out(j["id"]), "v")).read()))
except J.JobError as e:
    print("refused:", e.code); hold["_proc"].wait(30)
print("== --fresh after a completed job: the documented output directory")
open(os.path.join(src, "out.sh"), "w").write('date +%N > "$ARH_JOB_OUTPUT/result.txt"\n'); git(src, "add", "-A"); git(src, "commit", "-qm", "v2")
a = J.run_job(st, ["sh", "out.sh"], src, "o", launcher="direct"); a["_proc"].wait(30); res = os.path.join(st.out(a["id"]), "result.txt"); first = open(res).read()
try:
    J.run_job(st, ["sh", "out.sh"], src, "o", launcher="direct")
    print("plain second run: accepted")
except J.JobError as e:
    print("plain second run: refused (%d)" % e.code)
b = J.run_job(st, ["sh", "out.sh"], src, "o", launcher="direct", fresh=True); b["_proc"].wait(30)
prev = [n for n in os.listdir(st.jobs) if n.startswith(a["id"] + ".out.prev-")]
print("run with --fresh: the first result.txt kept in a renamed output directory: %s" % any(open(os.path.join(st.jobs, n, "result.txt")).read() == first for n in prev))
