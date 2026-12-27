# 用意（手元の写しだけ。外を読まない）。引数：基盤のクローン R、空の置き場 B
# tree＝main e50b0e9（#316 のマージの後）、tree2＝PR #317 の head
set -eu; R=$1; B=$2; D=$(cd "$(dirname "$0")" && pwd); mkdir -p "$B/bin"
w(){ git clone -q --no-checkout "$R" "$B/$1"; git -C "$B/$1" checkout -q "$2"; git -C "$B/$1" remote remove origin; }
w tree e50b0e97f18930d7d56c151b64c69e53e59dd54a; w tree2 412915652310cd2b8088477074ae66a243eb976c
cp "$D/claude" "$D/gh" "$B/bin/"; cp "$D"/*.sh "$D"/*.py "$B/"; chmod -R a+rX "$B"
