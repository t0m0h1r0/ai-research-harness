"""E (QA) probes of PR #8 (c86c1b3): synthetic claude homes only. cwd = the PR's tree, PYTHONPATH=."""
import contextlib, io, json, os, stat, sys, tempfile
sys.path.insert(0, os.getcwd())
from arh import sessionstate as ss
from arh.__main__ import main
import importlib
T = importlib.import_module("tests.test_sessionstate")

def run(home, *extra):
    o, e = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
        rc = main(["sessions", "--claude-home", home, "--now", "2026-01-10T12:00:00Z", *extra])
    try:
        doc = json.loads(o.getvalue())
    except ValueError:
        doc = None
    return rc, doc, o.getvalue(), e.getvalue()

def brief(doc):
    return [(r["role"], r["state"], r["needs_attention"]) for r in doc["roles"]] if doc else None

print("--- misses: exit status 0 although nothing could be checked")
with tempfile.TemporaryDirectory() as d:
    rc, doc, *_ = run(d); print("1. empty / wrong --claude-home      -> exit", rc, brief(doc))
    rc, doc, *_ = run(os.path.join(d, "nonexistent")); print("2. nonexistent --claude-home        -> exit", rc, brief(doc))
h = T.Home(); h.add("[A x", [T.ok("2026-01-10T11:00:00Z")])
open(os.path.join(h.root, "sessions", "bad.json"), "w").write("{not json")
rc, doc, *_ = run(h.root); print("3. one registry unreadable           -> exit", rc, brief(doc), "errors:", len(doc["registry_errors"]))
h = T.Home(); h.add("[A x", [T.ok("2026-01-10T11:00:00Z")])
p = os.path.join(h.root, "sessions", "1.json"); r = json.load(open(p)); del r["pid"]; json.dump(r, open(p, "w"))
rc, doc, *_ = run(h.root); print("4. registry without pid (format)     -> exit", rc, brief(doc))
h = T.Home(); rec = {"type": "user", "message": {"role": "user", "content": "x"}}
h.add("[A x", [rec], status="busy", status_ts="2026-01-01T00:00:00Z")
rc, doc, *_ = run(h.root); print("5. busy 9 days, records without time -> exit", rc, brief(doc))
h = T.Home(); h.add("renamed session", [T.rate_limit("2026-01-10T07:00:00Z", ss.parse_ts("2026-01-10T08:00:00Z"))])
rc, doc, *_ = run(h.root); print("6. stopped role whose name lacks [X  -> exit", rc, brief(doc))

print("--- identifiers in the DEFAULT output")
h = T.Home(); h.add("[A x", [T.ok("2026-01-10T11:00:00Z")])
os.rename(os.path.join(h.root, "sessions", "1.json"), os.path.join(h.root, "sessions", "%d.json" % os.getpid()))
rc, doc, out, _ = run(h.root); print("7. PID in default output (registry file name <pid>.json):", str(os.getpid()) in out, "|", doc["roles"][0]["evidence"][:1])
h = T.Home(); bad = T.api_error("2026-01-10T11:00:00Z"); bad["error"] = "failed for someone@example.com in /home/alice/project"
h.add("[A x", [bad])
rc, doc, out, _ = run(h.root); print("8. free text of a record's error field copied to output:", "someone@example.com" in out)

print("--- --output")
h = T.Home(); h.add("[A x", [T.ok("2026-01-10T11:00:00Z")])
with tempfile.TemporaryDirectory() as d:
    f = os.path.join(d, "o.json"); open(f, "w").close(); os.chmod(f, 0o644)
    run(h.root, "--output", f, "--include-ids"); print("9. existing 0644 output file stays:", oct(stat.S_IMODE(os.stat(f).st_mode)))
