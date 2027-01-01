#!/bin/bash
set -eu
cd "$(dirname "$0")"
umask 077
[[ "${LAB_LEDGER_SCOPE:-}" == isolated ]] || { echo 'isolated test ledger only' >&2; exit 2; }
exec 9>state/square-watch.lock
flock -n 9 || exit 0
L=${LAB_LEDGER:?set absolute path to ledger.sh}
set -o pipefail
for ((i=0;i<720;i++)); do
  if "$L" show | python3 -c 'import sys,json; d=json.load(sys.stdin);sys.exit(not (len(d["reserved"])<5 and not d["paused"] and d["limit_GB"]-d["GB"]>=17))' && awk '/MemAvailable/ {ok=$2>=17825792} END{exit !ok}' /proc/meminfo; then
    "$L" run codex-lab-square01 0.1 1 -- timeout 600 python3 -Bu dispatch.py
    exit
  fi
  sleep 120
done
echo expired
