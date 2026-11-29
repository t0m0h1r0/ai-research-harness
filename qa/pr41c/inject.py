"""E: break the guards of PR 40's tests one way at a time, in a copy, and run tests.test_admin inside sandbox.sh.
usage: inject.py <repo> <workdir>   — counts the commands that reached the (fake) real programs."""
import os, shutil, subprocess, sys
repo, work = sys.argv[1], sys.argv[2]
here = os.path.dirname(os.path.abspath(__file__))
G = "if sysx.root != \"/\" and not sysx.fake and not dry_run:"
CG = "if a.root != \"/\" and not a.dry_run:"
FORGOT = '''

class ForgotFake(unittest.TestCase):
    def test_forgot_the_fake(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        dp.deploy(PROFILE, None, t.name + "/r", claude_home=t.name + "/c", home=t.name + "/h", run_doctor=False)
        ad.run_admin(cfg(), sysx=ad.Sys(root=t.name + "/r"), require_root=False)
'''
OLDCALL = [("arh/admin.py", "run: Callable[..., Any] | None = None", "run: Callable[..., Any] = subprocess.run"),
           ("arh/admin.py", "(self.run or subprocess.run)(argv, **kw)", "self.run(argv, **kw)")]
CASES = {
    "no change": [],
    "run_admin guard removed": [("arh/admin.py", G, "if False:")],
    "both guards removed": [("arh/admin.py", G, "if False:"), ("arh/__main__.py", CG, "if False:")],
    "both guards removed + a test that forgets the fake": [("arh/admin.py", G, "if False:"),
        ("arh/__main__.py", CG, "if False:"), ("tests/test_admin.py", "\n\nif __name__ ==", FORGOT + "\n\nif __name__ ==")],
    "default runner bound at class definition again (form before cf812b3)": OLDCALL,
    "the net of setUpModule not started": [("tests/test_admin.py", "_net.start()", "pass"), ("tests/test_admin.py", "_net.stop()", "pass")],
}
for name, edits in CASES.items():
    d = os.path.join(work, "m"); shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(repo, d, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    for f, a, b in edits:
        p = os.path.join(d, f); s = open(p).read(); assert s.count(a) == 1, (name, a); open(p, "w").write(s.replace(a, b))
    r = subprocess.run([os.path.join(here, "sandbox.sh"), d, "python3", "-m", "unittest", "tests.test_admin"],
                       capture_output=True, text=True, timeout=300)
    out = r.stdout + r.stderr
    verdict = [l for l in out.splitlines() if l.startswith(("OK", "FAILED", "Ran "))]
    hit = [l for l in out.splitlines() if l.startswith("REAL-COMMAND-REACHED")]
    print("== %s\n   tests: %s | commands that reached the real programs' paths: %d" % (name, " ".join(verdict), len(hit)))
    for l in hit[:6]:
        print("     " + l)
