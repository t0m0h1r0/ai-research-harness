#!/bin/bash
# M3：再起動の後の Remote Control の自動の復帰の確かめ（#107）の自動の段。試験用のホストだけで、unit（arh-m3-auto.service）
# から root で動く。人の操作は準備（信頼の受け入れと開始の文）と回収の 2 回で、時刻の条件なし（要求仕様 R-OPS-6）。
# 各段は前の段の完了の印を見て進み、失敗はその段で止まって <WORK>/state に残る（M5 の tools/m5/auto.sh と同じ型）。
#
# 段：check → start-rc → control（同じ止め方の systemctl restart で同じセッションが戻るか）→ reboot →（起動の後）
#     after-boot → settle（15 分の観察）→ cleanup（Remote Control の unit を止めて無効にする）→ final
# 使い方：rc_auto.sh <WORK>。<WORK>/env（rc_setup.sh が書く。readvar.py の形）から RC_UNIT・AUTO_UNIT を読む。
#
# 読み方（PR #110 の C・E の判定で直した）：
# - セッションの識別は、unit の**起動の単位（InvocationID）**に絞って読む（止まる側の古いプロセスの行を、新しいサーバの物と
#   読まない）。同じ・違うは「新しい起動の単位に出た識別の**集合**に、前の識別があるか」で決め、出た識別の数も記録する。
# - 止め方の結果は、止めた起動の単位の ExecStop の行の語で読む：sent-exited（SIGINT を送り、待ちの内に終わった。正常）、
#   timeout（55 秒で打ち切り、systemd の SIGTERM・SIGKILL が行く）、no-child（送る子が無い）、no-line（行が無い）。
# - セッションの識別は <WORK>/private（root の 0700）にだけ置き、結果には「同じ・違う」と数だけを書く。
#
# 試験のための差し替え（既定は実機の物）：M5_BOOT_ID_FILE、M3_BOOT_EPOCH、M3_POLL（秒）、M3_LIMIT（待ちの見回りの
# 上限の回数）、M3_SETTLE（起動の後に観察する見回りの回数。既定 450 × 2 秒 = 15 分）、M3_FAULT（試験だけ）
set -uo pipefail
WORK=${1:?WORK}
STATE="$WORK/state"; LOG="$WORK/log"; OBS="$WORK/obs.tsv"; PRIV="$WORK/private"
BOOT_ID_FILE=${M5_BOOT_ID_FILE:-}
POLL=${M3_POLL:-2}
LIMIT=${M3_LIMIT:-300}                         # 待ちの上限（既定 2 秒 × 300 = 10 分）
SETTLE=${M3_SETTLE:-450}
HERE=$(cd "$(dirname "$0")" && pwd)
SID_RE='session_[A-Za-z0-9]{12,}'              # Remote Control の出力の URL の中の識別（準備の操作 1 の出力で確かめる）

now() { date -u +%s; }
log() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" >> "$LOG"; }
mark() { printf '%s %s %s %s\n' "$1" "$2" "$(now)" "${3:--}" >> "$STATE"; log "段 $1：$2 ${3:-}"; }
obs() { printf '%s\t%s\n' "$1" "$2" >> "$OBS"; }
is_done() { grep -q "^$1 done " "$STATE" 2>/dev/null; }
final() { grep -q '^final ' "$STATE" 2>/dev/null; }
boot_id() { if [ -n "$BOOT_ID_FILE" ]; then tr -d '\n' < "$BOOT_ID_FILE"; else awk '{print $22}' /proc/1/stat; fi; }
boot_epoch() {
  if [ -n "${M3_BOOT_EPOCH:-}" ]; then echo "$M3_BOOT_EPOCH"; return; fi
  echo $(( $(awk '/^btime /{print $2}' /proc/stat) + $(awk '{print $22}' /proc/1/stat) / $(getconf CLK_TCK) ))
}
fault() { [ "${M3_FAULT:-}" = "$1" ] || return 0; : "$M3_FAULT_UNSET_FOR_TEST"; }
enter() { CUR=$1; fault "$1"; }
unit_prop() { systemctl show -p "$2" --value "$1" 2>/dev/null | head -1; }

