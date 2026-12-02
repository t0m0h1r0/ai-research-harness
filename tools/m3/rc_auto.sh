#!/bin/bash
# M3：再起動の後の Remote Control の自動の復帰の確かめ（#107）の自動の段。試験用のホストだけで、unit（arh-m3-auto.service）
# から root で動く。人の操作は準備（信頼の受け入れと開始の文）と回収の 2 回で、時刻の条件なし（要求仕様 R-OPS-6）。
# 各段は前の段の完了の印を見て進み、失敗はその段で止まって <WORK>/state に残る（M5 の tools/m5/auto.sh と同じ型）。
#
# 段：check → start-rc → control（同じ止め方の systemctl restart で同じセッションが戻るか）→ reboot →（起動の後）
#     after-boot → settle（15 分の観察）→ cleanup（Remote Control の unit を止めて無効にする）→ final
# 使い方：rc_auto.sh <WORK> [<回の名>]。<WORK>/env（rc_setup.sh が書く。readvar.py の形）から RC_UNIT・AUTO_UNIT を読む。
#
# 読み方（PR #110 の C・E の判定で直した）：
# - セッションの識別は、unit の**起動の単位（InvocationID）**に絞って読む（止まる側の古いプロセスの行を、新しいサーバの物と
#   読まない）。同じ・違うは、**観察の時間の終わり**（対照は固定の待ちの後、起動の後は settle の後）に新しい起動の単位の
#   識別の集合を読み直し、**前の起動の単位の識別の全て**と比べて決める（1 つを選ばない。2 回目の判定 C・E の重大 1）：
#   all（前の識別が全て戻った）・some（一部）・none（1 つも無い）・no-session（新しい単位に識別が無い）。数は「戻った数/前の数」。
# - 止め方の結果は、止めた起動の単位の ExecStop の行の語で読む：sent-exited（SIGINT を送り、待ちの内に終わった。正常）、
#   timeout（55 秒で打ち切り、systemd の SIGTERM・SIGKILL が行く）、no-child（送る子が無い）、no-line（行が無い）。
# - セッションの識別は <WORK>/private（root の 0700）にだけ置き、結果には「同じ・違う」と数だけを書く。
#
# 試験のための差し替え（既定は実機の物）：M5_BOOT_ID_FILE、M3_BOOT_EPOCH、M3_POLL（秒）、M3_LIMIT（待ちの見回りの
# 上限の回数）、M3_RESEARCH_LOCAL（/opt/arh-tool-local。研究のホストの運用の道具の置き場）、M3_HOST_MARK（/etc/arh-test-host）、M3_SETTLE（起動の後に観察する見回りの回数。既定 450 × 2 秒 = 15 分）、M3_CTRL_SETTLE（対照の後の
# 観察の回数。既定 150 × 2 秒 = 5 分）、M3_FAULT（試験だけ）
set -uo pipefail
WORK=${1:?WORK}
STATE="$WORK/state"; LOG="$WORK/log"; OBS="$WORK/obs.tsv"; PRIV="$WORK/private"
BOOT_ID_FILE=${M5_BOOT_ID_FILE:-}
POLL=${M3_POLL:-2}
LIMIT=${M3_LIMIT:-300}                         # 待ちの上限（既定 2 秒 × 300 = 10 分）
SETTLE=${M3_SETTLE:-450}
CTRL_SETTLE=${M3_CTRL_SETTLE:-150}
# env が読めない時の後片付けに使う名（rc_setup.sh の名。回の名が渡されれば回ごとの名。F の判断、#107）
RUN=${2:-}
if [[ "$RUN" =~ ^r[0-9]{1,3}$ ]]; then FIX_RC=arh-rc-test-$RUN.service; FIX_AUTO=arh-m3-auto-$RUN.service
else FIX_RC=arh-rc-test.service; FIX_AUTO=arh-m3-auto.service; fi
HERE=$(cd "$(dirname "$0")" && pwd)
# Remote Control の出力の URL の中の**環境の識別**（#107 の段 2：CLI 2.1.332 は起動の時にセッションの識別を出さず、
# `https://claude.ai/code?environment=env_…` だけを出す。F の判断〔案 1〕で、(b) を環境の識別で読む）。前の版のセッションの
# 識別（session_…）は数えない。観測の鍵の名（*_sessions・no-session）は前の版のまま（中身は環境の識別）
SID_RE='environment=env_[A-Za-z0-9]{12,}'       # URL の中の形に限る（C の PR #124 の軽微 1：env_ で始まるほかの語を数えない）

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
inv_sids() { inv_lines "$1" | grep -oE "$SID_RE" | cut -d= -f2 | sort -u; }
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
# 前の起動の単位の識別の全て（ファイル、1 行 1 つ）のうち、起動の単位 inv の集合にある数：「<語> <戻った数>/<前の数>」
cmp_sets() {
  local cur n k w; cur=$(inv_sids "$1")
  n=$(grep -c . "$2" 2>/dev/null || true); n=${n:-0}
  if [ -z "$cur" ] || [ "$n" -eq 0 ]; then printf 'no-session 0/%s' "$n"; return; fi
  k=$(printf '%s\n' "$cur" | grep -cxF -f "$2" || true); k=${k:-0}
  if [ "$k" -eq "$n" ]; then w=all; elif [ "$k" -gt 0 ]; then w=some; else w=none; fi
  printf '%s %s/%s' "$w" "$k" "$n"
}
# 観察の待ち（機械の待ち。人の時刻の条件ではない）
watch_wait() { local n=0; while [ "$n" -lt "$1" ]; do n=$((n + 1)); sleep "$POLL"; done; }
# 語と数を 2 つの観測に分けて残す
obs_cmp() { local r; r=$(cmp_sets "$2" "$3"); obs "$1" "${r%% *}"; obs "${1%_same*}_returned${1#*_same}" "${r#* }"; }

