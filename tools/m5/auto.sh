#!/bin/bash
# M5 の自動の段（区間 A の後から区間 C まで）。試験用のホストだけで、systemd の unit（arh-m5-auto.service）から root で動く。
# 人に時刻の条件を負わせない（要求仕様 R-OPS-6）：各段は前の段の完了の印を見て進み、固定の時間の待機に依らない。
# 失敗はその段で止まり、<WORK>/auto/state に残る（その後、区間 C で束だけを作る）。再起動の後に同じ unit が続きから動く。
#
# 段：check → wait-a → stop-claude → kick-1..6 → pre-reboot → reboot →（起動の後）after-boot → section-c → final
# 使い方：auto.sh <WORK>（<WORK>/auto/env は区間 A4 が書く）
#
# 起動の印は PID 1（この系の systemd）の開始の時刻（/proc/1/stat の 22 番目）。/proc/sys/kernel/random/boot_id と
# /proc/stat の btime は、LXC のコンテナでは kernel（ホスト）の値で、コンテナの再起動で変わらない（M5 の 4 回目）。
#
# 試験のための差し替え（既定は実機の物）：M5_JOB_STATE、M5_FAULT（試験だけ）、M5_PROC（/proc）、M5_BOOT_ID_FILE（起動の印を読むファイル）、M5_KILL（kill）、M5_POLL（秒）、
# M5_LIMIT（各段の見回りの上限の回数）、M5_SECTION_C（区間 C のスクリプト）、
# M5_RESEARCH_LOCAL（/opt/arh-tool-local。研究のホストの運用の道具の置き場）
set -uo pipefail
WORK=${1:?WORK}
AUTO="$WORK/auto"; STATE="$AUTO/state"; LOG="$AUTO/log"; AOBS="$AUTO/obs.tsv"
PROC=${M5_PROC:-/proc}
BOOT_ID_FILE=${M5_BOOT_ID_FILE:-}
KILL=${M5_KILL:-kill}
POLL=${M5_POLL:-2}
LIMIT=${M5_LIMIT:-1800}                         # 見回りの上限（既定 2 秒 × 1800 = 1 時間）。超えたらその段で失敗
HERE=$(cd "$(dirname "$0")" && pwd)
SECTION_C=${M5_SECTION_C:-$HERE/section_c.sh}
JOB_STATE=${M5_JOB_STATE:-/var/lib/arh/basilisk-cupy}          # 役割の状態の根（ジョブの記録）
ROLES="a b c d e f g"

now() { date -u +%s; }
log() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" >> "$LOG"; }
mark() { printf '%s %s %s %s\n' "$1" "$2" "$(now)" "${3:--}" >> "$STATE"; log "段 $1：$2 ${3:-}"; }
obs() { printf '%s\t%s\n' "$1" "$2" >> "$AOBS"; }
is_done() { grep -q "^$1 done " "$STATE" 2>/dev/null; }
final() { grep -q '^final ' "$STATE" 2>/dev/null; }
boot_id() {                                   # 起動の印：PID 1 の開始の時刻（kernel の起動からの tick）
  if [ -n "$BOOT_ID_FILE" ]; then tr -d '\n' < "$BOOT_ID_FILE"; else awk '{print $22}' /proc/1/stat; fi
}

# 失敗：その段で止める。取り消せない操作（Claude Code を止める・判定・再起動）はもう行わず、区間 C で束だけを作る
fail() {
  mark "$1" failed "$2"
  run_c
  mark final failed "$1"
  exit 1
}

run_c() {
  if is_done section-c; then return 0; fi
  if bash "$SECTION_C" "$WORK" > "$AUTO/c.out" 2>&1; then mark section-c done; else mark section-c failed "exit=$?"; fi
}

