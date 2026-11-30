"""E: M5 draft 0.9 — what item (a) and the claude:version check give with the draft's override (cwd = harness at aeee3ec).
The version command is replaced by a recorder; nothing of the real claude is run."""
import os, sys, types, shutil
sys.path.insert(0, os.getcwd())
from arh import config, doctor, deploy
cfg = config.load("profiles/basilisk-cupy/project.toml", sys.argv[1])
dep = cfg["dependencies"]
print("claude_code pin:", dep["claude_code"], "| exceptions:", sorted(dep.get("pin_exceptions", {})), "| unpinned:", config.unpinned(cfg))
shutil.which = lambda name, *a, **k: "/usr/bin/claude" if name == "claude" else None
run = lambda *a, **k: types.SimpleNamespace(returncode=0, stdout="2.1.0 (Claude Code)\n", stderr="")
c = doctor.check_claude_version(run, dep["claude_code"])
print("doctor claude:version ->", c.result, "|", c.detail)
a = deploy.verify_items(cfg, [c])[0]
print("item", a["item"], "->", a["result"], "|", a["detail"])
