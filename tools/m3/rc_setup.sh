#!/bin/bash
# M3 の確かめ（#107）の開始：試験用のホストの検査、Remote Control の unit と自動の段の unit を置き、自動の段を始める。
# 人の操作 1（準備）の中で、信頼の受け入れ（専用の作業の場所で対話の `claude remote-control` を一度）の後に、root が流す。
# 書かれていない命令は足さない。消す命令は無い。
# 使い方：rc_setup.sh <回の名>（`r` と数字 1〜3 字。例 r2。固定のコミットの道具の中から流す）。unit・作業の場所・Remote Control の
# 名は回ごと（arh-rc-test-<回>.service、arh-m3-auto-<回>.service、/var/tmp/arh-m3-<回>）。前の回の物は消さない（F の判断、#107）
# 試験のための差し替え：M3_UNIT_DIR（/etc/systemd/system）、M3_WORK（/var/tmp/arh-m3-<回>）、M3_RC_DIR（/srv/arh-rc）、
# M3_CLAUDE（claude の絶対のパス。既定は command -v claude）、M5_BOOT_ID_FILE、M3_RESEARCH_LOCAL（/opt/arh-tool-local。研究のホストの運用の道具の置き場）、
# M3_HOST_MARK（/etc/arh-test-host。試験用のホストの印）
set -euo pipefail
abort() { printf '=== M3-SETUP ABORT step=%s（何も変えていない、または止めた所まで） ===\n' "$1"; exit 1; }
HERE=$(cd "$(dirname "$0")" && pwd)
RUN=${1:-}
[[ "$RUN" =~ ^r[0-9]{1,3}$ ]] || abort bad-run-name
UNIT_DIR=${M3_UNIT_DIR:-/etc/systemd/system}
WORK=${M3_WORK:-/var/tmp/arh-m3-$RUN}
RC_DIR=${M3_RC_DIR:-/srv/arh-rc}
RC_UNIT=arh-rc-test-$RUN.service
AUTO_UNIT=arh-m3-auto-$RUN.service

echo "== 試験用のホストの検査（違えば何もしない）"
[ "$(id -u)" = 0 ] || abort not-root
# 試験用のホストの識別は、GPU の有無だけに依らせない（ユーザーの判断 2026-12-01、#107 の 0.6。C の PR #113 の重要 1）：
# (1) 試験用のホストの印のファイルがある（利用者が試験用のホストにだけ置く。研究のホストには置かない）、(2) 研究のホストの
# 運用の道具の置き場（漏えいの検査の禁止の値）が無い（GPU の有無は使わない：ユーザーの指示その 35。試験用のホストにも GPU がある）、(3) Remote Control のサーバは 1 つまで（指示を受ける root の会話のサーバを数える。M5 と同じ）、
# (4) この回の場所・unit が無い。前の回の unit（Remote Control・自動の段の両方）は、有効でも動作中でもない（名前で区別し、
# 前の回の物は消さない・読み取りだけ。F の判断、#107）
MARK=${M3_HOST_MARK:-/etc/arh-test-host}
[ -f "$MARK" ] && [ ! -L "$MARK" ] || abort no-test-host-mark-file
RLOCAL=${M3_RESEARCH_LOCAL:-/opt/arh-tool-local}
[ ! -e "$RLOCAL" ] && [ ! -L "$RLOCAL" ] || abort research-tooling
command -v pgrep >/dev/null || abort no-pgrep
# 直の版と npm の版。pgrep の終了は 0（あった）・1（無かった）だけを信じ、ほか（誤り）は止める（E の PR #113 の軽微 1）
prc=0; RCN=$(pgrep -c -f '(^|/)(claude|claude-code/cli\.js)( .*)? (remote-control|rc)( |$)') || prc=$?
[ "$prc" -le 1 ] && [ -n "$RCN" ] || abort pgrep-failed
[ "$RCN" -le 1 ] || abort rc-servers-many
[ ! -e "$WORK" ] || abort earlier-run                                     # この回の場所が既にある
[ ! -e "$UNIT_DIR/$RC_UNIT" ] && [ ! -e "$UNIT_DIR/$AUTO_UNIT" ] || abort units-exist
for f in "$UNIT_DIR"/arh-rc-test*.service "$UNIT_DIR"/arh-m3-auto*.service; do   # 前の回の unit（0.5 の名を含む）
  [ -e "$f" ] || continue
  u=${f##*/}
  en=$(systemctl is-enabled "$u" 2>/dev/null | head -1 || true)
  [ "$en" = disabled ] || abort prev-unit-enabled                       # 有効・不明は止める
  act=$(systemctl is-active "$u" 2>/dev/null | head -1 || true)
  case "$act" in inactive|failed) ;; *) abort prev-unit-active ;; esac   # 動作中・不明は止める
