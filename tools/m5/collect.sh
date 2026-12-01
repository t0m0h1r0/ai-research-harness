#!/bin/bash
# M5 の回収（人の操作の 2 回目。いつ流してもよい。読み取りだけで、状態と証拠を変えない）。
#   collect.sh        ：自動の段の終わり（final の印）を待ってから、段の記録・区間 A と C の結果・sha256・区切りの数を出す。
#                       上限（既定 50 分）までに final が無ければ「未完了」と、今の段を出して終わる（後で同じ文を流せば通常の結果）。
#   collect.sh <K>    ：証拠の束の K 番目の区切り（19,500 字）を出す。
# 試験のための差し替え：M5_WORK_GLOB、M5_POLL（秒）、M5_LIMIT（見回りの回数）
set -uo pipefail
abort() { printf '=== M5-D ABORT step=%s ===\n' "$1"; exit 1; }
# shellcheck disable=SC2206
D=( ${M5_WORK_GLOB:-/var/tmp/arh-m5.*} )
[ "${#D[@]}" -eq 1 ] && [ -d "${D[0]}" ] || abort work-dir-not-one          # 2 回流した場所を読み違えない
WORK=${D[0]}
case "${1:-}" in *[!0-9]*) abort part-arg ;; esac
K=${1:-}
AUTO="$WORK/auto"; STATE="$AUTO/state"; B64="$WORK/evidence.gz.b64"
W=19500

if [ -n "$K" ]; then
  grep -q '^final ' "$STATE" 2>/dev/null || abort not-final
  [ -f "$B64" ] || abort no-evidence
  n=$(( ($(wc -c < "$B64") + W - 1) / W ))
  [ "$K" -ge 1 ] && [ "$K" -le "$n" ] || abort part-range
  echo "=== M5 EVIDENCE PART $K/$n BEGIN ==="
  cut -c$(( (K - 1) * W + 1 ))-$(( K * W )) "$B64"
  echo "=== M5 EVIDENCE PART $K/$n END ==="
  echo "part_sha256=$(cut -c$(( (K - 1) * W + 1 ))-$(( K * W )) "$B64" | tr -d '\n' | sha256sum | cut -d' ' -f1)"
  exit 0
fi

n=0
until grep -q '^final ' "$STATE" 2>/dev/null; do
  n=$((n + 1))
  if [ "$n" -gt "${M5_LIMIT:-1500}" ]; then
    echo "=== M5 未完了 stage=$(tail -1 "$STATE" 2>/dev/null | cut -d' ' -f1-2 || echo none) ==="
    echo "（何も変えていない。自動の段が終われば、同じ文をもう一度流すと通常の結果になる）"
    exit 0
  fi
  sleep "${M5_POLL:-2}"
done
echo "=== M5 STATE BEGIN ==="
awk '{print $1, $2, $4}' "$STATE"                                   # 段・状態・詳細（時刻は除く）
echo "=== M5 STATE END ==="
echo "=== M5-A RESULT BEGIN ==="; cat "$WORK/result-a.json" 2>/dev/null || echo absent; echo "=== M5-A RESULT END ==="
echo "result_a_sha256=$(sha256sum "$WORK/result-a.json" 2>/dev/null | cut -d' ' -f1 || echo absent)"
echo "=== M5-C OUTPUT BEGIN ==="; cat "$AUTO/c.out" 2>/dev/null || echo absent; echo "=== M5-C OUTPUT END ==="
if [ -f "$B64" ]; then
  echo "evidence_b64_sha256=$(sha256sum "$B64" | cut -d' ' -f1) parts=$(( ($(wc -c < "$B64") + W - 1) / W ))"
else
  echo "evidence_b64_sha256=absent parts=0"
fi
