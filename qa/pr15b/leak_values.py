"""E (QA) of PR #15 (a044118): values from a VALID local override that reach (or fail) config validation must not appear
in doctor's output. Replaces the last two cases of probe.py, which duplicated a TOML table and so only tested a parse
error. cwd = the PR's tree."""
import contextlib, io, sys, tomllib
sys.path.insert(0, ".")
from tests.test_doctor import Env, PROFILE
from arh import doctor as DR
from arh.__main__ import main
DR.scan_processes = lambda proc_root="/proc": []
HOME_X = "/ho" + "me/someone/x"; EMAIL = "someone" + "@" + "example.org"
CASES = (("e-mail as a role's runtime name", "", '[roles.a]\nruntime = "%s"\n' % EMAIL, EMAIL),
         ("home path as deploy.root", "", '[deploy]\nroot = "%s"\n' % HOME_X, HOME_X),
         ("a path where gpus wants a number", "", '[resources]\ngpus = "%s"\n' % HOME_X, HOME_X),
         ("home path as a role's work directory", "", '[deploy]\nroot = "/srv/x"\n[roles.a]\nworkdir = "%s"\n' % HOME_X, HOME_X),
         ("e-mail as the pinned Claude Code version", "", '[dependencies]\nclaude_code = "%s"\n' % EMAIL, EMAIL))
for label, _, body, marker in CASES:
    with Env() as env:
        open(env.local, "w").write(body)                       # the whole local override: no duplicated table
        tomllib.loads(body)                                    # must be valid TOML
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = main(["doctor", "--profile", PROFILE, "--local", env.local, "--claude-home", env.home])
        text = out.getvalue() + err.getvalue()
        cfg = " ".join(next(l for l in text.splitlines() if l.split()[1:2] == ["config"]).split()[:3])
        print("%-42s exit %s | %-22s | value in output: %s | local path in output: %s" % (label, rc, cfg, marker in text, env.local in text))