# 確かめの後に root の Remote Control の入口を残さない（C の重要 2）。自動の段の unit は無効にするだけ（自分を止めない）。
# どの終わり方でも通す（check・env の失敗では、rc_setup.sh の固定の名を使う。2 回目の判定 C・E の軽微）
cleanup() {
  is_done cleanup && return 0
  local rc=${RC_UNIT:-$FIX_RC} au=${AUTO_UNIT:-$FIX_AUTO} en
  systemctl disable --now "$rc" >/dev/null 2>&1 || true
  systemctl disable "$au" >/dev/null 2>&1 || true
  en=$(systemctl is-enabled "$rc" 2>/dev/null | head -1); [ -n "$en" ] || en=unknown   # disabled でも終了 1（C の軽微 1）
  obs m3.cleanup "$(unit_prop "$rc" ActiveState) $en"
  # 自動の試験の unit も無効になったことを残す（ユーザーの判断 2026-12-01：両方の unit。自分は動いているので is-enabled だけ）
  en=$(systemctl is-enabled "$au" 2>/dev/null | head -1); [ -n "$en" ] || en=unknown
  obs m3.cleanup_auto "$en"
  mark cleanup done
}
fail() { mark "$1" failed "$2"; cleanup; mark final failed "$1"; exit 1; }

CUR=start
on_exit() {
  local rc=$?
  trap - EXIT
  set +u
  final && return
  if [ "$CUR" = rebooting ] && [ "$(awk '$1 == "reboot" && $2 == "requested" {print $4}' "$STATE" | tail -1)" = "$(boot_id)" ]; then
    return
  fi
  mark "$CUR" failed "unexpected-exit=$rc"
  cleanup
  mark final failed unexpected-exit
}
on_signal() { trap - EXIT; log "停止の信号で終わる（段 $CUR。印は書かない）"; exit 143; }

mkdir -p "$WORK"; touch "$STATE" "$OBS"; install -d -m 700 "$PRIV"
final && { log "終わっている（何もしない）"; exit 0; }
trap on_exit EXIT
trap on_signal TERM INT HUP

