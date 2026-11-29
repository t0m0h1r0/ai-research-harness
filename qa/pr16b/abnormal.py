"""E (QA) of PR #16 (ba32ad7): abnormal configuration / registry / races. Synthetic values only; temp dirs only.
cwd = the PR's tree."""
import contextlib, io, json, os, sys, tempfile
sys.path.insert(0, ".")
from arh import deploy as dp
from arh.__main__ import main
PROFILE = "profiles/basilisk-cupy/project.toml"

def env():
    t = tempfile.mkdtemp(); os.makedirs(os.path.join(t, "claude-home", "sessions")); return t
def run(t, local=None, prefix=None, **kw):
    kw.setdefault("run_doctor", False)
    lp = None
    if local is not None:
        lp = os.path.join(t, "local.toml"); open(lp, "w").write(local)
    prefix = prefix or os.path.join(t, "sandbox", "p")
    try:
        rep = dp.deploy(PROFILE, lp, prefix, claude_home=os.path.join(t, "claude-home"), home=os.path.join(t, "h"), **kw)
        return "completed", rep, prefix
    except dp.DeployError as e:
        return "stopped at " + e.step, e, prefix
    except BaseException as e:
        return "uncaught " + type(e).__name__, e, prefix
def outside(t):
    """entries created outside the prefix."""
    out = []
    for d, dirs, files in os.walk(t):
        for n in dirs + files:
            p = os.path.relpath(os.path.join(d, n), t)
            if not (p == "local.toml" or p.startswith("claude-home") or p == "sandbox" or p == "sandbox/p" or p.startswith("sandbox/p/")): out.append(p)
    return out

print("== two roles with the same work directory / a work directory that is not a plain name")
for label, local in (("roles a and c share workdir", '[roles.c]\nworkdir = "a"\n'),
                     ("workdir = '.' (the root itself)", '[roles.a]\nworkdir = "."\n'),
                     ("workdir = ''", '[roles.a]\nworkdir = ""\n'),
                     ("workdir = 'a/../b' (another role's)", '[roles.a]\nworkdir = "x/../b"\n'),
                     ("deploy.state = deploy.root", '[deploy]\nstate = "/srv/arh/basilisk-cupy"\n'),
                     ("deploy.root climbs out with ..", '[deploy]\nroot = "/../../escape"\n')):
    t = env(); st, r, p = run(t, local)
    st2 = run(t, local)[0] if st != "completed" else "-"
    print("%-44s first: %-22s second: %-12s | created outside the prefix: %s" % (label, st, st2, outside(t)[:3] or "-"))

print("== registry")
for label, reg in (("live session without cwd", {"pid": os.getpid()}), ("pid = 10**30", {"pid": 10**30})):
    t = env(); json.dump(reg, open(os.path.join(t, "claude-home", "sessions", "1.json"), "w"))
    print("%-44s %s" % (label, run(t)[0]))

print("== absolute paths in the report (the doc says the report has none)")
def late_file(it):
    if it.kind == "file" and it.path.endswith("project.json"): open(it.path, "w").write("x")
    dp._create(it)
t = env(); st, e, p = run(t, create_fn=late_file)
print("%-44s %s | problems contain the absolute prefix: %s" % ("a file appears after inspect", st, any(p in x for x in getattr(e, "problems", []))))
t = env(); blocker = os.path.join(t, "sandbox", "p"); os.makedirs(blocker)
def no_space(it): raise OSError(28, "No space left on device", it.path)
out, err = io.StringIO(), io.StringIO()
real = dp.deploy
dp.deploy = lambda *a, **k: real(*a, create_fn=no_space, **k)
with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
    rc = main(["deploy", "--profile", PROFILE, "--prefix", blocker, "--skip-doctor", "--claude-home", os.path.join(t, "claude-home")])
dp.deploy = real
print("%-44s exit %d | JSON report printed: %s | absolute prefix in output: %s" % ("disk full during apply", rc, out.getvalue().startswith("{"), blocker in out.getvalue() + err.getvalue()))
print("== more overlaps")
for label, local in (("deploy.root = '//srv/arh/x', state inside it", '[deploy]\nroot = "//srv/s"\nstate = "/srv/s/st"\n'),
                     ("deploy.root inside role a's home", '[deploy]\nroot = "/home" + ""\n'.replace('"/home" + ""', '"/ho' + 'me/arh-a"')),
                     ("deploy.root = '/' ", '[deploy]\nroot = "/"\n')):
    t = env(); st, r, p = run(t, local)
    print("%-44s first: %-22s | something written: %s" % (label, st, os.path.exists(p) and bool(os.listdir(p))))
