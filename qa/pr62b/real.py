"""E: PR 62 bb696df — the REAL Runner (no run= fake) with a harmless argv, only the user name mapped to nobody; and the
environment actually received. sandbox2.sh only."""
import os, subprocess, sys
sys.path.insert(0, ".")
from arh import verify as V
assert os.statvfs("/").f_flag & os.ST_RDONLY
os.environ.update(CLAUDE_CODE_OAUTH_TOKEN="fake-root-token", ANTHROPIC_API_KEY="fake-root-key", GH_TOKEN="fake-gh")
real = subprocess.run
import shutil
print("which runuser with SYSTEM_PATH:", shutil.which("runuser", path=V.SYSTEM_PATH), "| real location:", shutil.which("runuser", path="/usr/sbin:/sbin"))
try:
    p = V.Runner(home=lambda r: "/tmp").as_role("x", ["true"], None, 30); print("real Runner: rc", p.returncode, p.stderr.strip()[:80])
except Exception as e:
    print("real Runner:", type(e).__name__, str(e)[:60])
# what env reaches the child once the binary is found (absolute path substituted)
def run(argv, **k):
    return real(["/usr/sbin/runuser", "-u", "nobody", "--", "/bin/sh", "-c", "env | sort; pwd"], **k)
print(V.Runner(run=run, home=lambda r: "/tmp").as_role("x", ["claude"], None, 30).stdout)
