"""E: PR 78 — the dispatch lock: held by a running dispatch (timeout, interrupt), held by the deploy; SIGHUP under
nohup. sandbox2.sh only (fake users / systemctl)."""
import contextlib, io, json, os, runpy, signal, sys, threading, time
sys.path.insert(0, ".")
buf = io.StringIO()
src = open("/mnt/extra/p.py").read().split('print("== control")')[0]
ns = {}; exec(compile(src, "p", "exec"), ns)
dp, T, world, deploy, ad = ns["dp"], ns["T"], ns["world"], ns["deploy"], ns["ad"]
from arh import dispatch as D, config as C, __main__ as m
dp.DISPATCH_WAIT = 1.5
r, fn, timer, log, sw = world()
deploy(r, fn)
lock = dp.under(r, C.load(T.PROFILE)["deploy"]["state"]) + "/locks/dispatch"
print("lock file exists:", os.path.exists(lock))
for label, intr in (("a dispatch run holds the lock past the limit", False), ("Ctrl-C while waiting for it", True)):
    timer["s"] = "enabled"; log.clear()
    with D.try_lock(lock) as got:
        if intr:
            threading.Timer(0.5, lambda: os.kill(os.getpid(), signal.SIGINT)).start()
        try:
            deploy(r, fn); out = "returned"
        except dp.DeployError as e:
            out = "DeployError(%s) report=%s timer ok %s | %s" % (e.step, None if e.report is None else sorted(e.report), (e.report or {}).get("timer", {}).get("ok"), e.problems[0][-34:])
        except KeyboardInterrupt as e:
            out = "KeyboardInterrupt, arh_timer=%s" % getattr(e, "arh_timer", None)
    print("  %-46s timer left %-8s | %s" % (label, timer["s"], out))
print("== while the deploy runs, a dispatch cannot take the lock")
seen = []
def admin_check(cfg, dry_run, system_root, **kw):
    with D.try_lock(lock) as got:
        seen.append(got)
    return fn(cfg, dry_run, system_root, **kw)
admin_check.sys = fn.sys
deploy(r, admin_check)
with D.try_lock(lock) as got:
    print("  dispatch got the lock during deploy:", seen, "| after:", got)
print("== SIGHUP when it was already ignored (nohup)")
state = {}
def fake_deploy(*a, **k):
    state["handler"] = signal.getsignal(signal.SIGHUP)
    return {"ready_to_start": False}
signal.signal(signal.SIGHUP, signal.SIG_IGN)
from unittest import mock
with mock.patch.object(m.deploy, "deploy", fake_deploy), contextlib.redirect_stdout(io.StringIO()):
    m.main(["deploy", "--profile", T.PROFILE, "--system", "--apply"])
print("  during the deploy SIGHUP is", "ignored" if state["handler"] == signal.SIG_IGN else "turned into an interrupt")
