#!/bin/bash
# M3：再起動の後の Remote Control の自動の復帰の確かめ（#107）の自動の段。試験用のホストだけで、unit（arh-m3-auto.service）
# から root で動く。人の操作は準備（信頼の受け入れと開始の文）と回収の 2 回で、時刻の条件なし（要求仕様 R-OPS-6）。
# 各段は前の段の完了の印を見て進み、失敗はその段で止まって <WORK>/state に残る（M5 の tools/m5/auto.sh と同じ型）。
#
# 段：check → start-rc → control（systemctl restart で同じセッションが戻るか）→ reboot →（起動の後）after-boot
#     →（15 分の観察）settle → final
# 使い方：rc_auto.sh <WORK>。<WORK>/env（開始の文が書く。readvar.py の形）から RC_UNIT を読む。
# セッションの識別は <WORK> の中（root の 0700）にだけ置き、結果には「同じ・違う」だけを書く。
#
# 試験のための差し替え（既定は実機の物）：M5_BOOT_ID_FILE、M3_BOOT_EPOCH（起動の時刻）、M3_POLL（秒）、M3_LIMIT（待ちの見回りの上限の回数）、
# M3_SETTLE（起動の後に観察する見回りの回数。既定 450 × 2 秒 = 15 分）、M3_FAULT（試験だけ）
set -uo pipefail
WORK=${1:?WORK}
STATE="$WORK/state"; LOG="$WORK/log"; OBS="$WORK/obs.tsv"; PRIV="$WORK/private"
BOOT_ID_FILE=${M5_BOOT_ID_FILE:-}
POLL=${M3_POLL:-2}
LIMIT=${M3_LIMIT:-300}                         # 待ちの上限（既定 2 秒 × 300 = 10 分）
SETTLE=${M3_SETTLE:-450}
HERE=$(cd "$(dirname "$0")" && pwd)
# セッションの識別の形（Remote Control の出力の URL の中の物。準備の操作 1 の出力で確かめる：#107）
SID_RE='session_[A-Za-z0-9]{12,}'

now() { date -u +%s; }
log() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" >> "$LOG"; }
mark() { printf '%s %s %s %s\n' "$1" "$2" "$(now)" "${3:--}" >> "$STATE"; log "段 $1：$2 ${3:-}"; }
obs() { printf '%s\t%s\n' "$1" "$2" >> "$OBS"; }
is_done() { grep -q "^$1 done " "$STATE" 2>/dev/null; }
final() { grep -q '^final ' "$STATE" 2>/dev/null; }
boot_id() { if [ -n "$BOOT_ID_FILE" ]; then tr -d '\n' < "$BOOT_ID_FILE"; else awk '{print $22}' /proc/1/stat; fi; }
fault() { [ "${M3_FAULT:-}" = "$1" ] || return 0; : "$M3_FAULT_UNSET_FOR_TEST"; }
enter() { CUR=$1; fault "$1"; }
fail() { mark "$1" failed "$2"; mark final failed "$1"; exit 1; }

