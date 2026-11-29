"""E (QA): mutations of arh/hooks/pre-push (7541549). Usage: python3 mutate.py <tree> <scratch>"""
import os, shutil, subprocess, sys
H = "arh/hooks/pre-push"
M = [
 ('tgit() { env -u GIT_DIR -u', 'tgit() { env -u', "GIT_DIR not removed for the tool checks"),
 ('[ -r "$ARH_TOOL_LOCAL/pin" ] || fail', '[ -r "$ARH_TOOL_LOCAL/pin" ] || true ||', "missing pin accepted (check)"),
 ('[ -n "$pin" ] && [ "$head" = "$pin" ] || fail', 'true || fail', "pin not compared"),
 ('st=$(tgit status --porcelain 2>/dev/null) || fail', 'st=$(tgit status --porcelain 2>/dev/null) || true ||', "status failure accepted"),
 ('[ -z "$st" ] || fail', 'true || fail', "modified tool accepted"),
 ('exec python3 -I ', 'exec python3 ', "tool run without -I"),
 ('[ -r "$ARH_TOOL_LOCAL/leak-local.toml" ] || fail', 'true || fail', "(covered by the tool itself?) missing list"),
 ('#!/bin/sh', '#!/bin/sh\n# no-op', "(control: no-op, must survive)"),
]
tree, scratch = sys.argv[1], sys.argv[2]
for i, (a, b, what) in enumerate(M):
    d = os.path.join(scratch, "k%d" % i); shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(tree, d, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    s = open(os.path.join(d, H)).read()
    if s.count(a) != 1: print("SKIP(%d) %s" % (s.count(a), what)); continue
    open(os.path.join(d, H), "w").write(s.replace(a, b))
    r = subprocess.run([sys.executable, "-m", "unittest", "tests.test_leakcheck"], cwd=d, capture_output=True, timeout=200)
    print("%-8s %s" % ("killed" if r.returncode else "SURVIVED", what), flush=True); shutil.rmtree(d)