# 起動の単位の journal（-a：端末の制御の文字を含む行も本文で出す）
inv_lines() { journalctl -a -o cat --no-pager "_SYSTEMD_INVOCATION_ID=$1" 2>/dev/null; }
inv_sids() { inv_lines "$1" | grep -oE "$SID_RE" | sort -u; }
# 止めた起動の単位の ExecStop の語（rc_setup.sh の ExecStop が書く）
stop_word() {
  local l; l=$(inv_lines "$1" | grep -oE 'ExecStop: (sent-exited|timeout|no-child)' | tail -1)
  if [ -n "$l" ]; then printf '%s' "${l#ExecStop: }"; else printf 'no-line'; fi
}
# 今の起動の単位が old と違い（新しく起動した）、その単位に識別が 1 つ以上出るまで待つ。新しい単位の ID を返す
wait_new_invocation() {
  local old=$1 n=0 inv=""
  while [ "$n" -le "$LIMIT" ]; do
    inv=$(unit_prop "$RC_UNIT" InvocationID)
    if [ -n "$inv" ] && [ "$inv" != "$old" ] && [ -n "$(inv_sids "$inv")" ]; then printf '%s' "$inv"; return 0; fi
    n=$((n + 1)); sleep "$POLL"
  done
  printf '%s' "$inv"; return 1
}
# 前の識別（ファイル）が、起動の単位の識別の集合にあるか：yes・no・no-session
same_in() {
  local inv=$1 prev; prev=$(cat "$2" 2>/dev/null)
  if [ -z "$(inv_sids "$inv")" ]; then printf 'no-session'; return; fi
  if inv_sids "$inv" | grep -qxF "$prev"; then printf 'yes'; else printf 'no'; fi
}

# 確かめの後に root の Remote Control の入口を残さない（C の重要 2）。自動の段の unit は無効にするだけ（自分を止めない）
cleanup() {
  is_done cleanup && return 0
  systemctl disable --now "$RC_UNIT" >/dev/null 2>&1 || true
  systemctl disable "$AUTO_UNIT" >/dev/null 2>&1 || true
  obs m3.cleanup "$(unit_prop "$RC_UNIT" ActiveState) $(systemctl is-enabled "$RC_UNIT" 2>/dev/null || echo unknown)"
  mark cleanup done
}
fail() { mark "$1" failed "$2"; if [ -n "${RC_UNIT:-}" ]; then cleanup; fi; mark final failed "$1"; exit 1; }

CUR=start
on_exit() {
  local rc=$?
  trap - EXIT
  set +u
  final && return
  if [ "$CUR" = rebooting ] && [ "$(awk '$1 == "reboot" && $2 == "requested" {print $4}' "$STATE" | tail -1)" = "$(boot_id)" ]; then
    return
  fi
  is_done check || return
  mark "$CUR" failed "unexpected-exit=$rc"
  if [ -n "${RC_UNIT:-}" ]; then cleanup; fi
  mark final failed unexpected-exit
}
on_signal() { trap - EXIT; log "停止の信号で終わる（段 $CUR。印は書かない）"; exit 143; }

mkdir -p "$WORK"; touch "$STATE" "$OBS"; install -d -m 700 "$PRIV"
final && { log "終わっている（何もしない）"; exit 0; }
trap on_exit EXIT
trap on_signal TERM INT HUP

enter check
[ -s "$WORK/test-host.ok" ] || { mark check failed no-test-host-mark; mark final failed check; exit 1; }
if command -v nvidia-smi >/dev/null 2>&1; then mark check failed gpu-present; mark final failed check; exit 1; fi
RC_UNIT=$(python3 -I "$HERE/../m5/readvar.py" "$WORK/env" RC_UNIT) || RC_UNIT=""
AUTO_UNIT=$(python3 -I "$HERE/../m5/readvar.py" "$WORK/env" AUTO_UNIT) || AUTO_UNIT=""
if [ -z "$RC_UNIT" ] || [ -z "$AUTO_UNIT" ]; then RC_UNIT=""; fail env env-read; fi
BOOT_A=$(cat "$WORK/test-host.ok")
REQ=$(awk '$1 == "reboot" && $2 == "requested" {print $4}' "$STATE" | tail -1)

