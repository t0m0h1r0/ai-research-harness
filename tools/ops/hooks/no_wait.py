#!/usr/bin/env python3
"""前面の待ち・見張りを拒む PreToolUse の hook（Bash）。ユーザーの判断その 40 の 2（basilisk #145 の B 7352344405）。

止める形（前面で流す時だけ。`run_in_background` の時は何もしない）：
  1. 長い `sleep`（SLEEP_MAX 秒より長い、または長さが読めない）。
  2. 見張りの繰り返し：`while`・`until`、または `sleep` を含む `for` の繰り返しで、中に状態の確かめ（PROBE）がある物。
     通信の待ち直し（NET の命令の失敗で、回数の決まった `for` の中で短く待つ）は止めない。
  3. 追いかけ・見張りの命令：`watch`、`tail -f`、`gh run watch`、`gh pr checks --watch`、`inotifywait`、`timeout … tail -f`。
  4. **置き換えの防ぎ**：同じ会話で、状態の確かめ（PROBE）だけの命令を、WINDOW 秒の間に REPEAT 回より多く前面で流す。
     （`sleep` の代わりに、確かめの連打で待つ形。記録は会話ごとの小さいファイル）
止めない物：Monitor の呼び出し（背後で動き、知らせで読む正しい待ち方）、プログラムの中の待ち（スクリプトの中の sleep は
見えない・見ない）、短い sleep、背後での実行、
回数の決まった通信の待ち直し。止めた時は、代わりの正しい道を理由に書く。
入力が読めない時は、何もしない（止めない。この hook は安全の境界ではなく、誤った待ち方を減らす物）。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time

SLEEP_MAX = 30          # 秒。通信の待ち直しの短い待ち（数秒〜数十秒）は通す
REPEAT = 3              # 同じ会話で、確かめだけの命令をこれより多く
WINDOW = 600            # 秒の間に流すと止める
STATE_DIR = os.environ.get("ARH_NOWAIT_STATE", "/var/tmp/arh-nowait")

PROBE = re.compile(r"(\b(pgrep|pidof|ps\b|systemctl\s+(is-active|is-enabled|status|show)|kill\s+-0|"
                   r"gh\s+(run\s+(view|list)|pr\s+(view|checks|status)|api\b)|squeue|nvidia-smi|"
                   r"test\s+-[efsd]|stat\b|ls\b|cat\b|tail\b|head\b|wc\b|grep\b|curl\b)|\[\[?\s+-[efsd]\s)")
BOUNDED_FOR = re.compile(r"(^|[;&|(\s])for\s+\w+\s+in\s+(\d+\s+){1,8}\d+\s*;")   # for i in 1 2 3 4;（回数の決まった繰り返し）
NET = re.compile(r"\b(git\s+(push|fetch|pull|clone|ls-remote)|curl|wget|pip3?\s+install|npm\s+(install|ci)|"
                 r"apt(-get)?\s+(install|update)|gh\s+(pr\s+create|repo\s+clone))\b")    # gh api は確かめにも使うので数えない
FOLLOW = re.compile(r"(^|[;&|(]\s*|\btimeout\s+\S+\s+)(watch\s|tail\s+(-\S*f|--follow)|gh\s+run\s+watch\b|"
                    r"gh\s+pr\s+checks\b[^;&|]*--watch|inotifywait\b|journalctl\b[^;&|]*\s-f\b)")
SLEEP = re.compile(r"(?:^|[;&|(`\s])sleep\s+([^\s;&|)`]+)")
LOOP = re.compile(r"(^|[;&|(\s])(while|until)\s")
FOR_LOOP = re.compile(r"(^|[;&|(\s])for\s")

ALT = ("代わりに：長く掛かる命令は run_in_background で流し、終わりの知らせで結果を読む（待たない・見張らない）。"
       "通信の待ち直しは、回数を決めた短い待ち（for i in 1 2 3 4; do <命令> && break; sleep $((2**i)); done）か、"
       "道具の中の待ち直しで。待つ間は、次の独立の仕事をする。")


def _seconds(tok: str) -> float | None:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([smhd]?)", tok)
    if not m:
        return None
    return float(m.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)]


HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")
WHILE_READ = re.compile(r"\bwhile\s+(IFS=\S*\s+)?read\b")             # 流れの処理（見張りでない）
FOR_ITEMS = re.compile(r"(?:^|[;&|(\s])for\s+\w+\s+in\s+([^;]*);")


def strip_text(cmd: str) -> str:
    """判定の前に、ヒアドキュメントの本文と、引用符の中の文字列を取り除く（E の #142 の重要 1：ファイルを書く本文・
    ノートの文の中の while・sleep・cat の語で止めない）。取り除いた所は空の印にする。"""
    lines, out, end = cmd.split("\n"), [], None
    for line in lines:
        if end is not None:
            if line.strip() == end:
                end = None
            continue
        m = HEREDOC.search(line)
        out.append(line)
        if m:
            end = m.group(2)
    s = "\n".join(out)
    s = re.sub(r"'[^']*'", "''", s)                              # 単一の引用符の中（中で展開されない）
    # 二重の引用符の中：文は除くが、中の命令の置き換え $( … ) と ` … ` は残す（実行される。E の #142 の 2 回目：
    # until [ "$(grep …)" ]; do sleep の見張りを見逃した）
    s = re.sub(r'"(?:[^"\\]|\\.)*"',
               lambda m: '"' + " ".join(re.findall(r"\$\([^()]*\)|`[^`]*`", m.group(0))) + '"', s)
    return s


def _short_literal_for(cmd: str, sleeps: list) -> bool:
    """for が語の並び（9 つまで、生成の無い物）の上の繰り返しで、待ちの合計が SLEEP_MAX 以下か（1 回きりの確かめ）。"""
    m = FOR_ITEMS.search(cmd)
    if not m or re.search(r"[$`{*]|\bseq\b", m.group(1)):
        return False
    items = m.group(1).split()
    return 0 < len(items) <= 9 and all(x is not None for x in sleeps) and len(items) * sum(sleeps) <= SLEEP_MAX


LOOP_SEG = re.compile(r"(?:^|[;&|(\s])((while|until|for)\s.*?[;\n]\s*done\b)", re.S)   # done は ; か改行の後の語だけ


def _loop_reason(seg: str, kind: str) -> str | None:
    """1 つの繰り返し（for・while・until から done まで）の中だけを見る。通信の例外は、その中に通信の命令がある時だけ
    （E の #142 の 3 回目：繰り返しの後の git push で通っていた）。"""
    sleeps = [_seconds(t) for t in SLEEP.findall(seg)]
    net = bool(NET.search(seg))
    if kind == "while" and WHILE_READ.search(seg):
        return None                                   # 流れの処理（見張りでない）
    if kind in ("while", "until"):
        if re.search(r"\b(while|until)\s+(true|:|\[\s*1\s*\])", seg) and not net:
            return "終わりの無い繰り返し（while true など）を前面で流している"
        if sleeps and not net:          # 確かめの語に依らない（E の #142 の 2 回目）
            return "while・until と sleep の繰り返し（見張り）を前面で流している"
        return None
    # for
    if not sleeps or _short_literal_for(seg, sleeps):
        return None
    if net and BOUNDED_FOR.search(seg) and all(x is not None and x <= SLEEP_MAX or (x is None and t.startswith("$(("))
                                               for x, t in zip(sleeps, SLEEP.findall(seg))):
        return None                                   # 回数の決まった通信の待ち直し
    if PROBE.search(seg) and not net:
        return "状態の確かめを繰り返す見張り（for と sleep）を前面で流している"
    return None


