"""E: PR 62 — what the role processes receive, and what (d) passes. A recording Runner (no claude is run); the env
question is answered with the real runuser and a harmless command. Run ONLY through sandbox2.sh."""
import json, os, subprocess, sys, tempfile
sys.path.insert(0, ".")
from arh import verify as V, dispatch as dp
import tests.test_admin as T
assert os.statvfs("/").f_flag & os.ST_RDONLY
cfg = dict(T.cfg()); role = sorted(cfg["roles"])[0]; model = cfg["roles"][role]["model"]
cfg["verification"] = {"models": {"prompt": "x", "timeout": "1min", "roles": [role]}}
t = tempfile.mkdtemp(); os.makedirs(t + "/h/.claude"); open(t + "/h/.claude/.credentials.json", "w").close()
paths = V.Paths(home=lambda r: t + "/h")
print("== 1. the environment of the command the Runner starts (the real runuser, user nobody, a harmless command)")
real = subprocess.run
def run(argv, **k):
    i = argv.index("--")
    return real(["runuser", "-u", "nobody", "--", "sh", "-c", 'echo "HOME=$HOME CLAUDE_CODE_OAUTH_TOKEN=$CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY=$ANTHROPIC_API_KEY GH_TOKEN=$GH_TOKEN cwd=$(pwd)"'],
                capture_output=True, text=True, cwd=k.get("cwd"))
os.environ.update(CLAUDE_CODE_OAUTH_TOKEN="fake-root-token", ANTHROPIC_API_KEY="fake-root-key", GH_TOKEN="fake-gh")
p = V.Runner(run=run).as_role(role, ["claude"], None, 30)
print("  ", p.stdout.strip().replace(t, "<T>"))
print("  env passed to subprocess by Runner:", "env" in V.Runner.as_role.__code__.co_names or "not set")
print("== 2. (d) results for outputs of one short run")
def lines(*objs, junk=None):
    out = [json.dumps(o) for o in objs]
    return out + ([junk] if junk else [])
init = {"type": "system", "subtype": "init", "model": model, "tools": [], "mcp_servers": []}
asst = {"type": "assistant", "message": {"model": model}}
ok = {"type": "result", "subtype": "success", "is_error": False, "modelUsage": {model: {}}}
bad = {"type": "result", "subtype": "error_during_execution", "is_error": True, "modelUsage": {model: {}}}
for name, out, rc in (("normal", lines(init, asst, ok), 0), ("the run failed (is_error, exit 1)", lines(init, asst, bad), 1),
                      ("exit 1, result success", lines(init, asst, ok), 1), ("an unreadable line in the output", lines(init, asst, ok, junk='{"type": "assistant", "message": {"model": "some-other'), 0),
                      ("only unreadable after init+result", lines(init, ok, junk="not json at all"), 0),
                      ("another model in modelUsage", lines(init, asst, {**ok, "modelUsage": {model: {}, "other": {}}}), 0),
                      ("a forbidden tool in init", lines({**init, "tools": ["CronCreate"]}, asst, ok), 0)):
    r = V.check_models(cfg, "/c", V.Runner(run=lambda argv, _o=out, _rc=rc, **k: subprocess.CompletedProcess(argv, _rc, "\n".join(_o), "")), paths)
    print("   %-40s -> %s" % (name, r[0]))
