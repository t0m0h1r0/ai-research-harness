"""Lab-only snapshot signature, offline trust anchor and local failure signal."""
from datetime import datetime, timezone
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

DOMAIN = "crest-lab-snapshot-v1"
WINDOW = 48*3600


def canonical(obj):
    return json.dumps(obj,sort_keys=True,separators=(",",":")).encode()


def audience(pubs):
    hashes=sorted(hashlib.sha256(pub.encode("ascii")).hexdigest() for pub in pubs)
    return dict(count=len(hashes), hashes=hashes)


def metadata(root, scope, stamp, recipients):
    if not isinstance(recipients,dict) or set(recipients)!={"count","hashes"}:
        raise ValueError("invalid recipients")
    hashes=recipients["hashes"]
    if (not isinstance(hashes,list) or len(hashes) not in (1,2) or
            type(recipients["count"]) is not int or recipients["count"]!=len(hashes) or
            not all(isinstance(x,str) and re.fullmatch("[a-f0-9]{64}",x) for x in hashes) or
            hashes!=sorted(set(hashes))):
        raise ValueError("invalid recipient hashes")
    return dict(version=3, scope=scope, created=stamp, recipients=recipients,
                sha256=hashlib.sha256((root/"snapshot.age").read_bytes()).hexdigest())


def ssh(args, data):
    return subprocess.run(["ssh-keygen","-Y",*args],input=data,capture_output=True,
                          check=True,timeout=15,env={"PATH":os.defpath}).stdout


def seal(root, tools, scope, now, pubs):
    data=canonical(metadata(root,scope,now,audience(pubs)))
    signature=ssh(["sign","-f",tools/"signing","-n",DOMAIN],data)
    (root/"manifest.json").write_bytes(data)
    (root/"manifest.sig").write_bytes(signature)
    verify(root,tools,scope,now)


def verify(root,tools,scope,now,*,fresh=True,accept_stale=None):
    data=(root/"manifest.json").read_bytes()
    ssh(["verify","-f",tools/"allowed_signers","-I","lab-backup","-n",DOMAIN,
         "-s",root/"manifest.sig"],data)
    manifest=json.loads(data)
    stamp=manifest["created"]
    if type(stamp) is not int or data!=canonical(metadata(root,scope,stamp,manifest["recipients"])):
        raise ValueError("snapshot mismatch")
    if stamp>now+300:
        raise ValueError("snapshot outside recovery window")
    high=tools/"latest-verified"
    if high.exists():
        prev=json.loads(high.read_bytes())
        if stamp<prev["created"] or (stamp==prev["created"] and json.loads(data)!=prev):
            raise ValueError("rollback")
    if fresh:
        digest=hashlib.sha256(data).hexdigest()
        print("Signed snapshot",datetime.fromtimestamp(stamp,timezone.utc).isoformat(),
              "manifest SHA-256",digest,file=sys.stderr)
        if accept_stale is not None and accept_stale!=digest:
            raise ValueError("wrong manifest digest")
        if now-stamp>WINDOW and accept_stale is None:
            raise ValueError("older than 48 hours; verify manifest before --accept-stale")
    return stamp


def atomic(path,data):
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as out:
        out.write(data)
    os.replace(out.name,path)


def monitor(tools, operation):
    status=Path(tools)/"backup-status"
    atomic(status,canonical(dict(ok=False,at=int(time.time()))))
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
