"""E: PR 62 (f) — the computation leaves a FIFO (or nothing) at {out}; does the check return? sandbox2.sh only."""
import os, subprocess, sys, tempfile
sys.path.insert(0, ".")
from arh import verify as V
import tests.test_admin as T
assert os.statvfs("/").f_flag & os.ST_RDONLY
cfg = dict(T.cfg()); role = sorted(cfg["roles"])[0]
cfg["verification"] = {"reproduction": {"repo": "research", "role": role, "argv": ["python", "x", "{out}"], "expect_sha256": "0" * 64, "timeout": "1s"}}
t = tempfile.mkdtemp(); os.makedirs(t + "/clone"); open(t + "/py", "w").close()
paths = V.Paths(); paths.clone = lambda *a: t + "/clone"; paths.python = lambda *a: t + "/py"
def run(argv, **k):
    os.mkfifo(argv[-1]); return subprocess.CompletedProcess(argv, 0, "", "")
print(V.check_reproduction(cfg, V.Runner(run=run), paths, out_dir_fn=lambda r: tempfile.mkdtemp()), flush=True)
