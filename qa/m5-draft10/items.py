"""E: M5 draft 0.10 — the T-12 items with the draft's override (checks synthetic: offline, claude installed and logged in;
live = the harness's own check functions where nothing is configured for (d); (e)(f) were run for real for 0.9)."""
import os, sys, types, shutil
sys.path.insert(0, os.getcwd())
from arh import config, doctor, deploy, verify
cfg = config.load("profiles/basilisk-cupy/project.toml", sys.argv[1])
shutil.which = lambda n, *a, **k: "/usr/bin/claude" if n == "claude" else None
run = lambda *a, **k: types.SimpleNamespace(returncode=0, stdout="2.1.0 (Claude Code)\n", stderr="")
checks = [doctor.check_claude_version(run, cfg["dependencies"]["claude_code"]), doctor.Check("claude:auth", doctor.PASS, "ok")]
live = {"d-models": verify.check_models(cfg, "/nonexistent", None, None)}
for v in deploy.verify_items(cfg, checks, live):
    print(v["item"], "=", v["result"], "|", v["detail"][:70])