done
[ -d "$RC_DIR" ] || abort no-rc-dir                                       # 準備：専用の作業の場所（人が信頼を受け入れた所）
for c in script pgrep systemd-analyze journalctl; do command -v "$c" >/dev/null || abort "no-$c"; done
# 再起動の前の止め方の行を、起動の後に読む：journal が再起動をまたいで残る（保存の場所がある）こと（PR #110 の E の重大 1）
[ -d "${M3_JOURNAL_DIR:-/var/log/journal}" ] || abort journal-not-persistent
CL=${M3_CLAUDE:-$(command -v claude || true)}; [ -n "$CL" ] && [ -x "$CL" ] || abort no-claude
case "$CL" in /*) ;; *) abort claude-not-absolute ;; esac
RH=$(getent passwd root | cut -d: -f6); [ -n "$RH" ] && [ -d "$RH" ] || abort no-root-home      # root のホーム（~/.claude.json の信頼）

echo "== 作業の場所と印"
install -d -m 700 "$WORK" || abort work
if [ -n "${M5_BOOT_ID_FILE:-}" ]; then tr -d '\n' < "$M5_BOOT_ID_FILE"; else awk '{print $22}' /proc/1/stat; fi \
  > "$WORK/test-host.ok" || abort test-host-mark
printf 'declare -- RC_UNIT="%s"\ndeclare -- AUTO_UNIT="%s"\n' "$RC_UNIT" "$AUTO_UNIT" > "$WORK/env" || abort env

echo "== Remote Control の unit（#107 の 0.4：script -e と exec、ExecStop で子に SIGINT、Restart=always・上限）"
# systemd の Exec の行では $MAINPID は systemd が置き換え、$$ は sh に $ として渡る。ExecStop の語：no-child（送る子が無い）、
# sent-exited <秒>（SIGINT を送り待ちの内に終わった）、timeout <秒>（55 秒で打ち切り。残りに systemd の SIGTERM・SIGKILL が行く）
cat > "$UNIT_DIR/$RC_UNIT" <<UNIT || abort rc-unit
[Unit]
Description=arh M3 Remote Control test (test host only, #107)
Wants=network-online.target
After=network-online.target
StartLimitIntervalSec=1h
StartLimitBurst=10

[Service]
Type=exec
User=root
Environment=HOME=$RH
WorkingDirectory=$RC_DIR
ExecStart=/usr/bin/script -q -e -f -c "exec $CL remote-control --name arh-rc-test-$RUN" /dev/null
ExecStop=/bin/sh -c 'c=\$\$(pgrep -P \$MAINPID); if [ -z "\$\$c" ]; then echo "ExecStop: no-child"; exit 0; fi; kill -INT \$\$c; n=0; while kill -0 \$\$c 2>/dev/null && [ \$\$n -lt 55 ]; do n=\$\$((n+1)); sleep 1; done; if kill -0 \$\$c 2>/dev/null; then echo "ExecStop: timeout \$\$n"; else echo "ExecStop: sent-exited \$\$n"; fi'
TimeoutStopSec=60
Restart=always
RestartSec=30
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
UNIT
chmod 644 "$UNIT_DIR/$RC_UNIT" || abort rc-unit-mode

echo "== 自動の段の unit"
cat > "$UNIT_DIR/$AUTO_UNIT" <<UNIT || abort auto-unit
[Unit]
Description=arh M3 auto stages (test host only, #107)
After=$RC_UNIT

[Service]
Type=exec
ExecStart=/bin/bash $HERE/rc_auto.sh $WORK $RUN

[Install]
WantedBy=multi-user.target
UNIT
chmod 644 "$UNIT_DIR/$AUTO_UNIT" || abort auto-unit-mode

echo "== unit の確かめ（systemd-analyze verify）と有効化"
systemd-analyze verify "$UNIT_DIR/$RC_UNIT" "$UNIT_DIR/$AUTO_UNIT" || abort unit-verify
systemctl daemon-reload || abort reload
systemctl enable --quiet "$RC_UNIT" "$AUTO_UNIT" || abort enable          # 再起動の後に両方が動く（RC の unit は自動の段が先に始める）
systemctl start --no-block "$AUTO_UNIT" || abort auto-start
echo "=== M3-SETUP END ==="
