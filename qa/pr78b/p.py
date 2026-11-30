"""E: PR 63 — a judge timer that is ALREADY enabled, through the single entry with the REAL admin stage (fake users,
recorded commands), when something goes wrong. Run only through sandbox2.sh. The fake systemctl keeps timer state."""
import contextlib, io, json, os, subprocess, sys, tempfile
sys.path.insert(0, ".")
from arh import deploy as dp, admin as ad, __main__ as m, doctor
import tests.test_admin as T
assert os.statvfs("/").f_flag & os.ST_RDONLY
t = tempfile.mkdtemp(); os.chmod(t, 0o755); os.makedirs(t + "/ch/sessions")
n = [0]

def world(fail=None, state_after_disable="disabled", isenabled=None):
    """returns (admin_fn, timer dict, calls, switch). fail(argv) -> True makes that command fail, once switch['on']."""
    n[0] += 1
    r = t + "/r%d" % n[0]; os.makedirs(r + "/etc"); os.chmod(r, 0o755)
    s = T.FakeSys(r); timer = {"s": "disabled"}; sw = {"on": False}; log = []
    base = s.run or s.fake_run
    def run(argv, **k):
        log.append(list(argv))
        if sw["on"] and fail and fail(argv):
            return subprocess.CompletedProcess(argv, 1, "", "boom")
        res = base(argv, **k)
        if argv[:2] == ["systemctl", "enable"]: timer["s"] = "enabled"
        if argv[:2] == ["systemctl", "disable"]: timer["s"] = state_after_disable if sw["on"] else "disabled"
        if argv[:2] == ["systemctl", "is-active"]:
            return subprocess.CompletedProcess(argv, 0, ("active" if timer["s"].startswith("enabled") else "inactive") + "\n", "")
        if argv[:2] == ["systemctl", "is-enabled"]:
            v = timer["s"] if not (sw["on"] and isenabled is not None) else isenabled
            return subprocess.CompletedProcess(argv, 0, v + "\n", "")
        return res
    s.run = run
    def admin_fn(cfg, dry_run, system_root, **kw):
        return ad.run_admin(cfg, dry_run=dry_run, sysx=s, require_root=False, **kw)
    admin_fn.sys = s
    return r, admin_fn, timer, log, sw

def deploy(r, fn, **kw):
    kw.setdefault("run_doctor", False)
    return dp.deploy(T.PROFILE, None, None, claude_home=t + "/ch", system=True, apply=True, system_root=r,
                     homes_fn=lambda: [], admin_fn=fn, timer_stop_fn=lambda root: ad.stop_timer(fn.sys), verify_fn=lambda *a: {}, repos_fn=lambda *a: [], **kw)

def case(label, before=None, **w):
    kw = w.pop("deploy_kw", {})
    r, fn, timer, log, sw = world(**w)
    deploy(r, fn)                       # first deployment (clean)
    timer["s"] = "enabled"; sw["on"] = True; log.clear()      # "enabled earlier"
    if before: before(r)
    try:
        rep = deploy(r, fn, **kw); out = "returns; timer_state=%s, timer_disabled=%s" % (rep.get("timer_state"), "yes" if "timer_disabled" in rep else "no")
    except dp.DeployError as e:
        sts = [(x["stage"], x.get("timer")) for x in ((e.report or {}).get("admin") or {}).get("stages", [])]
        out = "DeployError(%s); report timer: %s" % (e.step, {k: (e.report or {}).get("timer", {}).get(k) for k in ("ok", "state")})
    except BaseException as e:
        out = "%s escapes; timer on exception: %s" % (type(e).__name__, getattr(e, "arh_timer", None) and e.arh_timer["state"])
    print("%-74s fake timer left %-8s | disable run %-5s | %s" % (label, timer["s"], any(c[:2] == ["systemctl", "disable"] for c in log), out))

print("== control")
case("verification not PASS (the current state of the tool)")
print("== an admin stage fails on the later run (the timer was enabled before)")
case("daemon-reload fails (scheduling stage)", fail=lambda a: a[:2] == ["systemctl", "daemon-reload"])
case("loginctl fails (os-users stage), linger missing", fail=lambda a: a[0] in ("loginctl", "useradd", "usermod", "groupadd"),
     before=None)
def cfgfile(r):
    import arh.config as c
    return r + c.load(T.PROFILE)["deploy"]["config"] + "/profile.toml"
def break_unit(r):
    os.chmod(cfgfile(r), 0o666)
case("deployed profile made world-writable (before the later run)", before=break_unit)
def no_linger(r):
    import shutil; shutil.rmtree(r + "/var/lib/systemd/linger")
case("linger lost and loginctl fails (os-users stage)", before=no_linger, fail=lambda a: a[0] == "loginctl")
print("== the deployment stops before the admin stage")
def conflict(r):
    import glob
    open(cfgfile(r), "a").write("# changed\n")
case("a deployed file was changed by hand (inspect conflict)", before=conflict)
case("preflight FAIL (doctor)", deploy_kw={"run_doctor": True, "doctor_fn": lambda *a, **k: [doctor.Check("x", doctor.FAIL, "x")]})
def boom(*a, **k): raise RuntimeError("doctor crashed")
case("doctor raises", deploy_kw={"run_doctor": True, "doctor_fn": boom})
print("== the disable itself")
case("systemctl disable fails", fail=lambda a: a[:2] == ["systemctl", "disable"])
case("disable returns 0 but is-enabled still says enabled", state_after_disable="enabled")
case("is-enabled says enabled-runtime", isenabled="enabled-runtime")
case("is-enabled gives nothing (state unknown)", isenabled="")
print("== interruption")
def intr(*a, **k): raise KeyboardInterrupt()
case("Ctrl-C during the doctor", deploy_kw={"run_doctor": True, "doctor_fn": intr})
