"""E (QA): a second deploy accepts an existing initial record with any mode. cwd = the PR's tree."""
import os, sys, tempfile
sys.path.insert(0, ".")
from arh import deploy as dp
t = tempfile.mkdtemp(); os.makedirs(os.path.join(t, "h", "sessions")); p = os.path.join(t, "p")
go = lambda: dp.deploy("profiles/basilisk-cupy/project.toml", None, p, claude_home=os.path.join(t, "h"), home=os.path.join(t, "x"), run_doctor=False)
go(); rec = os.path.join(p, "var/lib/arh/basilisk-cupy/a/record.json"); os.chmod(rec, 0o666)
try:
    go(); print("record.json made 0666: the second deploy completed (verify passed)")
except dp.DeployError as e:
    print("record.json made 0666: stopped at", e.step)
