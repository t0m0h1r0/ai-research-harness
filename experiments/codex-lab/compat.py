"""Compare two trusted checkouts in separate Python processes, never touching live roles."""
import subprocess
import sys
from pathlib import Path

PROBE = """
import sys,json,hashlib,types,os
sys.path.insert(0,'tools/ops')
import team,roles,role_start
t=roles.load(env=False)
a=types.SimpleNamespace(claude='/test/claude',tmux='/test/tmux',place='/test/team')
out={k:hashlib.sha256(v.replace(os.getcwd().encode(),b'/checkout')).hexdigest()
     for k,v in team.files(t,a.place).items()}
for role in t.current.upper():
    out[role]=role_start.command(a,role,'fixture')
print(json.dumps(out,sort_keys=True))
"""


def probe(path):
    return subprocess.check_output([sys.executable,"-IB","-c",PROBE],cwd=path)


if __name__ == "__main__":
    before=Path(sys.argv[1]).resolve()
    after=Path(__file__).resolve().parents[2]
    if before==after or probe(before)!=probe(after):
        sys.exit("Claude compatibility check failed")
    print("Claude: equal generated files and five launch commands (normalized checkout path)")
