"""Read-only inventory. No submit, retry, fetch, push or checkout."""
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import role

CONFIG = ".arh-handover.json"


def require(ok):
    if not ok:
        raise ValueError("incomplete or ambiguous inventory")


def read(path):
    path = Path(path)
    require(not path.is_symlink() and path.is_file())
    return json.loads(path.read_bytes())


def command(*args):
    return subprocess.run(args, capture_output=True, check=True, timeout=60, text=True).stdout


def issues(repo, call):
    pages = json.loads(call("gh","api","--paginate","--slurp",
                            f"repos/{repo}/issues?state=open&per_page=100"))
    require(isinstance(pages,list) and pages)
    rows = {}
    for page in pages:
        require(isinstance(page,list))
        for item in page:
            key = str(item["number"])
            require(key not in rows)
            entry = dict(updated=item["updated_at"], labels=sorted(x["name"] for x in item["labels"]))
            if "pull_request" in item:
                pr = json.loads(call("gh","pr","view",key,"--repo",repo,"--json",
                                     "headRefOid,reviewDecision,reviewRequests,isDraft"))
                entry.update(head=pr["headRefOid"],decision=pr["reviewDecision"] or "pending",
                             requests=sorted(json.dumps(x,sort_keys=True) for x in pr["reviewRequests"]),
                             draft=pr["isDraft"])
            rows[key] = entry
    return rows


def branches(path, call):
    def git(*args):
        return call("git","--no-optional-locks","-C",path,*args)
    remote = {}
    for line in git("ls-remote","--heads","origin").splitlines():
        sha,ref = line.split()
        remote[ref] = sha
    local = {}
    for line in git("for-each-ref","--format=%(objectname) %(refname)","refs/heads").splitlines():
        sha,ref = line.split()
        if remote.get(ref) != sha:
            local[ref] = sha
    return dict(unmatched=local, dirty=bool(git("status","--porcelain","--untracked-files=normal")),
                detached=not bool(git("branch","--show-current").strip()))


def inventory(work, generation, call=None):
    call = call or command
    cfg = read(Path(work)/CONFIG)
    require(type(generation) is int and generation>0)
    require(set(cfg["repos"]) == set(role.REPOS))
    state = read(cfg["state"])
    ledger = read(cfg["ledger_show"])
    require(state["generation"] == generation)
    endpoint = state["ledger_id"]
    require(isinstance(endpoint,str) and endpoint.strip() and endpoint==ledger["ledger_id"])
    reserved = ledger["reserved"]
    require(isinstance(reserved,dict) and isinstance(state["running"],list))
    jobs = {}
    seen = set()
    for row in state["running"]:
        jid,token,rev = (row[k] for k in ("id","reservation","output_revision"))
        require(all(isinstance(x,str) and x.strip() for x in (jid,token,rev)))
        require(jid not in jobs and token not in seen)
        amounts = reserved[token]
        require(isinstance(amounts,list) and len(amounts)>=3 and
                all(type(v) in (int,float) and math.isfinite(v) and v>=0 for v in amounts[:3]))
        jobs[jid] = dict(reservation=token, output_revision=rev, amounts=amounts)
        seen.add(token)
    require(seen == set(reserved))
    def ids(key):
        seq = state[key]
        require(isinstance(seq,list) and all(isinstance(x,str) and x.strip() for x in seq))
        return sorted(seq)
    result = dict(generation=generation, ledger=endpoint, running=jobs, paused=ledger.get("paused"),
                  approvals=ids("approvals"), posts=ids("posts"), verdicts=ids("verdicts"),
                  tickets={repo:issues(repo,call) for repo in role.REPOS},
                  branches={repo:branches(cfg["repos"][repo],call) for repo in role.REPOS})
    for data in (state,ledger):
        require(0 <= time.time()-data["observed_at"] <= 300)
    require(read(cfg["state"])==state and read(cfg["ledger_show"])==ledger)
    return result


def fingerprint(report):
    require(not report["posts"])
    for b in report["branches"].values():
        require(not (b["dirty"] or b["detached"] or b["unmatched"]))
    return hashlib.sha256(json.dumps(report,sort_keys=True,allow_nan=False).encode()).hexdigest()


def reconcile(work, generation, expected=None):
    digest = fingerprint(inventory(work,generation))
    if expected is not None:
        require(digest == expected)
    return digest


if __name__ == "__main__":
    report = inventory(sys.argv[1],int(sys.argv[2]))
    print(json.dumps(report,ensure_ascii=False,sort_keys=True,indent=2))
    fingerprint(report)
