#!/bin/bash
# M3 の確かめ（#107）の回収（人の操作の 2 回目。いつ流してもよい。読み取りだけ）。
# final の印を待ち（上限、既定 50 分）、段の記録（時刻を除く）・観測・Remote Control の unit の journal の写しを出す。
# 写しは、セッションの識別・URL・ホスト名・利用者名を置き換えてから出す（公開に貼る前に、さらに漏えいの検査に通す）。
# 使い方：rc_collect.sh [<WORK>]（既定 /var/tmp/arh-m3）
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
echo "=== M3 JOURNAL BEGIN（$RC_UNIT。置き換えた写し、200 行まで） ==="
NAMES="$(hostname) $(hostname -f 2>/dev/null || hostname) $(getent passwd | awk -F: '$3 >= 1000 && $1 !~ /^arh-/ && $1 != "nobody" {print $1}')"
journalctl -u "$RC_UNIT" -o short-iso --no-pager 2>/dev/null | cut -d' ' -f1,3- | python3 -I -c "
import re, sys
names = sorted({x for x in sys.argv[1:] if len(x) >= 3}, key=len, reverse=True)
n = 0
for line in sys.stdin:
    s = re.sub(r'https?://\S+', '<URL>', line.rstrip('\n'))
    s = re.sub(r'session_[A-Za-z0-9]{6,}', '<SESSION>', s)
    s = re.sub(r'\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b', '<UUID>', s)
    for x in names:
        s = s.replace(x, '<NAME>')
    print(s); n += 1
    if n >= 200:
        print('（200 行で打ち切り）'); break" $NAMES
echo "=== M3 JOURNAL END ==="
