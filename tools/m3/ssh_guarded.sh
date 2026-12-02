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
# 全体を 1 つの関数にして、標準の入力を /dev/null にして呼ぶ（C の PR #123 の軽微 1：本文の中の命令が標準の入力を読むと、
# 後ろの行を黙って食べる）。bash は関数の定義を読み終えてから流すので、本文の途中の命令は送った本文を読めない。
# 終わりに `=== M3 SSH BODY END ===` を出す（これが無い出力は、途中で止まった）
{ echo 'm3_main() {'; grep -v '^#' "$G"; echo 'echo "=== M3 SSH GUARD PASSED ==="'; printf '%s\n' "$BODY"
  echo 'echo "=== M3 SSH BODY END ==="'; echo '}'; echo 'm3_main </dev/null'; } |
  ssh -F "$CONF" -T "$HOST" 'bash -s'
