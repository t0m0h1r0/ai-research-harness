#!/usr/bin/env python3
"""回の終わりの記録（Stop の hook。#315 の段 1＝空撃ち）。何も送らず、回を止めない。

働くのは、5 役の場所の `.arh-nudge` の中身が `record` の時だけ（無い・ほかの字は、何も読まずに終わる）。
回を終える役に「今すぐ始められる票」が在れば「送る筈だった」を、ほかの役の分は件数と分数（記録で初めて見た時から。下限）を、
場所の `nudge-record.jsonl` に 1 行で足す。書くのは役の字・票の番号・時刻だけ（題・本文・外の字は入れない）。
どの失敗も、何もせずに終わる（回の終わりを邪魔しない）。
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from session_start import in_team, role_of  # noqa: E402

TIMEOUT = 8                          # 秒。設定の hook の上限は 10 秒
SWITCH, LOG = ".arh-nudge", "nudge-record.jsonl"
PER_DAY, GAP_MIN = 3, 60             # 役ごとの 1 日の回数と、間の分。同じ票は 1 日 1 回
ID = re.compile(r"(?:ccd-two-phase|ai-research-harness)#[1-9][0-9]*")
ROLE = re.compile(r"[a-z]")
JST = _dt.timezone(_dt.timedelta(hours=9))


def mode(place: str) -> str:
    try:
        with open(os.path.join(place, SWITCH), encoding="utf-8") as f:
            word = f.read(32).strip()
    except (OSError, ValueError):
        return ""
    return word if word == "record" else ""


def ready_now(run) -> list[tuple[str, str]] | None:
    """[(役の字, 番号)]。読めなければ None（無い、とは読まない）。"""
    tool = os.path.join(os.environ.get("ARH_TOOL", "/opt/arh-tool"), "tools", "ops", "plan.py")
    try:
        p = run([sys.executable, "-I", tool, "--ready"], capture_output=True, text=True, timeout=TIMEOUT, stdin=subprocess.DEVNULL)
        rows = json.loads(p.stdout) if p.returncode == 0 else None
        if not isinstance(rows, list):
            return None
        return [(r["owner"], r["id"]) for r in rows if ROLE.fullmatch(str(r["owner"])) and ID.fullmatch(str(r["id"]))]
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
        return None


def history(path: str) -> list[dict] | None:
    """前の記録。無ければ []、在るのに読めなければ None。壊れた行は飛ばす。"""
    if not os.path.lexists(path):
        return []
    out = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for ln in f:
                try:
                    d = json.loads(ln)
                except ValueError:
                    continue
                if isinstance(d, dict) and isinstance(d.get("at"), (int, float)):
                    out.append(d)
    except OSError:
        return None
    return out


def seen_minutes(past: list[dict], item: str, now: float) -> int:
    """続けて見えている間の、初めの記録からの分数。"""
    first = now
    for d in reversed(past):
        if item not in (d.get("seen") or []):
            break
        first = d["at"]
    return int((now - first) // 60)


def would_send(past: list[dict], role: str, own: list[str], now: float) -> str | None:
    day = lambda at: _dt.datetime.fromtimestamp(at, JST).date()                                  # noqa: E731
    mine = [d for d in past if d.get("role") == role and d.get("would")]
    today = [d for d in mine if day(d["at"]) == day(now)]
    if len(today) >= PER_DAY or (mine and now - mine[-1]["at"] < GAP_MIN * 60):
        return None
    return next((i for i in own if i not in {d["would"] for d in today}), None)


def decide(d: object, run=subprocess.run, now: float | None = None) -> None:
    if not isinstance(d, dict) or d.get("stop_hook_active") is True or not isinstance(d.get("cwd"), str):
        return
    who, place = role_of(d["cwd"]), in_team(d["cwd"])
    if who is None or not place or not mode(place):
        return
    got = ready_now(run)
    path = os.path.join(place, LOG)
    past = history(path)
    if got is None or past is None:
        return
    role, now = who[0], time.time() if now is None else now
    busy = any(isinstance(t, dict) and t.get("status") == "running" for t in (d.get("background_tasks") or []))
    own = [] if busy else [i for o, i in got if o == role]                    # 背後の処理が在れば、待っている
    entry = dict(at=now, role=role, busy=busy, own=own, would=would_send(past, role, own, now),
                 others=[dict(role=o, id=i, min=seen_minutes(past, i, now)) for o, i in got if o != role],
                 seen=[i for _, i in got], usage="無し", ledger="無し")
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        os.write(fd, (json.dumps(entry, ensure_ascii=False) + "\n").encode())
    finally:
        os.close(fd)


def main() -> int:
    try:
        decide(json.load(sys.stdin))
    except Exception:                                    # noqa: BLE001  どんな異常でも、回の終わりを邪魔しない
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
