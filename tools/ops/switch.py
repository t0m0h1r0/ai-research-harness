#!/usr/bin/env python3
"""v0.3.2（ai-research-harness #1）：切り替えの手順（docs/v0.1.md 4 節）の各段を、読むだけで確かめる。

    python3 -I tools/ops/switch.py [--work <作業の場所>] check

段ごとに「済み・まだ・人が確かめる」を出す。何も変えない（書く段の `envmark.py claim` は人が流す：その 73 の 1）。
  1・2 役割を閉じた・動いている会話が無い … このホストの中（印が別の環境を指す時は「このホストに無い〔前の環境の側ではない〕」と
        出し、前の環境の側は前のホストで流すよう行に書く：新しい側の「済み」を、前の環境を閉じたと取り違えないため）：Remote Control の橋（claude rc）・role.py の印・窓・作業の場所が合う
        claude の処理（role.py status と同じ読み）。定期の起動の無効と claude.ai の会話の一覧は「人が確かめる」
  3 最新の保全 … 非公開の置き先の最新の写しの日時と、その後の経過（読むだけ）
  4 印 … envmark の status と同じ読み（この環境が書いてよいか・別の環境か・世代）
  v0.5 の前の確かめ（B 7488418223 の 2。読むだけで足せる物だけ）：
  5 成果の取りこぼし … 作業の場所の下のクローン（<作業>/<名>・<作業>/session-<x>/<名>）から見つけた各リポジトリの、全ての
        作業木（git worktree list。作業の場所の外の物も）の手の変更と、全ての枝の「push していない」「上流なし」
        （for-each-ref の upstream:track）。全て 0 なら「済み」。行に見た範囲（リポジトリ・作業木の数）を書く。git は
        --no-optional-locks で読む（index を書き直さない・ロックを取らない：ほかの役割のクローンを書き換えない）
  6・7・8 … 役割の待ちに載っていない計算・役割の外の後ろの処理・その写しで予備の側の復元の空流しが通る事は「人が確かめる」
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


def clones(work: str) -> list[str]:
    """作業の場所の下の git の場所（2 段まで）：<作業>/<名> と <作業>/session-<x>/<名>。"""
    out = []
    for top in sorted(os.listdir(work)) if os.path.isdir(work) else []:
        p = os.path.join(work, top)
        if os.path.exists(os.path.join(p, ".git")):                 # .git がファイル（git worktree の作業木）も数える
            out.append(p)
        elif top.startswith("session-") and os.path.isdir(p) and not os.path.islink(p):
            out += [os.path.join(p, n) for n in sorted(os.listdir(p)) if os.path.exists(os.path.join(p, n, ".git"))]
    return out


def _git(run: Callable[..., Any], *args: str) -> Any:
    # C・E の #198：status は既定で .git/index を書き直し index.lock を取る（ほかの役割のクローンを書き換えない）
    return run(["git", "--no-optional-locks", *args], capture_output=True, text=True, timeout=60)


def unsaved(work: str, run: Callable[..., Any]) -> tuple[list[str], bool, str]:
    """各リポジトリの取りこぼし（読むだけ）：全ての作業木（git worktree。作業の場所の外の物も）の手の変更と、全ての枝の
    「push していない」「上流なし」。(取りこぼしの行、読めない物が在ったか、数えた範囲の文)。"""
    lines, bad, n_repo, n_wt = [], False, 0, 0
    seen: set[str] = set()
    for c in clones(work):
        wl = _git(run, "-C", c, "worktree", "list", "--porcelain")
        if wl.returncode != 0:
            lines.append(f"{os.path.relpath(c, work)}：読めない")
            bad = True
            continue
        trees = [ln[len("worktree "):] for ln in wl.stdout.splitlines() if ln.startswith("worktree ")]
        top = os.path.realpath(trees[0]) if trees else os.path.realpath(c)
        if top in seen:                                           # 同じリポジトリ（作業木から見つけた物）は 1 回
            continue
        seen.add(top)
        n_repo += 1
        name = os.path.relpath(trees[0], work) if trees and trees[0].startswith(work) else os.path.relpath(c, work)
        dirty = []
        for tdir in trees:
            n_wt += 1
            st = _git(run, "-C", tdir, "status", "--porcelain")
            if st.returncode != 0:
                dirty.append(f"{os.path.basename(tdir)}（読めない）")
                bad = True
            elif any(x.strip() for x in st.stdout.splitlines()):
                dirty.append(os.path.relpath(tdir, work) if tdir.startswith(work) else tdir)
        br = _git(run, "-C", c, "for-each-ref", "--format=%(refname:short)\t%(upstream)\t%(upstream:track)", "refs/heads")
        if br.returncode != 0:
            lines.append(f"{name}：枝を読めない")
            bad = True
            continue
        ahead, noup, gone = [], [], []
        for ln in br.stdout.splitlines():
            b, up, track = (ln.split("\t") + ["", ""])[:3]
            if not up:
                noup.append(b)
            elif "gone" in track:                                 # C の #198 の軽微：上流が消えた枝（押した先が無い）
                gone.append(b)
            elif "ahead" in track:
                ahead.append(b)
        parts = ([f"手の変更の在る作業木 {len(dirty)}（{'・'.join(dirty[:5])}{' ほか' if len(dirty) > 5 else ''}）"] if dirty else []) + \
            ([f"push していない枝 {len(ahead)}（{'・'.join(ahead[:5])}{' ほか' if len(ahead) > 5 else ''}）"] if ahead else []) + \
            ([f"上流なしの枝 {len(noup)}（{'・'.join(noup[:5])}{' ほか' if len(noup) > 5 else ''}）"] if noup else []) + \
            ([f"上流が消えた枝 {len(gone)}（{'・'.join(gone[:5])}{' ほか' if len(gone) > 5 else ''}）"] if gone else [])
        if parts:
            lines.append(f"{name}：{'・'.join(parts)}")
    return lines, bad, f"リポジトリ {n_repo} 個・作業木 {n_wt} 個（作業の場所の外の作業木を含む）・全ての枝"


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
    left, bad, span = unsaved(work, run)
    rows.append(("5 成果の取りこぼし（手の変更・push していない commit）", "読めない" if bad else "まだ" if left else "済み",
                 ("；".join(left) + f"（見た範囲：{span}）") if left else f"{span}、全て 0"))
    unread = unread or bad
    rows.append(("6 役割の待ちに載っていない計算（包みを通さずに流した物）が無い", "人が確かめる", "待ちの記録と終わりの印に無い物は読めない"))
    rows.append(("7 役割の外の後ろの処理が無い", "人が確かめる", "このホストの処理の一覧で"))
    rows.append(("8 最新の写しで、予備の側の復元の空流しが通る", "人が確かめる",
                 "予備の側で restore.py --dry-run（書庫か置き先の最新の写し）"))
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
    print("== 書く段（envmark.py claim --from <前の名> --old-stopped）は、人が 1〜3 と 5〜8 を確かめてから流す。この命令は何も変えていない",
          file=out)
    return 1 if unread else 0


if __name__ == "__main__":
    sys.exit(main())
