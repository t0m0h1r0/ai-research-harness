#!/bin/bash
# M3 の確かめ（#107）の回収（人の操作の 2 回目。いつ流してもよい。読み取りだけ）。
# final の印を待ち（上限、既定 50 分）、段の記録（時刻を除く）・観測・Remote Control の unit の journal の写しを出す。
# 写しは、セッションの識別・URL・ホスト名・利用者名を置き換えてから出す（公開に貼る前に、さらに漏えいの検査に通す）。
# 使い方：rc_collect.sh <WORK>（必須。0.5 の回は /var/tmp/arh-m3、回ごとの名の回は /var/tmp/arh-m3-<回>。C の PR #116 の軽微 2：
# 引数を忘れて前の回を黙って出さない）。出力の最初に、読んだ場所の名を出す。
# 起動の後の全ての起動の単位（再起動の要求から後片付けまで）も出す（rc_journal.py。0.5 の回の C の軽微 3、F の 0.6 の指示）
# 試験のための差し替え：M3_POLL（秒）、M3_LIMIT（見回りの回数）
set -uo pipefail
[ -n "${1:-}" ] || { echo "=== M3-COLLECT ABORT step=no-work-arg（読む場所を引数で渡す） ==="; exit 1; }
WORK=$1
[ -d "$WORK" ] || { echo "=== M3-COLLECT ABORT step=work-dir ==="; exit 1; }
STATE="$WORK/state"
HERE=$(cd "$(dirname "$0")" && pwd)
n=0
until grep -q '^final ' "$STATE" 2>/dev/null; do
  n=$((n + 1))
  if [ "$n" -gt "${M3_LIMIT:-1500}" ]; then
    echo "=== M3 未完了 stage=$(tail -1 "$STATE" 2>/dev/null | cut -d' ' -f1-2 || echo none) ==="
    echo "（何も変えていない。自動の段が終われば、同じ文をもう一度流すと通常の結果になる）"
    exit 0
  fi
  sleep "${M3_POLL:-2}"
done
RC_UNIT=$(python3 -I "$HERE/../m5/readvar.py" "$WORK/env" RC_UNIT) || { echo "=== M3-COLLECT ABORT step=env ==="; exit 1; }
echo "=== M3 WORK ${WORK##*/}（$RC_UNIT） ==="
echo "=== M3 STATE BEGIN ==="; awk '{print $1, $2, $4}' "$STATE"; echo "=== M3 STATE END ==="
echo "=== M3 OBS BEGIN ==="; cat "$WORK/obs.tsv" 2>/dev/null; echo "=== M3 OBS END ==="
NAMES="$(hostname) $(hostname -f 2>/dev/null || hostname) $(getent passwd | awk -F: '$3 >= 1000 && $1 !~ /^arh-/ && $1 != "nobody" {print $1}')"
red() {   # 制御の文字を除き、URL・識別・UUID・メール・IP・ホスト名・利用者名を置き換える（rc_journal.py と同じ規則）
  python3 -I "$HERE/rc_journal.py" redact -- $NAMES
}
# 起動の単位ごとの末尾（止め方の行とセッションの行が必ず入るように。PR #110 の C・E の軽微）
for k in start control before-reboot boot; do
  f="$WORK/private/inv-$k"
  echo "=== M3 JOURNAL $k BEGIN（$RC_UNIT の起動の単位の末尾 60 行。置き換えた写し） ==="
  if [ -s "$f" ]; then
    journalctl -a -o short-iso --no-pager "_SYSTEMD_INVOCATION_ID=$(cat "$f")" 2>/dev/null | cut -d' ' -f1,3- | tail -60 | red
  else
    echo "（この起動の単位は無い）"
  fi
  echo "=== M3 JOURNAL $k END ==="
done
# 起動の後の全ての起動の単位（起動し直しの原因を読むため。systemd の行は全て、サーバの出力は先頭・末尾）
T0=$(awk '$1 == "reboot" && $2 == "requested" {print $3}' "$STATE" | tail -1)
T1=$(awk '$1 == "cleanup" {print $3}' "$STATE" | tail -1)
echo "=== M3 JOURNAL after-reboot-all BEGIN（$RC_UNIT。再起動の要求から後片付けまで。置き換えた写し） ==="
if [ -n "$T0" ]; then
  python3 -I "$HERE/rc_journal.py" after "$RC_UNIT" "$T0" "${T1:-}" -- $NAMES
else
  echo "（再起動の要求の記録が無い）"
fi
echo "=== M3 JOURNAL after-reboot-all END ==="
