"""E: stage 15d's judge on constructed observations."""
import json, subprocess, sys
good = {"15-1.run_exit": "0", "15-1.state": "ended completed 0 False", "15-1.out": "v1", "15-2.state": "ended killed -9 False",
        "15-3.sleeps_before": "2", "15-3.stop_exit": "0", "15-3.sleeps_after": "0", "15-3.state": "ended stopped -15 False",
        "15-4.gpua_started": "1", "15-4.gpub": "ended gpu-busy None False", "15-4.gpua": "ended completed 0 False",
        "15-5.state": "ended completed 0 False", "15-5.same_python": "yes", "15-5.threads": "1", "15-6.rerun_exit": "3", "end.sleeps_left": "0"}
def judge(o):
    open("obs", "w").write("".join("%s\t%s\n" % kv for kv in o.items()))
    return json.loads(subprocess.run([sys.executable, "-I", "judge.py", "obs", "sha"], capture_output=True, text=True).stdout)
print("all expected", judge(good)["all_match"], "| empty", judge({})["all_match"])
print("keys whose corruption keeps all_match:", [k for k in good if judge(dict(good, **{k: "x"}))["all_match"]])
for v in ("ended killed -9 False", "running interrupted None False", "ended interrupted None False", "ended failed 127 False", "ended failed -9 False", "ended killed -15 False", "ended completed 0 False", "TIMEOUT running None None True"):
    print("15-2 %-34s %s" % (v, judge(dict(good, **{"15-2.state": v}))["results"]["15-2"]))