# このホストの Claude Code のプロセス（Remote Control のサーバ・会話・その子の CLI）の pid。自分の祖先は除く
claude_pids() {
  python3 -I - "$PROC" "$$" <<'PY'
import os, sys
root, me = sys.argv[1], int(sys.argv[2])
def ancestors(p):
    out = set()
    while p > 1 and p not in out:
        out.add(p)
        try:
            with open(os.path.join(root, str(p), "stat")) as f:
                p = int(f.read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
    return out
skip = ancestors(me)
for d in os.listdir(root):
    if not d.isdigit() or int(d) in skip:
        continue
    try:
        with open(os.path.join(root, d, "cmdline"), "rb") as f:
            argv = [a.decode("utf-8", "replace") for a in f.read().split(b"\0") if a]
    except OSError:
        continue
    try:
        exe = os.readlink(os.path.join(root, d, "exe"))
    except OSError:
        exe = ""
    if not argv:
        continue
    a0 = os.path.basename(argv[0])
    if a0 in ("node", "bun") and len(argv) > 1:
        a0 = os.path.basename(argv[1])
    # 版ごとの本体（.../claude/versions/<版>）・遠隔の部品（~/.claude/remote/...）・npm の導入（node .../claude-code/cli.js）
    # argv[1] を見るのは node・bun で動かす形だけ（ほかの命令の引数のパスで止めない：PR #101 の E の軽微 1）
    js = argv[1] if len(argv) > 1 and os.path.basename(argv[0]) in ("node", "bun") else ""
    paths = (exe, argv[0], js)
    if a0.startswith("claude") or any("/claude/versions/" in x or "/.claude/" in x or "/claude-code/" in x for x in paths):
        print(d)
PY
}

# Claude Code のプロセスを止めて、0 になったことを確かめる（印：一覧が空）。止まらなければ KILL、上限で失敗
stop_claude() {
  local stage=$1 n=0 first="" p
  while :; do
    p=$(claude_pids) || fail "$stage" "process-scan"
    [ -z "$first" ] && first=$(printf '%s' "$p" | grep -c . || true)
    [ -z "$p" ] && break
    n=$((n + 1)); [ "$n" -gt "$LIMIT" ] && fail "$stage" "claude-left"
    if [ "$n" -le 15 ]; then $KILL -TERM $p 2>/dev/null || true; else $KILL -KILL $p 2>/dev/null || true; fi
    sleep "$POLL"
  done
  printf '%s' "$first"
}

# 役割の unit が全て止まっていて、待ちの job も無い（2 回続けて）
units_idle() {
  local r s ok=0 n=0
  while :; do
    s=ok
    [ -n "$(systemctl list-jobs --no-legend --plain 'arh-role@*' 2>/dev/null)" ] && s=busy
    for r in $ROLES; do
      case "$(systemctl show -p ActiveState --value "arh-role@$r.service" 2>/dev/null)" in
        inactive|failed) ;;
        *) s=busy ;;
      esac
    done
    if [ "$s" = ok ]; then ok=$((ok + 1)); [ "$ok" -ge 2 ] && return 0; else ok=0; fi
    n=$((n + 1)); [ "$n" -gt "$LIMIT" ] && return 1
    sleep "$POLL"
  done
}

# T-14 のジョブの状態（「状態 生存」）。役割 a の利用者で `arh job status` を流し、JSON をデータとして読む
job_state() {
  local ua ha
  ua=$(id -u arh-a 2>/dev/null) && ha=$(getent passwd arh-a | cut -d: -f6) || return 2
  runuser -u arh-a -- env -i PATH=/usr/local/bin:/usr/bin:/bin HOME="$ha" USER=arh-a LOGNAME=arh-a LANG=C.UTF-8 \
    XDG_RUNTIME_DIR="/run/user/$ua" python3 -I "$TOOL/arh/job.py" --state "$JOB_STATE" --role a status \
    | python3 -I -c "
import json, sys
try:
    j = {x.get('id'): x for x in json.load(sys.stdin)['jobs']}.get(sys.argv[1]) or {}   # arh job status は {"jobs": […]}
except (ValueError, AttributeError, TypeError, KeyError):
    sys.exit(2)
w = lambda v: str(v) if str(v) in ('running', 'ended', 'submitted', 'True', 'False', 'None') else 'other'
print('%s %s' % (w(j.get('status')), w(j.get('alive'))))" "$JR"
}
# 試験のための差し替え口：M5_FAULT が今の段の名なら、未定義の変数を読んで想定外の終わり方をする（既定は何もしない）
fault() { [ "${M5_FAULT:-}" = "$1" ] || return 0; : "$M5_FAULT_UNSET_FOR_TEST"; }
enter() { CUR=$1; fault "$1"; }

