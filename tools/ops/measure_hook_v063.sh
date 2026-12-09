set -u
# v0.6.3 の時間切れの止まり方の測り（#1 F の v0.6.3 の条件。v0.6.2 の測り〔measure_hook_v062.sh〕の時間の値だけを替えた）。G が試験用の
# ホストへ ssh_guarded.sh で流す（人の操作 0 回）。研究のホストでは最初の確かめで止まる。偽の作業の場所の待ちの記録だけを使い、
# GitHub には書かない。**試験用のホストには GitHub の認証が無い**ので、gh の読みは直ぐに失敗し、表は「分からない」になる：
# 回数は数えられるが、時間は本物より短い（本物の時間は研究のホストの G の測り：#1 7533325555）。
#   m1 待ち 0・1・3 個の時の、hook の時間・gh の呼びの回数・足した文の文字数（3 回ずつ）
#   m2 時間切れ：waits.py を眠る偽にして、hook が 7 秒前後で打ち切り「確かめられなかった」を出す事と、その時間
#   m3 7 役割の同時：7 つの偽の作業の場所（待ち 1 つずつ）で hook を同時に流し、全体の時間と gh の呼びの合計
# 出力の最後の行は `=== MEASURE END ===`。止まった時は `=== MEASURE ABORT step=<段> ===`。
REV=84ea717c5e3b27501c95cfdd4b7447c7d90af239
RUN=r2
SRC=/var/tmp/arh-meas-src-$RUN
stop() { echo "=== MEASURE ABORT step=$1 ==="; exit 1; }
# s0：試験用のホストか（v0.5.0・v0.6.1 の稽古と同じ 4 つの条件）。場所の残りが無いか
[ -e /etc/arh-test-host ] && [ ! -e /opt/arh-tool-local ] && [ ! -e /etc/pve ] && [ -d /var/lib/arh/resume-test ] \
  || stop "s0-host（試験用のホストでない。何も変えていない）"
[ ! -e "$SRC" ] || stop "s0-leftover（測りの場所が既に在る。何も変えていない）"
echo "== s0 ホスト：試験用のホスト。測りの場所：空"
# s1：基盤の道具を REV で（公開のリポジトリ。認証は使わない）
mkdir -p "$SRC" && env -u GH_TOKEN git clone -q https://github.com/t0m0h1r0/ai-research-harness.git "$SRC/h" \
  && git -C "$SRC/h" checkout -q "$REV" && [ "$(git -C "$SRC/h" rev-parse HEAD)" = "$REV" ] || stop "s1-harness"
REALGH=$(command -v gh) || stop "s1-gh（gh が無い）"
mkdir -p "$SRC/bin" && printf '#!/bin/sh\necho x >> "$GH_COUNT"\nexec %s "$@"\n' "$REALGH" > "$SRC/bin/gh" && chmod 755 "$SRC/bin/gh" \
  || stop "s1-count"
echo "== s1 道具：$(git -C "$SRC/h" rev-parse --short HEAD)。gh は数えるだけの包みを通す（本物の gh に渡す。認証は無い）"
W=$SRC/work; HOOK=$SRC/h/tools/ops/hooks/session_start.py; WT=$SRC/h/tools/ops/waits.py
for r in a b c d e f g; do mkdir -p "$W/session-$r" || stop "s1-work"; done
run_hook() {  # $1 役割 $2 数の置き場 $3 出力の置き場 $4 道具の場所
  echo "{\"cwd\":\"$W/session-$1\",\"source\":\"startup\"}" | env -u GH_TOKEN PATH="$SRC/bin:$PATH" GH_COUNT="$2" ARH_TOOL="$4" \
    python3 -I "$HOOK" > "$3" 2>/dev/null
}
chars() { python3 -c "import json,sys;print(len(json.load(open(sys.argv[1]))['hookSpecificOutput']['additionalContext']))" "$1"; }
# m1：待ち 0・1・3 個（役割 g。相手は公開の PR）
for n in 0 1 3; do
  python3 -I "$WT" --work "$W" clear g >/dev/null
  case $n in
    1) python3 -I "$WT" --work "$W" set g verdict ai-research-harness#252 >/dev/null || stop "m1-set";;
    3) python3 -I "$WT" --work "$W" set g verdict ai-research-harness#252 >/dev/null \
         && python3 -I "$WT" --work "$W" set g verdict ai-research-harness#253 --add >/dev/null \
         && python3 -I "$WT" --work "$W" set g merge ai-research-harness#250 --add >/dev/null || stop "m1-set";;
  esac
  for k in 1 2 3; do
    : > "$SRC/count"; s=$(date +%s%N)
    run_hook g "$SRC/count" "$SRC/out.json" "$SRC/h" || stop "m1-hook（終了が 0 でない）"
    e=$(date +%s%N)
    echo "== m1 待ち $n 個・$k 回目：$(( (e - s) / 1000000 )) ミリ秒・gh の呼び $(wc -l < "$SRC/count")・文字 $(chars "$SRC/out.json")"
  done
done
# m2：時間切れ（眠る偽の waits.py）
mkdir -p "$SRC/slow/tools/ops" && printf 'import time\ntime.sleep(60)\n' > "$SRC/slow/tools/ops/waits.py" || stop "m2-fake"
: > "$SRC/count"; s=$(date +%s%N)
run_hook g "$SRC/count" "$SRC/out.json" "$SRC/slow" || stop "m2-hook（終了が 0 でない）"
e=$(date +%s%N)
grep -q "確かめられなかった（7 秒で打ち切った）" "$SRC/out.json" || stop "m2-text（打ち切りの文が無い）"
echo "== m2 時間切れ：$(( (e - s) / 1000000 )) ミリ秒で終わり、「確かめられなかった（7 秒で打ち切った）」を出した"
# m3：7 役割の同時（待ち 1 つずつ）
for r in a b c d e f g; do python3 -I "$WT" --work "$W" set "$r" verdict ai-research-harness#252 >/dev/null || stop "m3-set"; done
: > "$SRC/count"; s=$(date +%s%N)
for r in a b c d e f g; do run_hook "$r" "$SRC/count" "$SRC/out-$r.json" "$SRC/h" & done
wait
e=$(date +%s%N)
bad=0; for r in a b c d e f g; do python3 -c "import json,sys;json.load(open(sys.argv[1]))" "$SRC/out-$r.json" 2>/dev/null || bad=$((bad+1)); done
echo "== m3 7 役割の同時：全体 $(( (e - s) / 1000000 )) ミリ秒・gh の呼びの合計 $(wc -l < "$SRC/count")・出力の読めない役割 $bad"
# 後片付け（この測りの場所だけ。名を固定）
rm -rf "$SRC"
echo "== 後片付け：測りの場所を消した"
echo "=== MEASURE END ==="
