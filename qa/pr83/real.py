"""E: PR 80 — (e) with the REAL git on a temp clone (the runner executes the commands directly; the "tests" are a
harmless python): which changes count as clean?"""
import os, subprocess, sys, tempfile
sys.path.insert(0, ".")
from arh import verify as V
import tests.test_admin as T
cfg = dict(T.cfg()); role = sorted(cfg["roles"])[0]
cfg["verification"] = {"research_tests": {"repo": "research", "role": role, "argv": ["python", "-c", "pass"], "timeout": "1min"}}
def git(d, *a): subprocess.run(["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t" + chr(64) + "example.invalid", *a], check=True, capture_output=True)
class R:
    def as_role(self, r, argv, cwd, timeout):
        argv = [sys.executable if x.endswith("/py") else x for x in argv]
        return subprocess.run(argv, cwd=cwd, capture_output=True, text=True, env={"PATH": os.environ["PATH"], "HOME": "/tmp", "GIT_CONFIG_NOSYSTEM": "1"})
def case(label, prepare):
    d = tempfile.mkdtemp(); git(d, "init", "-q"); open(d + "/test_a.py", "w").write("x = 1\n"); git(d, "add", "."); git(d, "commit", "-qm", "c")
    prepare(d); open(d + "/../py" + os.path.basename(d), "w").close()
    p = V.Paths(); p.clone = lambda *a: d; p.python = lambda *a: d + "/../py" + os.path.basename(d)
    p.python = lambda *a: d + "/.git/py"; open(d + "/.git/py", "w").close()
    res = V.check_research_tests(cfg, R(), p)
    print("  %-52s -> %s %s" % (label, res[0], res[1][-40:]))
case("clean", lambda d: None)
case("modified tracked file", lambda d: open(d + "/test_a.py", "a").write("y = 2\n"))
case("untracked conftest.py", lambda d: open(d + "/conftest.py", "w").write("# skips\n"))
case("untracked conftest.py + status.showUntrackedFiles=no", lambda d: (open(d + "/conftest.py", "w").write("# skips\n"), git(d, "config", "status.showUntrackedFiles", "no")))
case("modified file marked assume-unchanged", lambda d: (git(d, "update-index", "--assume-unchanged", "test_a.py"), open(d + "/test_a.py", "a").write("y = 2\n")))
case("untracked conftest.py listed in .git/info/exclude", lambda d: (open(d + "/conftest.py", "w").write("#\n"), open(d + "/.git/info/exclude", "a").write("conftest.py\n")))
print("== further")
case("clean, with an ignored file by a committed .gitignore", lambda d: (open(d + "/.gitignore", "w").write("*.log\n"), git(d, "add", ".gitignore"), git(d, "commit", "-qm", "i"), open(d + "/a.log", "w").write("x")))
case("skip-worktree file changed", lambda d: (git(d, "update-index", "--skip-worktree", "test_a.py"), open(d + "/test_a.py", "a").write("y\n")))
case("untracked file hidden by core.excludesFile", lambda d: (open(d + "/conftest.py", "w").write("#\n"), open(d + "/.git/x", "w").write("conftest.py\n"), git(d, "config", "core.excludesFile", d + "/.git/x")))
def stat_trick(d):
    import time
    git(d, "config", "core.checkStat", "minimal"); git(d, "config", "core.trustctime", "false")
    s = os.stat(d + "/test_a.py"); time.sleep(1.1); git(d, "status")
    open(d + "/test_a.py", "w").write("x = 2\n"); os.utime(d + "/test_a.py", ns=(s.st_atime_ns, s.st_mtime_ns))
case("same-size change with the old mtime (checkStat=minimal)", stat_trick)
