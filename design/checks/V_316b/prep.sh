# 用意（手元の写しだけ。外を読まない）。引数：基盤のクローン R、空の置き場 B
set -eu; R=$1; B=$2; D=$(cd "$(dirname "$0")" && pwd); mkdir -p "$B/bin"
w(){ git clone -q --no-checkout "$R" "$B/$1"; git -C "$B/$1" checkout -q "$2"; git -C "$B/$1" remote remove origin; }
w base 272ee10b7be1cfb809d789ee46c4e13fb49d351f; w tree 3f432d959950ccadc6dc755fad4c3817abc2cba5; w tree2 32cd6271bab6c2cd0d4ec223934677899af0ec2b
cp "$D/claude" "$D/gh" "$B/bin/"; cp "$D"/*.sh "$D"/*.py "$B/"; chmod -R a+rX "$B"
