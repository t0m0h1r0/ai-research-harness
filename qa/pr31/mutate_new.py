"""E (QA) of PR #31: mutations of the new rules. Usage: python3 mutate_new.py <tree> <scratch>"""
import os, shutil, subprocess, sys
C, Q = "arh/config.py", "arh/queue.py"
M = [
 (C, 'if isinstance(q, dict) and (not isinstance(q.get("repo"), str) or q.get("repo") not in repos):', 'if isinstance(q, dict) and q.get("repo") not in repos:', "non-str repo crashes again"),
 (C, 'errors.append(f"roles.{r}.queue[{i}].labels_all: 空（条件の無いキュー）")', 'pass', "empty labels_all accepted"),
 (C, 'errors.append(f"roles.{r}.wake: 空（起動の条件が無い）")', 'pass', "empty wake accepted"),
 (C, 'errors.append("resources.cpu_cores_max: 1 以上")', 'pass', "cpu_cores_max < 1 accepted"),
 (C, 'errors.append("resources.gpus: 0 以上")', 'pass', "negative gpus accepted"),
 (C, 'errors.append("dependencies.reference_solver: source と rev の文字列だけ")', 'pass', "free-form reference_solver accepted"),
 (C, 'if rs is None or not isinstance(rs, dict)', 'if rs is not None and not isinstance(rs, dict)', "absent reference_solver not listed as unpinned (a)"),
 (C, '(?<![A-Za-z0-9.])/(root|home/[^/\\s]+)(?![A-Za-z0-9])', '^/(root|home/[^/]+)(/|$)', "home path anchored again"),
 (C, 'r"session_[0-9A-Za-z]{16,}"', 'r"\\bsession_[0-9A-Za-z]{16,}\\b"', "session id boundary back"),
 (Q, 'out.append((STRUCTURAL, f"優先度のラベルが複数', 'out.append((STALE, f"優先度のラベルが複数', "two priorities not structural"),
 (Q, 's.get("state") not in ("idle", "running", "rate_limited", "failed"):', 's.get("state") == "unknown":', "unlisted session state woken"),
]
tree, scratch = sys.argv[1], sys.argv[2]
for i, (f, a, b, what) in enumerate(M):
    d = os.path.join(scratch, "n%d" % i); shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(tree, d, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    s = open(os.path.join(d, f)).read()
    if s.count(a) != 1: print("SKIP(%d) %s" % (s.count(a), what)); continue
    open(os.path.join(d, f), "w").write(s.replace(a, b))
    r = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], cwd=d, capture_output=True, timeout=200)
    print("%-8s %s" % ("killed" if r.returncode else "SURVIVED", what), flush=True); shutil.rmtree(d)
