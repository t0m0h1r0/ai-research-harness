#!/bin/sh
# 空のサーバから体制を作り直す入口（#375 の版 1）。中身は rebuild.py。使い方：rebuild.sh up|plan|check --help
set -eu
case "$0" in */*) d=${0%/*} ;; *) d=. ;; esac
if ! command -v python3 >/dev/null 2>&1; then
  [ "${1:-}" = up ] || { echo "python3 が無い（未）。次の 1 手：rebuild.sh up を流す" >&2; exit 3; }
  apt-get update && apt-get install -y python3 || { echo "python3 を入れられない。次の 1 手：root と網を確かめて、同じ命令を流す" >&2; exit 1; }
fi
exec python3 -I -B "$d/rebuild.py" "$@"
