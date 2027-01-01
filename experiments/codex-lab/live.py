"""Invoke with the installed root, separate auth source and rehearsal name."""
from pathlib import Path
import sys,tempfile,signal,os
from authority import Gate
sys.path.insert(0,str(Path(sys.argv[1]).resolve()/'remote-lab'))
import drill
os.umask(0o077)
signal.signal(signal.SIGALRM,lambda *_:sys.exit('timeout'))
signal.alarm(600)
with tempfile.TemporaryDirectory() as tmp:
    gate=Gate(Path(tmp))
    try: drill.run(Path(sys.argv[2]).resolve(),sys.argv[3],gate)
    finally: gate.close()
