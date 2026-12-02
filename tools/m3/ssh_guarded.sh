#!/bin/bash
# 試験用のホストへの SSH の経路（#107、運用規約 7 節、要求仕様 R-SAFE-2）。**使うのは G だけ**。
# 標準の入力の命令の本文の前に、ホストの検査の本文（host_guard_paste.txt。--mark-optional の時は
# host_guard_paste_onetime.txt）を置き、試験用のホストの `bash -s` に送る。向こう側で検査が止めれば、命令は流れない
# （検査の後に `=== M3 SSH GUARD PASSED ===` を出してから命令に入る）。
# 接続の設定は専用のファイル（-F。利用者の ~/.ssh/config は読まない）。鍵・向き先・既知のホストの鍵はそのファイルに書く
# （ssh_conf.template）。このスクリプトは、研究のホストでは ssh を呼ぶことのほかに何も流さない。
# 使い方：ssh_guarded.sh [--mark-optional] < 命令の本文
# 試験のための差し替え：ARH_M3_SSH_CONF（既定 ~/.ssh/arh-m3-g.conf）
set -euo pipefail
abort() { echo "=== M3-SSH ABORT step=$1 ==="; exit 1; }
HERE=$(cd "$(dirname "$0")" && pwd)
CONF=${ARH_M3_SSH_CONF:-$HOME/.ssh/arh-m3-g.conf}
HOST=arh-m3-test
case "${1:-}" in
  "") G="$HERE/host_guard_paste.txt" ;;
  --mark-optional) G="$HERE/host_guard_paste_onetime.txt" ;;
  *) abort bad-arg ;;
esac
[ -f "$CONF" ] || abort no-conf
[ -f "$G" ] || abort no-guard
BODY=$(cat)
[ -n "$BODY" ] || abort no-commands
# 本文は送る前に構文だけを確かめる（bash -n：流さない）。構文の誤りの本文を、途中まで流さない
printf '%s\n' "$BODY" | bash -n 2>/dev/null || abort body-syntax
# 本文は base64 にして、関数の中の bash -c の引数で渡す（E の PR #123 の軽微 1：本文の中の単独の `}` が関数を早く閉じ、
# 後ろの行が検査より前に流れる形を作らない）。標準の入力は /dev/null（C の軽微 1・E の重大 2：本文の中の命令が、送った
# 本文を読んで食べない）。最後に `=== M3 SSH BODY END rc=<終了> ===` を出す（これが無い出力は、途中で止まった）
B64=$(printf '%s\n' "$BODY" | base64 -w0) || abort encode
{ echo 'm3_main() {'; grep -v '^#' "$G"; echo 'echo "=== M3 SSH GUARD PASSED ==="'
  # 向こうで base64 が無い・解けない・空なら、流さずに止める（E の PR #123 の重大：本文を流さずに rc=0 と出さない）
  echo 'command -v base64 >/dev/null 2>&1 || { echo "=== M3-SSH ABORT step=no-base64 ==="; exit 1; }'
  echo "m3_body=\$(printf '%s' '$B64' | base64 -d) && [ -n \"\$m3_body\" ] || { echo \"=== M3-SSH ABORT step=decode ===\"; exit 1; }"
  echo 'bash -c "$m3_body" </dev/null; rc=$?'
  echo 'echo "=== M3 SSH BODY END rc=$rc ==="'; echo 'return "$rc"'; echo '}'; echo 'm3_main </dev/null'; } |
  ssh -F "$CONF" -T "$HOST" 'bash -s'