mkdir -p "$AUTO"; touch "$STATE" "$AOBS"
final && { log "終わっている（何もしない）"; exit 0; }
# 想定外の終わり方（set -u の未定義・ほかの誤りで fail を通らない）でも、止まった段と理由を残し、束を作る
# （R-OPS-6 の受け入れの条件 (5)。5 回目は kick-6 の後に印なしで落ちた）。止まった段は、今の段の変数 CUR で書く
# （最後に書いた行の段ではない：PR #104 の C の重要 2）。除くのは、試験用のホストの印の検査の前（何もしない）と、
# systemctl reboot が戻った後でまだ同じ起動の間（停止を待っている）。停止の信号（TERM・INT・HUP）は別に受け、印を書かずに
# 終わる（停止の途中で区間 C を流さない：C の重要 3）
CUR=start
on_exit() {
  local rc=$?
  trap - EXIT
  set +u
  final && return
  if [ "$CUR" = rebooting ] && [ "$(awk '$1 == "reboot" && $2 == "requested" {print $4}' "$STATE" | tail -1)" = "$(boot_id)" ]; then
    return                                                   # 再起動を待っている間（C の重要 1：起動の後は除かない）
  fi
  is_done check || grep -q '^check failed ' "$STATE" 2>/dev/null || return
  mark "$CUR" failed "unexpected-exit=$rc"
  run_c
  mark final failed unexpected-exit
}
on_signal() {
  trap - EXIT
  log "停止の信号で終わる（段 $CUR。印は書かない。次に動いたときに続きから）"
  exit 143
}
trap on_exit EXIT
trap on_signal TERM INT HUP

# ---- check：試験用のホストの印（区間 A1 の最初の検査が書いた物）。違えば何もしない
enter check
[ -s "$AUTO/test-host.ok" ] || { mark check failed "no-test-host-mark"; mark final failed check; exit 1; }
# GPU の有無は使わない（ユーザーの指示その 35）。研究のホストの運用の道具の置き場があれば止める
RLOCAL=${M5_RESEARCH_LOCAL:-/opt/arh-tool-local}
if [ -e "$RLOCAL" ] || [ -L "$RLOCAL" ]; then mark check failed "research-tooling"; mark final failed check; exit 1; fi
# 区間 A4 が書いた値（TOOL P L FXB JR）を、データとして読む（ファイルをコードとして実行しない：F の判断、
# 5 回目に区間 A の lib.sh を読み込んで落ちた）。許した鍵と値の形だけ（tools/m5/readvar.py）
rv() { python3 -I "$HERE/readvar.py" "$1" "$2"; }
TOOL=$(rv "$AUTO/env" TOOL) && P=$(rv "$AUTO/env" P) && L=$(rv "$AUTO/env" L) && FXB=$(rv "$AUTO/env" FXB) \
  && JR=$(rv "$AUTO/env" JR) || fail env "env-read"
BOOT_A=$(cat "$AUTO/test-host.ok")
REQ=$(awk '$1 == "reboot" && $2 == "requested" {print $4}' "$STATE" | tail -1)

