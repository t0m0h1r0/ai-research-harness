# team.py が作る場所の設定に許可の字が在るか、門が行の命令に何と答えるか。$1＝対象の木
set -u; N=$1; cd /tmp; echo host > host.md; P=/tmp/x/team; mkdir -p x; python3 -I $N/tools/ops/team.py build $P --host-file host.md | tail -1
python3 -I - $P $N <<'PY'
import json, sys, subprocess, tomllib
P, N = sys.argv[1:]; d = json.load(open(P + "/.claude/settings.json")); print("設定の欄", sorted(d), "・許可の字が在る", any(w in json.dumps(d) for w in ("permission", "allow", "defaultMode")))
print("Stop", d["hooks"]["Stop"][0]["hooks"][0]["command"].replace(N, "<道具>")); gate = d["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
rows = tomllib.load(open(N + "/profiles/basilisk-cupy/project.toml", "rb"))["roles"]
for r in "pktnv":
    i = {"cwd": f"{P}/session-{r}", "tool_name": "Bash", "tool_input": {"command": f"python3 -I {N}/tools/ops/plan.py --brief --role {r}"}, "model": rows[r]["model"], "effort": {"level": rows[r]["effort"]}}
    a = subprocess.run(gate, shell=True, input=json.dumps(i), capture_output=True, text=True); b = subprocess.run(gate, shell=True, input=json.dumps({**i, "model": "claude-opus-9-9"}), capture_output=True, text=True)
    print(r, "門の答え", repr(a.stdout), a.returncode, "・対照（違う版）", "deny" in b.stdout)
PY
