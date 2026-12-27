. /mnt/lib.sh
iso >/tmp/iso.txt || { cat /tmp/iso.txt; exit 3; }; echo "== 隔離：$(grep -c ' ok ' /tmp/iso.txt) 項目とも通った"
cd /tmp; echo 'while :; do sleep 60; done' > rc; (exec -a claude bash rc) & cd /; sleep 0.3
N=@H@/team; D=/mnt/doc.md
export PATH=/mnt/bin:$PATH
[ "$(command -v gh)" = /mnt/bin/gh ] && [ "$(command -v claude)" = /mnt/bin/claude ] && echo "  ok  gh と claude は偽物" || { echo "NG 偽物でない"; exit 3; }
q(){ bash /mnt/$1.sh 2>&1 | grep '^==' | tail -1 | sed "s/^/     $1：/"; }
issues(){ python3 -I -c '
import json,sys
b="**依存**：無し\n**重さ**：軽\n**モデルと理由**：Sonnet\n**終わりの条件**：紙が在る\n**上限**：1 時間"
print(json.dumps([{"number":i+1,"title":"偽の票","body":b,"labels":[{"name":"owner:"+r}],"author_association":"OWNER"} for i,r in enumerate(sys.argv[1])]))' "$1" > /tmp/issues.json; }
stop(){ # 場所の設定に登録された Stop の命令を、字のまま、役の場所から流す
  python3 -I -c 'import json;d=json.load(open("'$ST'"));print("\n".join(h["command"] for g in d["hooks"].get("Stop",[]) for h in g["hooks"]))' > /tmp/stop.cmd
  [ -s /tmp/stop.cmd ] || { echo "     Stop の登録は無い"; return; }
  mkdir -p "$N/session-$1"; o=$(printf '{"cwd":"%s","hook_event_name":"Stop"%s}' "$N${2-/session-$1}" "${3-}" | sh /tmp/stop.cmd 2>&1); echo "     役 $1（${2:-/session-$1}${3:+、同じ回の 2 度目}）：終了 $?、出力：${o:-無し}"; }
files(){ echo "     場所のファイル：$(ls -A $N | grep -iE 'nudge' | tr '\n' ' ')／記録 $(cat $N/nudge-record.jsonl 2>/dev/null | wc -l) 行 $(grep -o '"role": "."[^}]*' $N/nudge-record.jsonl 2>/dev/null | tr '\n' ' ')"; }
calls(){ echo "     偽の gh $(grep -c '^gh' /tmp/fake-calls.log 2>/dev/null) 回・偽の claude $(grep -c '^claude' /tmp/fake-calls.log 2>/dev/null) 回"; : > /tmp/fake-calls.log; }
# 印の節の命令を、文から字のまま取り出す（役の字だけを入れる）
grep -oE '`printf [^`]*nudge"`' $D | tr -d '`' > /tmp/mark.txt; grep -oE '`rm [^`]*nudge"`' $D | tr -d '`' > /tmp/rm.txt
grep -oE '`python3 -I /opt/arh-tool/tools/ops/plan.py --brief --role <役の小文字>`' $D | head -1 | tr -d '`' > /tmp/plan.txt
echo "  取り出した命令："; sed 's/^/     /' /tmp/mark.txt /tmp/rm.txt /tmp/plan.txt
REC=$(sed -n 1p /tmp/mark.txt); SEND=$(sed -n 2p /tmp/mark.txt); RM=$(cat /tmp/rm.txt)

T "20 印なし：入れた後、Stop の登録を流す"; issues kv; q p1; ls -A $N > /tmp/b; stop k; ls -A $N | diff /tmp/b - && echo "     場所のファイルは替わらない"; calls
T "21 印の節を、文の順に字のまま：record → 役の命令 → send → rm"; issues kpt; q p1
echo "  -- $REC"; bash -c "$REC"; stop k; stop p; stop v; stop k /; files; calls
echo "  -- 役の命令（各役の場所から）"; for r in p k t n v; do mkdir -p $N/session-$r; echo "     $r：$(cd $N/session-$r && bash -c "$(sed "s/<役の小文字>/$r/" /tmp/plan.txt)" 2>&1 | tr '\n' '|')（終了 $?）"; done; ls -A $N | grep -i nudge | tr '\n' ' '; echo; calls
echo "  -- $SEND"; bash -c "$SEND"; stop k; stop k "/session-k" ',"stop_hook_active":true'; stop p; stop v; stop k /; files; cat $N/nudge-usage.json; echo; calls
echo "  -- 場所の照らし（印と記録が在る時）"; python3 -I $A/tools/ops/team.py check $N | tail -1
echo "  -- $RM"; bash -c "$RM"; stop t; files; calls
echo "  -- 印を消した後に、もう 1 度貼る"; q p1
T "22 戻した後に印が残る形：send のまま戻す → 貼り直す"; issues kpt; q p1; bash -c "$SEND"; stop k; q p2; files; stop k; echo "  -- 貼り直す"; q p1; stop p; calls
T "23 貼る前から印 send が在る"; issues kpt; bash -c "$SEND"; q p1; stop k; calls
T "24 登録が残った会話の形：戻した後に、前の Stop の命令を流す"; issues k; q p1; stop k; cp /tmp/stop.cmd /tmp/old.cmd; q p2; o=$(echo '{"cwd":"'$N'/session-k"}' | sh /tmp/old.cmd 2>&1); echo "     終了 $?：$o"; calls

echo; echo "### 26 checkout の途中で切れた形（道具の写しの鍵 index.lock が残る）"; reset; touch $A/.git/index.lock; q p1; q p2; rm $A/.git/index.lock; q p1
echo; echo "### 27 戻す途中で切れた形（hook と設定を戻し、道具はまだ）→ もう 1 度戻す"; reset; q p1; mv $HK.before-team $HK; cp -p $ST.before-1 $ST; show; q p2; show
echo; echo "### 28 写しが v0.8.1 に在る形"; reset; git -C $A fetch -q origin c3299e931daabc0347a2d791b17e7c1fcd8de998; git -C $A checkout -q c3299e931daabc0347a2d791b17e7c1fcd8de998; git -C $A rev-parse HEAD > $L/pin; q p1; show; q p2; show
