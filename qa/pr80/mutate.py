import subprocess, sys
f = "arh/verify.py"; s = open(f).read()
for name, old, new in [("no-op control", "doubt = None\n", "doubt = None\n"),
    ("unknown version passes", 'if head is None or clean is None:', 'if False:'),
    ("dirty counted", 'elif not clean:', 'elif False:'),
    ("(f) ignores doubt", '_passed("sha256 が一致" + why, doubt)', '_passed("sha256 が一致" + why, None)'),
    ("(e) ignores doubt", '_passed("終了 0" + why, doubt)', '_passed("終了 0" + why, None)')]:
    assert s.count(old) == 1, name
    open(f, "w").write(s.replace(old, new))
    p = subprocess.run([sys.executable, "-m", "unittest", "tests.test_verify"], capture_output=True, text=True, timeout=300)
    print("%-26s %s" % (name, "pass (SURVIVED)" if p.returncode == 0 else "fail (killed)"), flush=True)
open(f, "w").write(s)
