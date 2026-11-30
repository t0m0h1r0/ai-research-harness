"""E: PR 63 — a previously enabled timer when authentication (verification item b) or the Claude version (item a) fails."""
import sys, runpy
sys.path.insert(0, ".")
import io, contextlib
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    ns = runpy.run_path("/mnt/extra/p.py")
case, doctor = ns["case"], ns["doctor"]
ok = doctor.PASS
def doc(bad):
    return {"run_doctor": True, "doctor_fn": lambda *a, **k: [doctor.Check(n, doctor.FAIL if n == bad else ok, "x")
            for n in ("claude:auth", "github:auth", "claude:version")]}
for bad in ("claude:auth", "github:auth", "claude:version"):
    case("doctor: %s FAIL" % bad, deploy_kw=doc(bad))
from arh import __main__ as m
for argv in (["--enable-timer"], ["--enable-t"], ["--enable-timer", "--dry-run"], ["--enable-timer", "--disable-timer"]):
    with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
        try: rc = m.main(["deploy-admin", "--profile", ns["T"].PROFILE] + argv)
        except SystemExit as e: rc = "SystemExit %s" % e.code
    print("deploy-admin", " ".join(argv), "->", rc)