def judge(cmd: str) -> str | None:
    """止める理由（無ければ None）。cmd は 1 回の Bash の命令の文字列。本文・引用符の中は見ない。
    繰り返しは 1 つずつ、その中だけで判定する。繰り返しの外の sleep は上限で判定する。"""
    cmd = strip_text(cmd)
    if FOLLOW.search(cmd):
        return "追いかけ・見張りの命令（watch・tail -f・gh run watch など）を前面で流している"
    exempt_sleeps = 0
    for m in LOOP_SEG.finditer(cmd):
        seg, kind = m.group(1), m.group(2)
        why = _loop_reason(seg, kind)
        if why:
            return why
        if kind == "for" and NET.search(seg) and BOUNDED_FOR.search(seg):
            exempt_sleeps += len([t for t in SLEEP.findall(seg) if _seconds(t) is None and t.startswith("$((")])
    sleeps = [_seconds(t) for t in SLEEP.findall(cmd)]
    unknown = [s for s in sleeps if s is None]
    if any(s is not None and s > SLEEP_MAX for s in sleeps) or len(unknown) > exempt_sleeps:
        return f"{SLEEP_MAX} 秒より長い（または長さの読めない）sleep を前面で流している"
    return None


def _is_probe_only(cmd: str) -> bool:
    """状態の確かめだけの短い命令か（連打の数え方の対象）。書き込み・実行の命令を含めば数えない。"""
    if not PROBE.search(cmd) or NET.search(cmd) and not re.search(r"\bgh\s+(run|pr)\s", cmd):
        return False
    return not re.search(r"(>|\b(rm|mv|cp|git\s+(commit|push|merge)|python3?|bash\s+\S+\.sh|make|pytest)\b)", cmd)


