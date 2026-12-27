# 流す前の用意。引数：基盤のクローン、空の置き場 B。@H@ は管理者のホーム（流す前に sed で替える）。gh は読むだけ
set -eu
R=$1 B=$2 S=$(cd "$(dirname "$0")" && pwd); G=t0m0h1r0/ai-research-harness; T=c3299e931daabc0347a2d791b17e7c1fcd8de998
mkdir -p "$B/h/www/t0m0h1r0" "$B/h/work" "$B/opt" "$B/root"; H=$B/h
for f in ns lib build scen scen2; do sed "s#@H@#$HOME#g" "$S/$f.sh" > "$H/$f.sh"; done; sed "s#@H@#$HOME#g" "$S/server.py" > "$H/server.py"
git -C "$R" show c2e3b02d771552b58e4efdc22c7e70e7d3d61868:docs/shared-tool-v081-user-text.md > "$H/doc.md"
awk -v p="$H/p1.sh" -v q="$H/p2.sh" '/^```/{n++;next} n==1{print > p} n==3{print > q}' "$H/doc.md"   # 文の 2 つの囲みを、そのまま取り出す
gh api "repos/$G/releases/tags/v0.8.1" > "$H/rel.json"
gh api "repos/$G/issues/1/comments?per_page=100&since=2026-12-25T07:08:19Z" --paginate -q '.[]|{id,body,created_at,updated_at,author_association}' > "$H/comments.jsonl"
U=$H/www/$G.git; git clone -q --bare "$R" "$U"; cd "$U"
git for-each-ref --format='%(refname)' | { grep -vE 'refs/tags/|refs/heads/main$' || true; } | while read -r r; do git update-ref -d "$r"; done
git update-ref refs/heads/main "$T"; git symbolic-ref HEAD refs/heads/main; git repack -adq; git update-server-info
cd "$H"; openssl req -x509 -newkey rsa:2048 -nodes -keyout key.pem -out cert.pem -days 30 -subj /CN=fake -addext 'subjectAltName=DNS:github.com,DNS:api.github.com'
printf '127.0.0.1 localhost github.com api.github.com\n' > hosts
git -C "$R" show v0.6.3:tools/ops/hooks/session_start.py > session_start.py.before-team; tar cf old.tar session_start.py.before-team
touch "$B/opt/FAKE" "$B/root/FAKE"; chown -R 65534:65534 "$B/opt" "$B/root" work
