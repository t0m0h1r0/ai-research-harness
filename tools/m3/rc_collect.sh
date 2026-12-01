#!/bin/bash
# M3 の確かめ（#107）の回収（人の操作の 2 回目。いつ流してもよい。読み取りだけ）。
# final の印を待ち（上限、既定 50 分）、段の記録（時刻を除く）・観測・Remote Control の unit の journal の写しを出す。
# 写しは、セッションの識別・URL・ホスト名・利用者名を置き換えてから出す（公開に貼る前に、さらに漏えいの検査に通す）。
# 使い方：rc_collect.sh [<WORK>]（既定 /var/tmp/arh-m3＝0.5 の回。回ごとの名の回は /var/tmp/arh-m3-<回>）
# 試験のための差し替え：M3_POLL（秒）、M3_LIMIT（見回りの回数）
set -uo pipefail
WORK=${1:-/var/tmp/arh-m3}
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
echo "=== M3 STATE BEGIN ==="; awk '{print $1, $2, $4}' "$STATE"; echo "=== M3 STATE END ==="
echo "=== M3 OBS BEGIN ==="; cat "$WORK/obs.tsv" 2>/dev/null; echo "=== M3 OBS END ==="
NAMES="$(hostname) $(hostname -f 2>/dev/null || hostname) $(getent passwd | awk -F: '$3 >= 1000 && $1 !~ /^arh-/ && $1 != "nobody" {print $1}')"
red() {   # 制御の文字を除き、URL・セッションの識別・UUID・メール・IP・環境の識別・ホスト名・利用者名を置き換える
  python3 -I -c "
import re, sys
names = sorted({x for x in sys.argv[1:] if len(x) >= 3}, key=len, reverse=True)
for line in sys.stdin:
    s = re.sub(r'\x1b\[[0-9;?]*[ -/]*[@-~]', '', line.rstrip('\n'))
    s = re.sub(r'[\x00-\x08\x0b-\x1f\x7f]', '', s)
    s = re.sub(r'https?://\S+', '<URL>', s)
    s = re.sub(r'\b(session|env|cse|trig)_[A-Za-z0-9]{6,}', r'<\1-ID>', s)
    s = re.sub(r'\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b', '<UUID>', s)
    s = re.sub(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}', '<EMAIL>', s)
    s = re.sub(r'\b\d{1,3}(\.\d{1,3}){3}\b', '<IP>', s)
    for x in names:
        s = s.replace(x, '<NAME>')
    print(s)" $NAMES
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

