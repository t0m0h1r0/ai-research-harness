. /mnt/lib.sh
iso >/tmp/iso.txt || { cat /tmp/iso.txt; exit 3; }; echo "== 隔離：$(grep -c ' ok ' /tmp/iso.txt) 項目とも通った"
cd /tmp; echo 'while :; do sleep 60; done' > rc; (exec -a claude bash rc) & cd /; sleep 0.3
g(){ for m in claude-sonnet-5-6 claude-opus-5-5; do echo "  $1 / $m：$(echo '{"cwd":"@H@/team/session-k","tool_name":"Bash","tool_input":{"command":"ls"},"model":"'$m'"}' | python3 -I $A/tools/ops/hooks/team_gate.py @H@/team | grep -o 'deny' || echo 許す)"; done; }
T "18 混ざった間の門：固定のモデル（許す）と違うモデル（拒む）"
g "道具も設定も v0.8.0"
cp $HK.before-team $HK.before-team.v063; bash /mnt/p1.sh >/dev/null 2>&1; show; g "道具 v0.8.2・hook と設定 v0.8.0（3 の段で止まった形）"
rm $HK.before-team.v063; bash /mnt/p1.sh >/dev/null 2>&1; show; g "全部 v0.8.2"
