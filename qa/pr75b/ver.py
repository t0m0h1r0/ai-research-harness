"""E: (e) when the version cannot be read / the tree is dirty."""
import sys, subprocess, os, tempfile
sys.path.insert(0, ".")
from arh import verify as V
import tests.test_admin as T
cfg = dict(T.cfg()); role = sorted(cfg["roles"])[0]
cfg["verification"] = {"research_tests": {"repo": "research", "role": role, "argv": ["python", "-m", "pytest"], "timeout": "1min"}}
d = tempfile.mkdtemp(); open(d + "/py", "w").close()
paths = V.Paths(); paths.clone = lambda *a: d; paths.python = lambda *a: d + "/py"
for label, rev, st in (("version readable, clean", (0, "a" * 40), (0, "")), ("rev-parse fails", (128, ""), (0, "")), ("status fails", (0, "a" * 40), (128, "")), ("dirty tree", (0, "a" * 40), (0, " M x.py"))):
    class R:
        def as_role(self, r, argv, cwd, timeout):
            c, o = rev if "rev-parse" in argv else st if "status" in argv else (0, "")
            return subprocess.CompletedProcess(argv, c, o, "")
    print("  %-26s -> %s" % (label, V.check_research_tests(cfg, R(), paths)))
