#!/bin/sh
# 空のサーバから体制を作り直す入口（#375 の版 1）。中身は rebuild.py。何も入れない。使い方：rebuild.sh up|plan|check --help
set -eu
case "$0" in */*) d=${0%/*} ;; *) d=. ;; esac
if ! command -v python3 >/dev/null 2>&1; then
  echo "python3 が無い（何も変えていない）。次の 1 手：下の 1 行を流してから、同じ命令" >&2
  echo "apt-get update && apt-get install -y --no-remove python3" >&2
  exit 3
fi
exec python3 -I -B "$d/rebuild.py" "$@"
