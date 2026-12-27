# 流す前に、偽の環境である事を確かめる。1 つでも外れたら 9 で終わる
ok=1; c(){ if eval "$2"; then echo "  ok  $1"; else echo "  NG  $1"; ok=0; fi; }
c "nobody・権能なし・権限を足せない" '[ "$(id -u)" = 65534 ] && grep -q "^CapEff:.0000000000000000" /proc/self/status && grep -q "^NoNewPrivs:.1" /proc/self/status'
c "claude と gh は偽物" '[ "$(command -v claude)" = /mnt/bin/claude ] && [ "$(claude)" = FAKE-CLAUDE ] && [ "$(command -v gh)" = /mnt/bin/gh ] && [ "$(gh)" = FAKE-GH ]'
c "管理者のホーム・/opt・/home・/run は空（mount が作る空の /run/mount のほか）" '[ -z "$(find "$ADMIN" /opt /home /run -mindepth 1 ! -path "/run/mount*")" ]'
c "外の網が無い" '[ -z "$(ip route 2>/dev/null)" ] && [ "$(ip -o link | grep -vc " lo:")" = 0 ]'
c "/mnt・/etc・/usr に書けない" '[ ! -w /mnt ] && [ ! -w /mnt/tree ] && [ ! -w /etc ] && [ ! -w /usr/bin ]'
c "ほかの処理が見えない" '[ "$(ls -d /proc/[0-9]* | wc -l)" -lt 10 ]'
c "認証の変数が無い" '! env | grep -qiE "token|anthropic|claude"'
[ $ok = 1 ] || exit 9
mkdir -p /tmp/home
exec "$@"
