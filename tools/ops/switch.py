#!/usr/bin/env python3
"""v0.3.2（ai-research-harness #1）：切り替えの手順（docs/v0.1.md 4 節）の各段を、読むだけで確かめる。

    python3 -I tools/ops/switch.py [--work <作業の場所>] check

段ごとに「済み・まだ・人が確かめる」を出す。何も変えない（書く段の `envmark.py claim` は人が流す：その 73 の 1）。
  1・2 役割を閉じた・動いている会話が無い … このホストの中（印が別の環境を指す時は「このホストに無い〔前の環境の側ではない〕」と
        出し、前の環境の側は前のホストで流すよう行に書く：新しい側の「済み」を、前の環境を閉じたと取り違えないため）：Remote Control の橋（claude rc）・role.py の印・窓・作業の場所が合う
        claude の処理（role.py status と同じ読み）。定期の起動の無効と claude.ai の会話の一覧は「人が確かめる」
  3 最新の保全 … 非公開の置き先の最新の写しの日時と、その後の経過（読むだけ）
  4 印 … envmark の status と同じ読み（この環境が書いてよいか・別の環境か・世代）
終了の値：0（読めない段が在れば 1）。
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import subprocess
import sys
from typing import Any, Callable

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import role  # noqa: E402

SNAP = re.compile(r"(\d{8})T(\d{6})Z")


def latest_snapshot(run: Callable[..., Any]) -> str:
    p = run(["gh", "api", f"repos/{role.MARK_DEST}/contents/snapshots"], capture_output=True, text=True, timeout=30)
    if p.returncode != 0:
        raise role.Stop(f"保全の置き先を読めない（gh の終了 {p.returncode}）")
    names = sorted(x.get("name", "") for x in json.loads(p.stdout) if SNAP.fullmatch(x.get("name", "")))
    if not names:
        raise role.Stop("保全の写しが 1 つも無い")
    return names[-1]


def check(work: str, run: Callable[..., Any], tm: role.Tmux, ps: list[dict[str, Any]],
          now: _dt.datetime) -> tuple[list[tuple[str, str, str]], bool]:
    rows: list[tuple[str, str, str]] = []
    unread = False
    br = role.bridge(ps)
    wins = tm.windows()
    alive, broken = [], []
    for r in role.ROLES:
        try:
            lk = role.read_lock(work, r)
        except role.Stop:
            broken.append(r)
            continue
        if lk and role.alive(lk):
            alive.append(r)
    here = sorted({os.path.basename(p["cwd"])[len("session-"):] for p in ps
                   if os.path.dirname(p["cwd"]) == work and os.path.basename(p["cwd"]).startswith("session-")})
    busy = [f"橋（番号 {'・'.join(map(str, br))}）"] * bool(br) + [f"印の生きた役割 {'・'.join(alive)}"] * bool(alive) + \
        [f"窓 {'・'.join(sorted(wins))}"] * bool(wins) + [f"作業の場所が合う claude {'・'.join(here)}"] * bool(here)
    found = "・".join(busy + [f"読めない印 {'・'.join(broken)}"] * bool(broken)) or "橋・印・窓・claude の処理なし"
    try:                                                          # B 7487918602：どちらの側を読んだかを行で分かる形に
        side, side_text = role.writer_state(work, run)
    except role.Stop as e:
        side, side_text = "unread", str(e)
    if side == "other":                                           # 新しい側で流した：前の環境の役割は、このホストからは読めない
        rows.append(("1・2 このホストの役割を閉じた",
                     "このホストに無い（印の指す前の環境の側ではない）" if not busy and not broken else "まだ（このホストに在る）",
                     f"{found}。前の環境の側（{side_text}）は、前のホストで switch.py check を流して確かめる"))
    else:
        where = {"this": "このホスト＝印の指す環境", "none": "印が無い：どちらの側か読めない"}.get(side, "印を読めない：どちらの側か読めない")
        ok = "済み" if side == "this" else "このホストに無い（どちらの側か読めない）"   # C の #194 の軽微：語そのものに出す
        rows.append(("1・2 このホストの役割を閉じた", ok if not busy and not broken else "まだ", f"{found}（{where}）"))
    rows.append(("1 定期の起動（F・B）を無効にした", "人が確かめる", "claude.ai の側"))
    rows.append(("2 claude.ai の会話の一覧に動いている会話が無い", "人が確かめる", "このホストの外の会話は読めない"))
    try:
        snap = latest_snapshot(run)
        m = SNAP.fullmatch(snap)
        at = _dt.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S").replace(tzinfo=_dt.timezone.utc)
        hours = (now - at).total_seconds() / 3600
        if hours < 0:                                             # C の #187：未来の日時の名を「新しい」と読まない
            rows.append(("3 最新の保全", "まだ", f"snapshots/{snap} の日時が今より先（時計か名を確かめる）"))
        else:
            rows.append(("3 最新の保全", "済み" if hours < 24 else "まだ",
                         f"snapshots/{snap}（{hours:.1f} 時間前。24 時間を超えたら取り直す）"))
    except (role.Stop, ValueError, OSError) as e:
        rows.append(("3 最新の保全", "読めない", str(e)))
        unread = True
    if side == "unread":
        rows.append(("4 書いてよい環境の印", "読めない", side_text))
        unread = True
    else:
        rows.append(("4 書いてよい環境の印", {"this": "この環境", "other": "別の環境", "none": "印が無い"}[side], side_text))
    return rows, unread


def main(argv: list[str] | None = None, run: Callable[..., Any] = subprocess.run, out=sys.stdout, proc: str = "/proc",
         now: Callable[[], _dt.datetime] = lambda: _dt.datetime.now(_dt.timezone.utc)) -> int:
    ap = argparse.ArgumentParser(prog="switch.py")
    ap.add_argument("--work", default=os.path.join(os.path.expanduser("~"), "work"))
    ap.add_argument("--tmux-socket")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    a = ap.parse_args(argv)
    work = os.path.abspath(a.work)
    rows, unread = check(work, run, role.Tmux(run, a.tmux_socket), role.procs(proc), now())
    print("| 段 | 状態 | 中身 |", file=out)
    print("| --- | --- | --- |", file=out)
    for step, state, text in rows:
        print(f"| {step} | {state} | {text} |", file=out)
    print("== 書く段（envmark.py claim --from <前の名> --old-stopped）は、人が 1〜3 を確かめてから流す。この命令は何も変えていない",
          file=out)
    return 1 if unread else 0


if __name__ == "__main__":
    sys.exit(main())
