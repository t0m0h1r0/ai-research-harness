"""E: PR 75 — (1) what counts toward ready_to_start when a runtime was not installed; (2) what 'same' means for an
existing clone and for a broken environment. Fakes only (sandbox2.sh)."""
import os, sys, tempfile
sys.path.insert(0, ".")
from arh import deploy as dp, repos as rp, config
import tests.test_repos as TR
vf_net = None
print("== 1. the repositories / dependencies stages as the deploy report reads them, runtime without a lock list")
report = {"stages": [{"stage": k, "title": t, "status": dp.NOT_IMPL, "detail": ""} for k, t in dp.STAGES]}
def stage(key, status, detail):
    next(x for x in report["stages"] if x["stage"] == key).update(status=status, detail=detail)
dp._repos_stage(report, stage, [{"stage": "repositories", "status": "done", "actions": [], "same": 0, "problems": []},
                                {"stage": "dependencies", "status": "partial", "actions": [], "same": 0, "problems": [],
                                 "not_installed": ["b：requirements missing", "c：requirements missing"]}])
for k, _ in dp.STAGES:
    if k not in ("dependencies",): stage(k, dp.DONE, "")
for x in report["stages"]:
    if x["stage"] == "dependencies": print("  dependencies stage:", x["status"], x["detail"])
cfg = config.load(TR.PROFILE)
dp.verify_items_orig = dp.verify_items
dp.verify_items = lambda *a, **k: [{"item": i, "title": t, "result": dp.PASS_V, "detail": ""} for i, t in dp.VERIFY_ITEMS]
out = dp._finish(report, cfg, [], live={}, live_why="")
dp.verify_items = dp.verify_items_orig
print("  all verification items PASS and the 'start' stage implemented -> not_implemented %s, ready_to_start %s" % (out["not_implemented"], out["ready_to_start"]))
