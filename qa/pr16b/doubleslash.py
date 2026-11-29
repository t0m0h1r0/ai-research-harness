"""E (QA): deploy.root written with a leading '//' (os.path.normpath keeps it). Temp dirs only. cwd = the PR's tree."""
import os, sys, tempfile
sys.path.insert(0, ".")
from arh import deploy as dp
t = tempfile.mkdtemp(); os.makedirs(os.path.join(t, "h", "sessions")); lp = os.path.join(t, "l.toml")
open(lp, "w").write('[deploy]\nroot = "//srv/s"\nstate = "/srv/s/a/st"\n')
try:
    dp.deploy("profiles/basilisk-cupy/project.toml", lp, os.path.join(t, "p"), claude_home=os.path.join(t, "h"), home=os.path.join(t, "x"), run_doctor=False)
    print("completed; state directory inside role a's work directory:", os.path.isdir(os.path.join(t, "p/srv/s/a/st")))
except Exception as e:
    print("stopped:", type(e).__name__)
