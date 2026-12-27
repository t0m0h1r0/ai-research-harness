# team.py が作る場所と、門の照らし。/mnt/base＝main 272ee10、$1＝対象の木
set -u; N=$1; cd /tmp; echo host > host.md; P=/tmp/x/team; mkdir -p x
t(){ python3 -I $1/tools/ops/team.py "${@:2}"; echo "  終了 $?"; }
echo "### 1 前の版で作る"; t /mnt/base build $P --host-file host.md | tail -2
gate(){ for m in "" '"model":"claude-opus-5-6",' '"model":"claude-opus-9-9",'; do printf '{"cwd":"%s/session-k",%s"tool_name":"Read"}' $P "$m" | python3 -I $1/tools/ops/hooks/team_gate.py $P | cut -c1-150; echo "  -- $m"; done; }
gate /mnt/base > g0
echo "### 2 道具だけ新しい：照らしと門"; t $N check $P | grep -v 同じ; gate $N > g1; cmp <(sed 's#/mnt/[a-z0-9]*/##g' g0) <(sed 's#/mnt/[a-z0-9]*/##g' g1) && echo "門の答えは前と同じ"; cat g1
echo "### 3 切り替えと記録が在る場所で fix（写しの中身を見る）"; echo send > $P/.arh-nudge; touch $P/nudge-record.jsonl $P/nudge-usage.json $P/nudge-usage.lock $P/nudge-record.lock; t $N fix $P | grep -v 同じ; t $N check $P | tail -2
python3 -I -c 'import json,sys;d=json.load(open(sys.argv[1]));print({k:[(h["command"],h["timeout"],h.get("onFailure")) for e in v for h in e["hooks"]] for k,v in d["hooks"].items()})' $P/.claude/settings.json
ls -A $P; ls -A $P/.claude; gate $N | cmp - g1 && echo "fix の後も門は同じ"
echo "### 4 前の版に戻す（道具が先）"; t /mnt/base check $P | grep -v 同じ; t /mnt/base fix $P | grep -v 同じ; grep -c nudge $P/.claude/settings.json; t $N fix $P >/dev/null
echo "### 5 取り除きと作り直し"; t $N off $P | tail -3; ls -A $P.off-1 | tr '\n' ' '; echo; t $N build $P --host-file host.md | tail -2; ls -A $P | tr '\n' ' '; echo; t $N check $P | tail -2
echo "### 6 登録の命令をそのまま流す（切り替えなし）"; C=$(python3 -I -c 'import json,sys;print(json.load(open(sys.argv[1]))["hooks"]["Stop"][0]["hooks"][0]["command"])' $P/.claude/settings.json); printf '{"cwd":"%s/session-k"}' $P | sh -c "$C"; echo "  終了 $? 出力なし"; ls -A $P | grep nudge