# Remote Control の unit の journal に出たセッションの識別の行の数と、最後の物。秒の単位の時刻で絞ると、同じ秒の前の行
# （前のセッション）を拾いうるので、「数が増えた」ことを印にして、増えた後の最後の行を読む
sids() { journalctl -u "$RC_UNIT" "$@" -o cat --no-pager 2>/dev/null | grep -oE "$SID_RE"; }
sid_count() { sids | grep -c . || true; }
# 数が before より増えるまで待ち、最後の識別を返す。上限で空
wait_new_sid() {
  local before=$1 n=0 c
  while [ "$n" -le "$LIMIT" ]; do
    c=$(sid_count); [ "$c" -gt "$before" ] && { sids | tail -1; return 0; }
    n=$((n + 1)); sleep "$POLL"
  done
  return 1
}
# 起動の後：この起動の時刻（PID 1 の開始の時刻。LXC でもコンテナの起動）より後の最初の識別を待つ
boot_epoch() {
  if [ -n "${M3_BOOT_EPOCH:-}" ]; then echo "$M3_BOOT_EPOCH"; return; fi
  echo $(( $(awk '/^btime /{print $2}' /proc/stat) + $(awk '{print $22}' /proc/1/stat) / $(getconf CLK_TCK) ))
}
wait_boot_sid() {
  local t n=0 s; t=$(boot_epoch)
  while [ "$n" -le "$LIMIT" ]; do
    s=$(sids --since "@$t" | head -1); [ -n "$s" ] && { printf '%s' "$s"; return 0; }
    n=$((n + 1)); sleep "$POLL"
  done
  return 1
}
unit_prop() { systemctl show -p "$2" --value "$1" 2>/dev/null | head -1; }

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
RC_UNIT=$(python3 -I "$HERE/../m5/readvar.py" "$WORK/env" RC_UNIT) || fail env env-read
BOOT_A=$(cat "$WORK/test-host.ok")
REQ=$(awk '$1 == "reboot" && $2 == "requested" {print $4}' "$STATE" | tail -1)

if [ -z "$REQ" ]; then
  [ "$(boot_id)" = "$BOOT_A" ] || fail check boot-changed-before-reboot
  is_done check || mark check done

  # ---- start-rc：Remote Control の unit を始め、セッションの識別が出る（印）
  enter start-rc
  if ! is_done start-rc; then
    b=$(sid_count); systemctl start "$RC_UNIT" || fail start-rc systemctl-start
    s1=$(wait_new_sid "$b") || fail start-rc no-session
    printf '%s\n' "$s1" > "$PRIV/sid-1"
    obs m3.start_pid_restarts "$(unit_prop "$RC_UNIT" NRestarts)"
    mark start-rc done
  fi

  # ---- control：同じ止め方（ExecStop で子に SIGINT）の systemctl restart で、同じセッションが戻るか（再起動と分ける対照）
  enter control
  if ! is_done control; then
    t=$(now); b=$(sid_count); systemctl restart "$RC_UNIT" || fail control systemctl-restart
    if s2=$(wait_new_sid "$b"); then
      printf '%s\n' "$s2" > "$PRIV/sid-control"
      obs m3.control_same "$([ "$s2" = "$(cat "$PRIV/sid-1")" ] && echo yes || echo no)"
    else
      obs m3.control_same no-session
    fi
    obs m3.control_stop "$(journalctl -u "$RC_UNIT" --since "@$t" -o cat --no-pager 2>/dev/null | grep -c '^ExecStop: 打ち切り yes' || true)"
    mark control done
  fi

  # ---- reboot：前提 (0)：サーバが動き、セッションがある（印）。要求の印を書いてから再起動
  enter reboot
  [ "$(unit_prop "$RC_UNIT" ActiveState)" = active ] || fail reboot rc-not-active-before-reboot
  sync
  mark reboot requested "$(boot_id)"
  obs m3.reboot_requested_utc "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  fault reboot-call
  systemctl reboot || fail reboot systemctl-reboot
  CUR=rebooting
  n=0; while :; do n=$((n + 1)); [ "$n" -gt "$LIMIT" ] && fail reboot not-rebooted; sleep "$POLL"; done
fi

# ---- after-boot：起動の印が変わった・Remote Control の unit が動き、セッションの識別が出る
enter after-boot
[ "$(boot_id)" != "$REQ" ] || fail after-boot same-boot-id
if ! is_done after-boot; then
  if s3=$(wait_boot_sid); then
    printf '%s\n' "$s3" > "$PRIV/sid-boot"
    obs m3.after_boot_session yes
    obs m3.boot_same "$([ "$s3" = "$(cat "$PRIV/sid-1")" ] && echo yes || echo no)"
    obs m3.boot_same_as_control "$([ -s "$PRIV/sid-control" ] && [ "$s3" = "$(cat "$PRIV/sid-control")" ] && echo yes || echo no)"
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
mark final done
