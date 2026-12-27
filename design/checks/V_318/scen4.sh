. /mnt/lib.sh
iso >/tmp/iso.txt || { cat /tmp/iso.txt; exit 3; }; echo "== 隔離：$(grep -c ' ok ' /tmp/iso.txt) 項目とも通った"
cd /tmp; echo 'while :; do sleep 60; done' > rc; (exec -a claude bash rc) & cd /; sleep 0.3
P="opt/arh-tool opt/arh-hooks opt/arh-tool-local root/work root/team"
r(){ bash /mnt/$1.sh > /tmp/o.$1 2>&1; case "$(tail -1 /tmp/o.$1)" in "== "*) printf 通る;; *) printf '止まる［%s］' "$(grep -E '^(===|fatal|error)' /tmp/o.$1 | head -1 | cut -c1-90)";; esac; }
sig(){ printf '道具 %s pin %s 変更 %s hook %s 控え %s v063 %s 設定 %s' "$(git -C $A rev-parse --short=4 HEAD)" "$(cut -c1-4 $L/pin)" "$(git -C $A status --porcelain | wc -l)" "$(sh1 $HK | cut -c1-4)" "$(sh1 $HK.before-team | cut -c1-4)" "$(sh1 $HK.before-team.v063 | cut -c1-4)" "$(sh1 $ST | cut -c1-4)"; }
mid(){ rm -rf /opt/arh-tool /opt/arh-hooks /opt/arh-tool-local @H@/work @H@/team; tar -C / -xf /tmp/mid.tar; }
sweep(){ # 名、始め、終わり（通しの時間に対する %）、本数、合図
  echo; echo "### 25 $1（$2〜$3 %、$4 本、$5）"
  local i t g l
  for i in $(seq 1 $4); do
    reset; t=$(( E*($2*$4+($3-$2)*i)/$4/100 ))
    setsid bash /mnt/p1.sh >/tmp/o 2>&1 & g=$!; sleep "$(printf '%d.%03d' $((t/1000)) $((t%1000)))"; kill -$5 -- -$g 2>/dev/null; wait $g 2>/dev/null; sleep 0.05
    l=$(cd $A/.git; find . -name '*.lock' -o -name '*.temp' -o -name 'tmp_*' | head -3 | tr '\n' ' '; ls /opt/arh-hooks/*.arh-new $L/pin.new-* @H@/team/.claude/*.arh-new 2>/dev/null | xargs -rn1 basename)
    tar -C / -cf /tmp/mid.tar $P; printf '%s' "  ${t}ms $(sig)${l:+ 残り:$l}"
    printf ' → 貼り直す %s' "$(r p1)"; mid; printf '／戻す %s' "$(r p2)"; printf '（%s）' "$(sig)"; echo " → 貼り直す $(r p1)"
  done; }
for d in dumb smart; do
  rm -f /tmp/dumb; [ $d = smart ] || touch /tmp/dumb
  reset; s=$(date +%s%N); bash /mnt/p1.sh >/dev/null 2>&1; E=$(( ($(date +%s%N)-s)/1000000 )); echo; echo "== 送り先の形 $d、通しの時間 約 $E ms"
  sweep "$d" 30 80 14 KILL
done
sweep "細かく：版の替えから設定まで" 55 100 40 KILL
sweep "端末が切れた形" 30 100 12 HUP
echo; echo "== 道具の取得の問い合わせ"; grep -oE 'info/refs\S*|git-upload-pack$' /tmp/srv.log | sort | uniq -c
