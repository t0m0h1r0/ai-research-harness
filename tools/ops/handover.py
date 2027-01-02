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
    env = dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0")
    return subprocess.run(args, capture_output=True, check=True, timeout=60, text=True, env=env).stdout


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


def git_read(path, call, *args):
    return call("git", "--no-optional-locks", "-C", str(path), *args)


def branches(path, call):
    def git(*args):
        return git_read(path, call, *args)
    remote = {}
    for line in git("ls-remote", "--heads", "origin").splitlines():
        sha, ref = line.split()
        remote[ref] = sha
    main = remote.get("refs/heads/main")
    local = {}
    for line in git("for-each-ref", "--format=%(objectname) %(refname)", "refs/heads").splitlines():
        sha, ref = line.split()
        if remote.get(ref) == sha or sha == main:
            continue
        # Do not fetch. A missing main object or incomplete history must not imply ancestry.
        if main:
            try:
                if git("merge-base", sha, main).strip() == sha:
                    continue
            except subprocess.CalledProcessError:
                pass
        local[ref] = sha
    return dict(main=main, unmatched=local,
                dirty=bool(git("status", "--porcelain", "--untracked-files=normal")),
                detached=not bool(git("branch", "--show-current").strip()))


def workspaces(work, repos, call):
    """Configured external clones plus all clones under WORK and their linked worktrees."""
    roots = set()
    expected = {}
    for name, paths in repos.items():
        if isinstance(paths, str):
            paths = [paths]
        require(isinstance(paths, list) and paths)
        for path in paths:
            require(isinstance(path, str) and Path(path).is_absolute())
            root = Path(path).resolve(strict=True)
            require(root not in expected)
            expected[root] = name
            roots.add(root)

    def fail(error):
        raise error

    for parent, dirs, files in os.walk(work, onerror=fail, followlinks=False):
        if ".git" in files or ".git" in dirs:
            roots.add(Path(parent).resolve(strict=True))
        if ".git" in dirs:
            dirs.remove(".git")
    paths = set(roots)
    for root in sorted(roots):
        entries = git_read(root, call, "worktree", "list", "--porcelain", "-z").split("\0")
        linked = {Path(entry[9:]).resolve(strict=True) for entry in entries if entry.startswith("worktree ")}
        require(root in linked)
        paths.update(linked)
    reports = {}
    for path in sorted(paths):
        url = git_read(path, call, "remote", "get-url", "origin").strip().removesuffix(".git")
        if url.startswith("https://github.com/"):
            owner = url.removeprefix("https://github.com/")
        else:
            user, sep, address = url.removeprefix("ssh://").partition("@")
            host, _, owner = address.partition("/" if url.startswith("ssh://") else ":")
            require(user == "git" and sep and host == "github.com")
        require(owner in role.REPOS and expected.get(path, owner) == owner)
        reports[str(path)] = dict(repo=owner, **branches(path, call))
    return reports


def inventory(work, generation, call=None, *, not_before=0):
    call = call or command
    cfg = read(Path(work)/CONFIG)
    require(type(generation) is int and generation>0)
    require(set(cfg["repos"]) == set(role.REPOS))
    state = read(cfg["state"])
    ledger = read(cfg["ledger_show"])
    require(type(state["generation"]) is int and state["generation"] == generation)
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
        jobs[jid] = dict(reservation=token, output_revision=rev, h=amounts[0], used=amounts[1], GB=amounts[2])
        seen.add(token)
    require(seen == set(reserved))
    def ids(key):
        seq = state[key]
        require(isinstance(seq,list) and all(isinstance(x,str) and x.strip() for x in seq))
        return sorted(seq)
    result = dict(generation=generation, ledger=endpoint, running=jobs, paused=ledger.get("paused"),
                  approvals=ids("approvals"), posts=ids("posts"), verdicts=ids("verdicts"),
                  tickets={repo:issues(repo,call) for repo in role.REPOS},
                  branches=workspaces(work, cfg["repos"], call))
    # Read again after network calls. A new sample of the same jobs may advance used.
    next_state = read(cfg["state"])
    next_ledger = read(cfg["ledger_show"])
    now = time.time()
    for data in (state, ledger, next_state, next_ledger):
        require(not_before <= data["observed_at"] <= now and now-data["observed_at"] <= 300)
    require(read(Path(work)/CONFIG) == cfg and next_state == dict(state, observed_at=next_state["observed_at"]))
    require(next_ledger["ledger_id"] == endpoint and next_ledger.get("paused") == result["paused"])
    require(isinstance(next_ledger["reserved"], dict) and set(next_ledger["reserved"]) == seen)
    for job in jobs.values():
        latest = next_ledger["reserved"][job["reservation"]]
        require(isinstance(latest, list) and len(latest) >= 3 and
                all(type(v) in (int, float) and math.isfinite(v) and v >= 0 for v in latest[:3]))
        require((latest[0], latest[2]) == (job["h"], job["GB"]))
        job["used"] = latest[1]
    return result


def fingerprint(report):
    require(not report["posts"])
    main = {}
    for b in report["branches"].values():
        require(not (b["dirty"] or b["detached"] or b["unmatched"]))
        require(b["main"] and main.setdefault(b["repo"], b["main"]) == b["main"])
    require(set(main) == set(role.REPOS))
    # Paths and number of clean clones can differ between hosts. Usage advances during transfer.
    stable = {jid: {k: v for k, v in job.items() if k != "used"}
              for jid, job in report["running"].items()}
    canonical = dict(report, running=stable, branches=main)
    return hashlib.sha256(json.dumps(canonical, sort_keys=True, allow_nan=False).encode()).hexdigest()


def reconcile(work, generation, expected=None, *, not_before=0):
    digest = fingerprint(inventory(work, generation, not_before=not_before))
    if expected is not None:
        require(digest == expected)
    return digest


if __name__ == "__main__":
    report = inventory(sys.argv[1],int(sys.argv[2]))
    print(json.dumps(report,ensure_ascii=False,sort_keys=True,indent=2))
    print("inventory-sha256", fingerprint(report))