# 引用符の外の \x（そのまま）・単一の引用符・二重の引用符を、左から順に切り出す
QUOTED = re.compile(r"""(\\.|'[^']*'|"(?:[^"\\]|\\.)*")""", re.S)


def _key(cmd: str) -> str:
    """数え方の鍵（#320）：命令の**全部の字**の要約値。引用符の外の空白の並びだけを 1 つにそろえ、引用符の中は替えない。
    命令の字そのものは、状態の置き場に残さない。"""
    parts = QUOTED.split(cmd.strip())
    text = "".join(p if i % 2 else re.sub(r"\s+", " ", p) for i, p in enumerate(parts))
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def repeated(session: str, cmd: str, now: float, state_dir: str = STATE_DIR) -> str | None:
    """同じ会話で、同じ確かめだけの命令を WINDOW 秒の間に REPEAT 回より多く流したか（置き換えの防ぎ）。
    数える対象かは、本文・引用符の中を取り除いた字で決める。同じ命令かは、取り除く前の字で決める。"""
    if not session or not _is_probe_only(strip_text(cmd)):
        return None
    key = _key(cmd)
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", session)[:80]
    path = os.path.join(state_dir, safe + ".json")
    try:
        with open(path) as f:
            hist = [h for h in json.load(f) if now - h[0] <= WINDOW]
    except (OSError, ValueError):
        hist = []
    hist.append([now, key])
    try:
        os.makedirs(state_dir, mode=0o700, exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(hist[-50:], f)
        os.replace(tmp, path)
    except OSError:
        pass
    n = sum(1 for _, k in hist if k == key)
    if n > REPEAT:
        return f"同じ状態の確かめを {WINDOW // 60} 分の間に {n} 回、前面で流している（sleep の代わりの連打の見張り）"
    return None


MONITOR_KEYS = ("timeout_ms", "ws")      # Monitor の入力にだけある鍵（Bash の入力は timeout・run_in_background）
KEYLOG_MAX = 5                             # 会話ごとに、最初の何回の入力の鍵の名を書き留めるか（値は書かない）


def is_monitor(payload: dict) -> bool:
    """Monitor の呼び出しか（E の harness #65 7355242347：Monitor の until の待ちを止めていた。Monitor の命令は
    tool_name が Bash の形でこの hook に届く〔G が再現〕）。Monitor は背後で動き、出力の行を知らせで読む作りで、
    条件を待つ正しい道（基盤の案内）なので、止めない。"""
    ti = payload.get("tool_input") or {}
    return payload.get("tool_name") == "Monitor" or any(k in ti for k in MONITOR_KEYS)


def log_keys(payload: dict, state_dir: str = STATE_DIR) -> None:
    """入力の形の記録：会話ごとに最初の KEYLOG_MAX 回だけ、tool_name と tool_input の鍵の名（値は書かない）。
    Monitor と Bash の区別の鍵を、実際の入力で確かめるため（E の直し案の (1)）。書けなくても判定は変えない。"""
    session = str(payload.get("session_id") or "")
    if not session:
        return
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", session)[:80]
    path = os.path.join(state_dir, "keys-" + safe + ".json")
    try:
        with open(path) as f:
            rows = json.load(f)
    except (OSError, ValueError):
        rows = []
    if len(rows) >= KEYLOG_MAX:
        return
    rows.append({"tool_name": str(payload.get("tool_name")), "keys": sorted((payload.get("tool_input") or {}).keys())})
    try:
        os.makedirs(state_dir, mode=0o700, exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(rows, f)
        os.replace(tmp, path)
    except OSError:
        pass


def decide(payload: dict, now: float | None = None, state_dir: str = STATE_DIR) -> dict | None:
    """hook の出力（JSON）か None（何もしない）。"""
    log_keys(payload, state_dir)
    if payload.get("tool_name") not in ("Bash", "Monitor") or is_monitor(payload):
        return None
    ti = payload.get("tool_input") or {}
    cmd = ti.get("command")
    if not isinstance(cmd, str) or ti.get("run_in_background") is True:
        return None
    why = judge(cmd) or repeated(str(payload.get("session_id") or ""), cmd, now or time.time(), state_dir)
    if not why:
        return None
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": f"止めた（前面の待ち・見張り）：{why}。{ALT}"}}


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except (ValueError, OSError):
        return 0
    out = decide(payload)
    if out:
        print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
