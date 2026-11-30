"""E: harness #23 stage 15c — local, no root and nothing real: (1) what `arh job status` says for a job whose wrapper
was killed (record 'running', process gone), using the pinned job.py; (2) the script's own wait_end and judge on it;
(3) judge cases. argv: dir holding job.py, funcs.sh, judge.py."""
import json, os, subprocess, sys, tempfile
d = sys.argv[1]; sys.path.insert(0, d)
import job
t = tempfile.mkdtemp(); st = job.State(t, "a"); os.makedirs(st.jobs)
jid = "arh-job-kill-0123456789ab"
job.write_json(st.rec(jid), {"id": jid, "status": "running", "pid": 999999999, "proc_start": "1"})
open(st.stop_mark(jid), "w").close()
row = job.status(st)[0]
line = "%s %s %s %s" % (row["status"], row["end_reason"], row["exit_code"], row["alive"])
print("1. stop whose wrapper was SIGKILLed, status line:", line)
sh = 'set -euo pipefail; source "%s/funcs.sh"; jst() { printf "%%s" "%s"; }; sleep() { :; }; rc=0; r=$(wait_end x 30) || rc=$?; echo "$rc|$r"' % (d, line)
print("2. wait_end (bound 30):", subprocess.run(["bash", "-c", sh], capture_output=True, text=True).stdout.strip())
def judge(obs):
    p = os.path.join(t, "obs"); open(p, "w").write("".join("%s\t%s\n" % kv for kv in obs.items()))
    return json.loads(subprocess.run([sys.executable, "-I", d + "/judge.py", p, "sha"], capture_output=True, text=True).stdout)
good = {"15-1.run_exit": "0", "15-1.state": "ended completed 0 False", "15-1.out": "v1", "15-2.state": "ended killed None False",
        "15-3.sleeps_before": "2", "15-3.stop_exit": "0", "15-3.sleeps_after": "0", "15-3.state": "ended stopped -15 False",
        "15-4.gpua_started": "1", "15-4.gpub": "ended gpu-busy None False", "15-4.gpua": "ended completed 0 False",
        "15-5.state": "ended completed 0 False", "15-5.same_python": "yes", "15-5.threads": "1", "15-6.rerun_exit": "3", "end.sleeps_left": "0"}
print("3. judge: all expected ->", judge(good)["all_match"], "| nothing observed ->", judge({})["all_match"])
print("   15-3 with the status of (1) after TIMEOUT ->", judge(dict(good, **{"15-3.state": "TIMEOUT " + line}))["results"]["15-3"])
print("   15-2 'ended failed 127' (the command could not run) ->", judge(dict(good, **{"15-2.state": "ended failed 127 False"}))["results"]["15-2"])
one_bad = [k for k in good if judge(dict(good, **{k: "x"}))["all_match"]]
print("   keys whose corruption leaves all_match true:", one_bad)
