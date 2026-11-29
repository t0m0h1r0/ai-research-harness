"""E: PR 32 at 7fd7448. 'direct' launcher only (no systemd), temp dirs. cwd = the PR's tree."""
import json, os, shutil, subprocess, sys, tempfile, time, venv
sys.path.insert(0, ".")
from arh import job as J
os.environ[J.DIRECT_ENV] = "1"
for k in ("VIRTUAL_ENV", "PYTHONPATH"):
    os.environ.pop(k, None)
def git(r, *a): subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=1+t@users.noreply.github.com", *a], cwd=r, check=True, capture_output=True)
def repo(name, ignore=".venv\n"):
    d = os.path.join(tempfile.mkdtemp(), name); src = d + "/src"; os.makedirs(src + "/lib/mylib"); os.makedirs(src + "/tools")
    open(src + "/lib/mylib/__init__.py", "w").write('V = "ONE"\n')
    open(src + "/tools/run.py", "w").write('import os, time, mylib\ntime.sleep(1)\nopen(os.path.join(os.environ["ARH_JOB_OUTPUT"], "v"), "w").write(mylib.V)\n')
    open(src + "/.gitignore", "w").write(ignore)
    git(src, "init", "-q"); git(src, "add", "-A"); git(src, "commit", "-qm", "v1")
    return d, src, J.State(d + "/state", "a")
def mkvenv(path, pth=None, finder=None):
    venv.create(path, with_pip=False, symlinks=True)
    sp = [os.path.join(path, "lib", x, "site-packages") for x in os.listdir(path + "/lib")][0]
    if pth:
        open(sp + "/__editable__.mylib.pth", "w").write(pth + "\n")
    return sp
def submit(label, d, src, st, argv, **kw):
    try:
        j = J.run_job(st, argv, src, "j", launcher="direct", **kw)
    except J.JobError as e:
        print("  %-66s refused (%d)" % (label, e.code)); return None
    open(src + "/lib/mylib/__init__.py", "w").write('V = "EDITED-after-submission"\n')
    j["_proc"].wait(60); rec = J.read_json(st.rec(j["id"])); v = st.out(j["id"]) + "/v"
    print("  %-66s %s live_source=%s imported=%s" % (label, rec["end_reason"], rec["live_source"], open(v).read() if os.path.exists(v) else "-"))
    return j
print("== A. editable install of the work tree (VIRTUAL_ENV unset): which command forms are refused?")
def case(label, build):
    d, src, st = repo("c")
    submit(label, d, src, st, build(d, src))
def ed(d, src, where="venv"):
    v = d + "/" + where; mkvenv(v, src + "/lib"); return v
case("<venv>/bin/python (absolute)", lambda d, s: [ed(d, s) + "/bin/python", "tools/run.py"])
def link(d, s):
    v = ed(d, s); os.makedirs(d + "/bin"); os.symlink(v + "/bin/python", d + "/bin/python3"); return [d + "/bin/python3", "tools/run.py"]
case("a link named python3 outside the venv -> <venv>/bin/python", link)
case("env <venv>/bin/python", lambda d, s: ["env", ed(d, s) + "/bin/python", "tools/run.py"])
case("sh -c '<venv>/bin/python …'", lambda d, s: ["sh", "-c", ed(d, s) + "/bin/python tools/run.py"])
def rel(d, s):
    v = s + "/.venv"; mkvenv(v, s + "/lib"); return [".venv/bin/python", "tools/run.py"]
case(".venv inside the tree with an editable .pth, relative", rel)
def relpth(d, s):
    v = s + "/.venv"; sp = mkvenv(v); open(sp + "/x.pth", "w").write(os.path.relpath(s + "/lib", sp) + "\n"); return [v + "/bin/python", "tools/run.py"]
case(".venv inside the tree, .pth with a relative path", relpth)
def vroot(d, s):
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", d + "/env"], check=True)
    sp = [os.path.join(d, "env", "lib", x, "site-packages") for x in os.listdir(d + "/env/lib")][0]
    open(sp + "/__editable___mylib_finder.py", "w").write("import sys\nsys.path.append(%r)\n" % (s + "/lib"))
    open(sp + "/__editable__.mylib.pth", "w").write("import __editable___mylib_finder\n"); return [d + "/env/bin/python", "tools/run.py"]
case("finder-style editable install", vroot)
print("== B. an ignored, non-editable .venv inside the tree")
def plain(s, d):
    mkvenv(s + "/.venv")
d, src, st = repo("p"); mkvenv(src + "/.venv")
open(src + "/tools/run.py", "w").write('import os, sys\nsys.path.insert(0, os.getcwd() + "/lib")\nimport time, mylib\ntime.sleep(1)\nopen(os.path.join(os.environ["ARH_JOB_OUTPUT"], "v"), "w").write(mylib.V)\n')
submit(".venv/bin/python, relative", d, src, st, [".venv/bin/python", "tools/run.py"])
print("== C. --fresh refused after the old snapshot was renamed away")
d, src, st = repo("f", ignore="tool.sh\n")
open(src + "/fail.sh", "w").write('echo keep > "$ARH_JOB_OUTPUT/result"; echo ckpt > checkpoint; exit 1\n'); git(src, "add", "-A"); git(src, "commit", "-qm", "f")
j = J.run_job(st, ["sh", "fail.sh"], src, "r", launcher="direct"); j["_proc"].wait(30)
try:
    J.run_job(st, ["sh", "fail.sh"], src, "r", launcher="direct", fresh=True, snapshot_max=10)
    print("  accepted")
except J.JobError as e:
    print("  --fresh run refused (%d): %s" % (e.code, str(e)[:20]))
jid = j["id"]
print("  after it: snapshot dir %s, output dir %s, kept copies: %d" % (os.path.isdir(st.src(jid)), os.path.isdir(st.out(jid)), sum(".prev-" in n for n in os.listdir(st.jobs))))
try:
    J.resume(st, jid, launcher="direct")["_proc"] if False else J.resume(st, jid, launcher="direct"); print("  resume: accepted")
except J.JobError as e:
    print("  resume of the interrupted job: refused (%d)" % e.code)
print("== D. size limit exceeded with many files: does the submission return?")
d, src, st = repo("m")
for i in range(4000):
    open(src + "/f%05d" % i, "w").write("x" * 1024)
git(src, "add", "-A"); git(src, "commit", "-qm", "m")
t = time.time()
try:
    J.run_job(st, ["true"], src, "m", launcher="direct", snapshot_max=50_000); print("  accepted")
except J.JobError as e:
    print("  refused (%d) in %.1f s" % (e.code, time.time() - t))