enter check
[ -s "$WORK/test-host.ok" ] || fail check no-test-host-mark
# GPU の有無は使わない（ユーザーの指示その 35）。研究のホストの運用の道具の置き場があれば止める
RLOCAL=${M3_RESEARCH_LOCAL:-/opt/arh-tool-local}
if [ -e "$RLOCAL" ] || [ -L "$RLOCAL" ]; then fail check research-tooling; fi
MARK=${M3_HOST_MARK:-/etc/arh-test-host}
if [ ! -f "$MARK" ] || [ -L "$MARK" ]; then fail check no-test-host-mark-file; fi
RC_UNIT=$(python3 -I "$HERE/../m5/readvar.py" "$WORK/env" RC_UNIT) || RC_UNIT=""
AUTO_UNIT=$(python3 -I "$HERE/../m5/readvar.py" "$WORK/env" AUTO_UNIT) || AUTO_UNIT=""
if [ -z "$RC_UNIT" ] || [ -z "$AUTO_UNIT" ]; then RC_UNIT=""; AUTO_UNIT=""; fail env env-read; fi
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
    inv_sids "$inv" > "$PRIV/sids-start"
    obs m3.start_sessions "$(inv_sids "$inv" | grep -c . || true)"
    mark start-rc done
  fi

  # ---- control：同じ止め方の systemctl restart（止め方の側と再起動の側を分ける対照）
  enter control
  if ! is_done control; then
    old=$(cat "$PRIV/inv-start")
    systemctl restart "$RC_UNIT" || fail control systemctl-restart
    inv=$(wait_new_invocation "$old") || true
    if [ -n "$inv" ] && [ "$inv" != "$old" ]; then
      printf '%s\n' "$inv" > "$PRIV/inv-control"
      watch_wait "$CTRL_SETTLE"                                   # 固定の待ちの後に集合を読み直す
      inv_sids "$inv" > "$PRIV/sids-control"
      obs_cmp m3.control_same "$inv" "$PRIV/sids-start"
      obs m3.control_sessions "$(grep -c . "$PRIV/sids-control" || true)"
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
  inv_sids "$(cat "$PRIV/inv-before-reboot")" > "$PRIV/sids-before-reboot"     # 比べる相手：直前の起動の単位の識別の全て
  [ -s "$PRIV/sids-before-reboot" ] || fail reboot no-session-before-reboot   # 前提 (0) が欠ける
  obs m3.before_reboot_sessions "$(grep -c . "$PRIV/sids-before-reboot" || true)"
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
  old=$(cat "$PRIV/inv-before-reboot")
  if inv=$(wait_new_invocation "$old"); then obs m3.after_boot_session yes; else obs m3.after_boot_session no; fi
  if [ -n "$inv" ] && [ "$inv" != "$old" ]; then printf '%s\n' "$inv" > "$PRIV/inv-boot"; fi
  printf '%s %s\n' "$(unit_prop "$RC_UNIT" MainPID)" "$(unit_prop "$RC_UNIT" ExecMainStartTimestampMonotonic)" > "$PRIV/proc-boot"
  mark after-boot done
fi

# ---- settle：15 分の後も同じプロセスで、起動し直しが 0 回（(a) の成立の条件）
enter settle
if ! is_done settle; then
  watch_wait "$SETTLE"                                                          # 観察の時間（機械の待ち）
  # 同じ・違うは観察の終わりに、起動の後の起動の単位の集合の全体で決める（戻る行が後から出ても読む）
  if [ -s "$PRIV/inv-boot" ]; then
    ib=$(cat "$PRIV/inv-boot")
    obs m3.boot_sessions "$(inv_sids "$ib" | grep -c . || true)"
    obs_cmp m3.boot_same "$ib" "$PRIV/sids-before-reboot"                        # 再起動の直前の全て
    obs_cmp m3.boot_same_as_first "$ib" "$PRIV/sids-start"
  else
    obs m3.boot_same no-session
  fi
  now_p="$(unit_prop "$RC_UNIT" MainPID) $(unit_prop "$RC_UNIT" ExecMainStartTimestampMonotonic)"
  obs m3.settle_active "$(unit_prop "$RC_UNIT" ActiveState)"
  obs m3.settle_same_process "$([ "$now_p" = "$(cat "$PRIV/proc-boot")" ] && echo yes || echo no)"
  obs m3.settle_restarts "$(unit_prop "$RC_UNIT" NRestarts)"
  mark settle done
fi
enter cleanup
cleanup
mark final done