if [ -z "$REQ" ]; then
  [ "$(boot_id)" = "$BOOT_A" ] || fail check boot-changed-before-reboot
  is_done check || mark check done

  # ---- start-rc：Remote Control の unit を始め、その起動の単位にセッションの識別が出る（印）
  enter start-rc
  if ! is_done start-rc; then
    old=$(unit_prop "$RC_UNIT" InvocationID)
    systemctl start "$RC_UNIT" || fail start-rc systemctl-start
    inv=$(wait_new_invocation "$old") || fail start-rc no-session
    printf '%s\n' "$inv" > "$PRIV/inv-start"
    inv_sids "$inv" | head -1 > "$PRIV/sid-1"
    obs m3.start_sessions "$(inv_sids "$inv" | grep -c . || true)"
    mark start-rc done
  fi

  # ---- control：同じ止め方の systemctl restart（止め方の側と再起動の側を分ける対照）
  enter control
  if ! is_done control; then
    old=$(cat "$PRIV/inv-start")
    systemctl restart "$RC_UNIT" || fail control systemctl-restart
    if inv=$(wait_new_invocation "$old"); then
      printf '%s\n' "$inv" > "$PRIV/inv-control"
      inv_sids "$inv" | head -1 > "$PRIV/sid-control"
      obs m3.control_same "$(same_in "$inv" "$PRIV/sid-1")"
      obs m3.control_sessions "$(inv_sids "$inv" | grep -c . || true)"
    else
      obs m3.control_same no-session
    fi
    obs m3.control_stop "$(stop_word "$old")"
    mark control done
  fi

  # ---- reboot：前提 (0)：サーバが動き、セッションがある。今の起動の単位を残し、要求の印を書いてから再起動
  enter reboot
  [ "$(unit_prop "$RC_UNIT" ActiveState)" = active ] || fail reboot rc-not-active-before-reboot
  unit_prop "$RC_UNIT" InvocationID > "$PRIV/inv-before-reboot"
  [ -s "$PRIV/sid-control" ] || cp "$PRIV/sid-1" "$PRIV/sid-control"
  sync
  mark reboot requested "$(boot_id)"
  obs m3.reboot_requested_utc "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  fault reboot-call
  systemctl reboot || fail reboot systemctl-reboot
  CUR=rebooting
  n=0; while :; do n=$((n + 1)); [ "$n" -gt "$LIMIT" ] && fail reboot not-rebooted; sleep "$POLL"; done
fi

# ---- after-boot：起動の印が変わった。再起動の時の止め方、起動の後の Remote Control の起動の単位の識別の集合
enter after-boot
[ "$(boot_id)" != "$REQ" ] || fail after-boot same-boot-id
if ! is_done after-boot; then
  be=$(boot_epoch); t0=$(awk '$1 == "reboot" && $2 == "requested" {print $3}' "$STATE" | tail -1)
  obs m3.boot_utc "$(date -u -d "@$be" +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || echo unknown)"
  obs m3.stop_to_boot_s "$(( be - t0 ))"                       # 前提 (0)：4 時間（14400 秒）以内
  obs m3.reboot_stop "$(stop_word "$(cat "$PRIV/inv-before-reboot")")"
  if inv=$(wait_new_invocation "$(cat "$PRIV/inv-before-reboot")"); then
    printf '%s\n' "$inv" > "$PRIV/inv-boot"
    obs m3.after_boot_session yes
    obs m3.boot_sessions "$(inv_sids "$inv" | grep -c . || true)"
    obs m3.boot_same "$(same_in "$inv" "$PRIV/sid-control")"           # 再起動の直前のセッション（対照の後の物）
    obs m3.boot_same_as_first "$(same_in "$inv" "$PRIV/sid-1")"
  else
    obs m3.after_boot_session no
  fi
  printf '%s %s\n' "$(unit_prop "$RC_UNIT" MainPID)" "$(unit_prop "$RC_UNIT" ExecMainStartTimestampMonotonic)" > "$PRIV/proc-boot"
  mark after-boot done
fi

# ---- settle：15 分の後も同じプロセスで、起動し直しが 0 回（(a) の成立の条件）
enter settle
if ! is_done settle; then
  n=0; while [ "$n" -lt "$SETTLE" ]; do n=$((n + 1)); sleep "$POLL"; done      # 観察の時間（機械の待ち）
  now_p="$(unit_prop "$RC_UNIT" MainPID) $(unit_prop "$RC_UNIT" ExecMainStartTimestampMonotonic)"
  obs m3.settle_active "$(unit_prop "$RC_UNIT" ActiveState)"
  obs m3.settle_same_process "$([ "$now_p" = "$(cat "$PRIV/proc-boot")" ] && echo yes || echo no)"
  obs m3.settle_restarts "$(unit_prop "$RC_UNIT" NRestarts)"
  mark settle done
fi
enter cleanup
cleanup
mark final done