if [ -z "$REQ" ]; then
  # 予定より前の再起動（4 回目の形）：試験用のホストの印は確かめたので、取り消せない操作はせず、区間 C で束だけを作る
  [ "$(boot_id)" = "$BOOT_A" ] || fail check "boot-changed-before-reboot"
  is_done check || mark check done

  # ---- wait-a：区間 A4 の bash が終わった（印のファイルがあり、その pid がもう無い）
  enter wait-a
  if ! is_done wait-a; then
    n=0
    until [ -s "$AUTO/a4.done" ] && ! [ -e "$PROC/$(cat "$AUTO/a4.done")" ]; do
      n=$((n + 1)); [ "$n" -gt "$LIMIT" ] && fail wait-a "a4-not-finished"; sleep "$POLL"
    done
    mark wait-a done
  fi

  # ---- stop-claude：このホストの Claude Code を止め、0 を確かめる（会話は自分を止めない。B の要件 3）
  enter stop-claude
  if ! is_done stop-claude; then
    c=$(stop_claude stop-claude) || exit 1; obs auto.claude_stopped "$c"
    mark stop-claude done "found=$c"
  fi

  # ---- kick-1..6：判定を同期で流し、報告と、役割の unit が全て止まったことを印に次へ（固定の間隔は置かない）
  for i in 1 2 3 4 5 6; do
    enter "kick-$i"
    is_done "kick-$i" && continue
    # 途中で止まった判定は流し直さない（2 回流すと区間 B の期待が変わる）
    grep -q "^kick-$i started " "$STATE" && fail "kick-$i" "interrupted-before"
    c=$(stop_claude "kick-$i") || exit 1; obs "b$i.claude_before" "$c"     # 判定の前に 0 を確かめる（R-DEP-8 で拒まれないように）
    mark "kick-$i" started
    rc=0
    systemd-run --wait --collect --quiet --unit="arh-m5-kick-$i" -p User=arh-orch \
      -p StandardOutput="file:$WORK/kick-$i.json" -p StandardError=journal \
      /usr/bin/python3 -I "$TOOL/bin/arh" dispatch --profile "$P" --local "$L" --no-lease --launcher systemd \
      --fixture-dir "$FXB" || rc=$?
    obs "b$i.dispatch_exit" "$rc"
    python3 -I -c "import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if isinstance(d, dict) else 1)" \
      "$WORK/kick-$i.json" 2>/dev/null || fail "kick-$i" "no-report"
    units_idle || fail "kick-$i" "units-not-idle"
    mark "kick-$i" done "dispatch_exit=$rc"
  done

  # ---- pre-reboot：T-14 のジョブが動いている（T-41 の前提を状態で確かめる）
  enter pre-reboot
  if ! is_done pre-reboot; then
    # 区間 A の state.env・lib.sh は読まない（コードとして実行しない）。ジョブの状態を、役割 a の利用者で道具に聞く
    j=$(job_state) || fail pre-reboot "job-state"
    obs auto.t14_before_reboot "$j"
    [ "$j" = "running True" ] || fail pre-reboot "t14-job-not-running"
    mark pre-reboot done
  fi

  # ---- reboot：要求の時刻と起動の ID を書いてから再起動する
  enter reboot
  sync
  mark reboot requested "$(boot_id)"
  obs auto.reboot_requested_utc "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  fault reboot-call
  systemctl reboot || fail reboot "systemctl-reboot"
  CUR=rebooting                       # ここから停止を待つ（想定外の終わり方の記録から除くのは、この後だけ：PR #104 の C の軽微 1）
  n=0; while :; do n=$((n + 1)); [ "$n" -gt "$LIMIT" ] && fail reboot "not-rebooted"; sleep "$POLL"; done
fi

# ---- after-boot：起動の ID が変わった・系の起動が終わった・役割 a の利用者の systemd を印に、区間 C を流す
enter after-boot
OLD=$(awk '$1 == "reboot" && $2 == "requested" {print $4}' "$STATE" | tail -1)
[ "$(boot_id)" != "$OLD" ] || fail after-boot "same-boot-id"
if ! is_done after-boot; then
  s=$(timeout 600 systemctl is-system-running --wait 2>/dev/null || true); obs auto.system_state "${s:-timeout}"   # 上限つき（E の軽微 5）
  UA=$(id -u arh-a 2>/dev/null) || fail after-boot "uid-a"
  n=0; um=timeout
  while [ "$n" -le "$LIMIT" ]; do
    [ "$(systemctl is-active "user@$UA.service" 2>/dev/null)" = active ] && { um=active; break; }
    n=$((n + 1)); sleep "$POLL"
  done
  obs auto.user_manager_wait "$um"                                # 来なくても区間 C は流す（T-40 で不一致として見える）
  mark after-boot done
fi
enter section-c
run_c
if is_done section-c; then mark final done; else mark final failed section-c; exit 1; fi
