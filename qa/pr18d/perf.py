"""E (QA) of PR #18 (761933a): time of _added_lines (difflib) vs size, synthetic; and on the modifications recorded in a
repository's history (public repo; sizes and times only). cwd = the PR's tree.
Usage: python perf.py synth | python perf.py repo <clone> <rev>"""
import json, random, signal, subprocess, sys, time
sys.path.insert(0, "."); from arh import leakcheck as L
class Late(Exception): pass
def _late(*a): raise Late
signal.signal(signal.SIGALRM, _late)
def timed(new, olds, limit):
    signal.alarm(limit); t = time.time()
    try: L._added_lines(new, olds); return time.time() - t
    except Late: return None
    finally: signal.alarm(0)
if sys.argv[1] == "synth":
    for n in (500, 1000, 2000, 4000, 8000):
        random.seed(1); data = {"series": [[i, random.random()] for i in range(n)]}
        old = json.dumps(data, indent=1).encode()
        for row in data["series"][::10]: row[1] = random.random()
        new = json.dumps(data, indent=1).encode(); t = timed(new, [old], 300)
        print("%6d lines, %d changed: %s" % (new.count(b"\n") + 1, len(data["series"][::10]), "> 300 s" if t is None else "%.2f s" % t), flush=True)
else:
    repo, rev = sys.argv[2], sys.argv[3]
    def git(*a): return subprocess.run(["git", *a], cwd=repo, capture_output=True, check=True).stdout
    res, seen = [], 0
    for c in git("rev-list", "--no-merges", rev).decode().split():
        for path, (new_sha, olds) in L._changed_blobs(c, repo).items():
            if olds[0] is None: continue
            new, old = git("cat-file", "blob", new_sha), git("cat-file", "blob", olds[0])
            if L._is_binary(new) or new.count(b"\n") < 2000: continue
            seen += 1; t = timed(new, [old], 60)
            res.append((1e9 if t is None else t, new.count(b"\n"), c[:7], path))
    res.sort(reverse=True)
    print("modifications of text files >= 2000 lines:", seen, "| over 10 s:", sum(r[0] > 10 for r in res))
    for t, n, c, p in res[:6]: print("  %s %7d lines %s %s" % (c, n, "> 60 s" if t == 1e9 else "%5.1f s" % t, p))
