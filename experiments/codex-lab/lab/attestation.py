"""Lab-only snapshot signature, offline trust anchor and local failure signal."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

DOMAIN = "crest-lab-snapshot-v1"
WINDOW = 48*3600


def canonical(obj):
    return json.dumps(obj,sort_keys=True,separators=(",",":")).encode()


def metadata(root, scope, stamp):
    return dict(version=1, scope=scope, created=stamp,
                sha256=hashlib.sha256((root/"snapshot.age").read_bytes()).hexdigest())


def ssh(args, data):
    return subprocess.run(["ssh-keygen","-Y",*args],input=data,capture_output=True,
                          check=True,timeout=15,env={"PATH":os.defpath}).stdout


def seal(root, tools, scope, now):
    data=canonical(metadata(root,scope,now))
    signature=ssh(["sign","-f",tools/"signing","-n",DOMAIN],data)
    (root/"manifest.json").write_bytes(data)
    (root/"manifest.sig").write_bytes(signature)
    verify(root,tools,scope,now)


def verify(root,tools,scope,now,*,fresh=True):
    data=(root/"manifest.json").read_bytes()
    ssh(["verify","-f",tools/"allowed_signers","-I","lab-backup","-n",DOMAIN,
         "-s",root/"manifest.sig"],data)
    stamp=json.loads(data)["created"]
    if type(stamp) is not int or data!=canonical(metadata(root,scope,stamp)):
        raise ValueError("snapshot mismatch")
    if stamp>now+300 or (fresh and now-stamp>WINDOW):
        raise ValueError("snapshot outside recovery window")
    high=tools/"latest-verified"
    if high.exists():
        prev=json.loads(high.read_bytes())
        if stamp<prev["created"] or (stamp==prev["created"] and json.loads(data)!=prev):
            raise ValueError("rollback")
    return stamp


def atomic(path,data):
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as out:
        out.write(data)
    os.replace(out.name,path)


def monitor(tools, operation):
    status=Path(tools)/"backup-status"
    try:
        operation()
    except BaseException:
        print("ALERT: Lab backup failed",file=sys.stderr,flush=True)
        atomic(status,canonical(dict(ok=False,at=int(time.time()))))
        raise
    atomic(status,canonical(dict(ok=True,at=int(time.time()))))


def health(tools):
    state=json.loads((Path(tools)/"backup-status").read_bytes())
    if state["ok"] is not True or not 0<=time.time()-state["at"]<=WINDOW:
        raise RuntimeError("missing, late or failed Lab backup")
