"""E (QA) of PR #32 (f5a091c): what the snapshot design does to outputs and inputs. Only the 'direct' launcher (test-only
switch), temp dirs, harmless commands. cwd = the PR's tree."""
import json, os, subprocess, sys, tempfile, time
sys.path.insert(0, ".")
from arh import job as J
os.environ[J.DIRECT_ENV] = "1"
def git(r, *a): subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=1+t@users.noreply.github.com", *a], cwd=r, check=True, capture_output=True)
d = tempfile.mkdtemp(); st = J.State(os.path.join(d, "state"), "a"); os.makedirs(os.path.join(d, "state", "locks")); open(st.gpu_lock(), "w").close()
src = os.path.join(d, "src"); os.makedirs(src); git(src, "init", "-q")
open(os.path.join(src, "calc.sh"), "w").write('mkdir -p out; if [ -e out/result.txt ]; then echo again >> out/log; else date +%N > out/result.txt; fi\n')
git(src, "add", "-A"); git(src, "commit", "-qm", "v1")
def run(cmd, **kw):
    r = J.run_job(st, cmd, src, "calc", launcher="direct", **kw); r["_proc"].wait(60); return r
print("== 1. the same job submitted again after it completed (and after a failure)")
a = run(["sh", "calc.sh"]); spec = J.read_json(st.argv(a["id"])); res = os.path.join(spec["run_cwd"], "out", "result.txt")
first = open(res).read().strip(); print("outputs of the job are written under the state directory, not under the work tree: %s" % res.startswith(st.d))
b = run(["sh", "calc.sh"])
print("same id: %s | the first run's result after the second submission: %s" % (a["id"] == b["id"], "kept" if os.path.exists(res) and open(res).read().strip() == first else "DESTROYED (replaced)"))
open(os.path.join(src, "long.sh"), "w").write('echo checkpoint-step-900 > ckpt.txt; exit 1\n'); git(src, "add", "-A"); git(src, "commit", "-qm", "v2")
c = run(["sh", "long.sh"]); ck = os.path.join(J.read_json(st.argv(c["id"]))["run_cwd"], "ckpt.txt"); had = os.path.exists(ck)
open(os.path.join(src, "marker"), "w")  # nothing else changes
os.remove(os.path.join(src, "marker"))
d2 = J.run_job(st, ["sh", "long.sh"], src, "calc", launcher="direct")
print("failed job left a checkpoint: %s | right after 'run' of the same job: checkpoint %s" % (had, "kept" if os.path.exists(ck) else "DESTROYED")); d2["_proc"].wait(30)
print("== 2. an --input file changes while the job waits for the GPU")
data = os.path.join(d, "reference.dat"); open(data, "w").write("reference-ONE\n")
open(os.path.join(src, "use.sh"), "w").write('cat "$1" > used.txt\n'); git(src, "add", "-A"); git(src, "commit", "-qm", "v3")
hold = J.run_job(st, ["sleep", "3"], src, "holder", gpu=True, launcher="direct"); time.sleep(0.5)
j = J.run_job(st, ["sh", "use.sh", data], src, "use", gpu=True, gpu_wait=30, inputs=[data], launcher="direct")
open(data, "w").write("reference-TWO\n"); hold["_proc"].wait(30); j["_proc"].wait(30)
rec = J.read_json(st.rec(j["id"])); used = open(os.path.join(J.read_json(st.argv(j["id"]))["run_cwd"], "used.txt")).read().strip()
import hashlib
print("record: end=%s, inputs_sha256 is that of ONE: %s | the job used: %s" % (rec["end_reason"], rec["inputs_sha256"][0] == hashlib.sha256(b"reference-ONE\n").hexdigest(), used))
print("== 3. an untracked file changes between the digest and the copy")
open(os.path.join(src, "u.cfg"), "w").write("cfg-ONE\n")
orig = J.Source.make
def make(self, dest):
    open(os.path.join(src, "u.cfg"), "w").write("cfg-TWO\n"); return orig(self, dest)
J.Source.make = make
k = run(["sh", "-c", "cat u.cfg > got.txt"]); J.Source.make = orig
print("job ran with: %s (the recorded snapshot digest was taken of cfg-ONE)" % open(os.path.join(J.read_json(st.argv(k["id"]))["run_cwd"], "got.txt")).read().strip())
