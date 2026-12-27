# 文の囲みを、1 字も替えずに取り出す。引数：基盤のクローン、文の在る commit、渡された SHA-256、置き場 B。値が違えば何も置かない
set -eu
R=$1 C=$2 W=$3 H=$4/h
rm -f "$H/p1.sh" "$H/p2.sh" "$H/doc.md"
git -C "$R" show "$C:docs/shared-tool-v082-user-text.md" > "$H/doc.tmp"
N=$(sha256sum "$H/doc.tmp" | cut -c1-64)
[ "$N" = "$W" ] || { rm -f "$H/doc.tmp"; echo "文の SHA-256 が違う（$N）：取り出さない"; exit 1; }
mv "$H/doc.tmp" "$H/doc.md"
awk -v p="$H/p1.sh" -v q="$H/p2.sh" '/^```/{n++;next} n==1{print > p} n==3{print > q}' "$H/doc.md"
grep -c '^```' "$H/doc.md"; sha256sum "$H/p1.sh" "$H/p2.sh" | cut -c1-64   # 囲みの数が 4 でなければ、読み直して番号を合わせる
