#!/usr/bin/env python3
"""v0.5「Memory と安全な移し」（ai-research-harness #1 G 7489020594・F 7489029389）：役割ごとの作業の紙の、雛形と確かめ。

    python3 -I tools/ops/memo.py template
    python3 -I tools/ops/memo.py [--work <作業の場所>] check <役割>
    python3 -I tools/ops/memo.py [--work <作業の場所>] moved <前の索引> [--memory <記憶の場所>]   （索引の削りの照らし）

作業の紙：<作業>/session-<x>/handover/now.md（このホストの中。GitHub には書かない。保全は写す：非公開の置き先、認証の形の門）。
会話にしか無い物（今の仕事・次の具体の 1 手・実験の状態・途中の考え）だけを書き、GitHub に在る物は番号で指す。書くのは役割。
check（読むだけ）：在るか・行の数（40 行を超えたら知らせるだけ）・4 つの見出し・最後の更新（待ちの記録・止めた印の時刻と並べる）・
認証の形の門（当たれば終了 1：保全の全体が止まるため、先に知らせる）・待ち・判定・承認・マージの行に確かめ先（#番号）が無い
（終了 1：古い紙の待ちを、GitHub を確かめずに使わないため。#1 B 7529187349）・頭の注の在り。数の使い方・いつ書き直すかは役割が決める。
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import roles as _roles  # noqa: E402
from preserve import MAX_FILE, gate_bytes, slug  # noqa: E402
from role import ROLES, LOCKDIR, TEAM  # noqa: E402

MAX_LINES = 40
HEADINGS = ("# 今の仕事", "# 次の具体の 1 手", "# 実験の状態", "# 途中の考え")
HEAD_NOTE = "> 待ち・判定・承認・マージの行は、書いた時の物。使う前に GitHub で確かめる（その行に Issue・PR の番号を書く）。"
WAIT_RE = __import__("re").compile(r"待ち|判定|承認|マージ")
REF_RE = __import__("re").compile(r"#\d+")
TEMPLATE = HEAD_NOTE + """

# 今の仕事
（Issue・PR の番号と、その中のどこか。GitHub に在る中身は写さない）

# 次の具体の 1 手
（どの Issue・PR で、何をするか。1〜3 行）

# 実験の状態
（流れている物・終わりの印・記録の場所。無ければ「無い」）

# 途中の考え
（GitHub にまだ書いていない物だけ。無ければ「無い」）
"""


def memo_path(work: str, role: str) -> str:
    return os.path.join(work, f"session-{role}", "handover", "now.md")


def _mtime(p: str) -> str | None:
    try:
        st = os.lstat(p)
    except OSError:
        return None
    return _dt.datetime.fromtimestamp(st.st_mtime, _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def check(work: str, role: str) -> tuple[list[tuple[str, str]], int]:
    p = memo_path(work, role)
    rows: list[tuple[str, str]] = []
    try:
        fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return [("作業の紙", "無い（memo.py template の雛形で、役割が書く）")], 0
    except OSError:
        return [("作業の紙", "読めない（リンクか）")], 1
    with os.fdopen(fd, "rb") as f:
        size = os.fstat(f.fileno()).st_size
        if size > MAX_FILE:                                       # E の #204 の軽微：保全と同じ上限。超えたら読まない
            return [("作業の紙", f"大きい（{size} バイト。保全は {MAX_FILE} バイトを超える物を写さない）")], 1
        data = f.read(MAX_FILE + 1)
    text = data.decode("utf-8", "replace")
    lines = text.splitlines()
    rows.append(("作業の紙", f"在る（{len(lines)} 行）" + (f"。{MAX_LINES} 行を超えている" if len(lines) > MAX_LINES else "")))
    missing = [h for h in HEADINGS if not any(ln.startswith(h) for ln in lines)]
    rows.append(("4 つの見出し（在る無しだけ。中身の質は役割が見る）",
                 "在る" if not missing else "無い物：" + "・".join(h[2:] for h in missing)))
    rows.append(("最後の更新", _mtime(p) or "読めない"))
    wl = os.path.join(work, ".arh-waits", f"{role}.json")
    try:
        with open(wl, encoding="utf-8") as f:
            since = json.load(f).get("since")
    except (OSError, ValueError, AttributeError):
        since = None
    rows.append(("今の待ちの記録の始め", since or "無い"))
    rows.append(("止めた印の時刻", _mtime(os.path.join(work, LOCKDIR, f"{role}.stopped.json")) or "無い"))
    rows.append(("頭の注（待ちの行は書いた時の物）", "在る" if any(ln.strip() == HEAD_NOTE for ln in lines[:3])
                 else "無い（memo.py template の 1 行目を足す）"))
    noref = [i + 1 for i, ln in enumerate(lines) if not ln.startswith("#") and not ln.startswith(">")
             and WAIT_RE.search(ln) and not REF_RE.search(ln)]
    rows.append(("待ち・判定・承認・マージの行の確かめ先（Issue・PR の番号）",
                 "全ての行に在る" if not noref else "無い行：" + "・".join(map(str, noref[:20])) +
                 "（その行に #番号 を書く。#1 B 7529187349）"))
    # 紙だけに在る待ち（その 96 の 2 の (c)、#1 G 7529331561・F の決め）：「待ち」の語の在る行の #番号 が、その役割の
    # 待ちの記録（waits.py の最初の待ちと足した待ち）の相手に 1 つも無ければ止める。紙には永続する情報と指しだけを置き、
    # 動く待ちは waits.py の記録に置く（立ち上がりで機械が最新の状態を出す）。番号だけで照らす（#243 と repo#243 は同じ）。
    import waits as _w                                           # 同じ場所の道具（waits が memo を読まないので、ここで読む）
    recs = ([] if (_r := _w.read(work, role)) is None else [_r]) + _w.read_more(work, role)
    known = {m for r_ in recs if not r_.get("broken") for t in r_.get("on", []) for m in re.findall(r"#(\d+)", t)}
    paper = [i + 1 for i, ln in enumerate(lines) if not ln.startswith(("#", ">")) and "待ち" in ln and REF_RE.search(ln)
             and not set(re.findall(r"#(\d+)", ln)) & known]
    rows.append(("紙だけに在る待ち（待ちの記録に無い #番号 の「待ち」の行）",
                 "無い" if not paper else "在る行：" + "・".join(map(str, paper[:20])) +
                 "（waits.py set … --add で記録に置き、紙は指しだけに）"))
    hits = gate_bytes([("now.md", data)])
    rows.append(("認証の形の門", "当たらない" if not hits else "当たる：" + "；".join(hits)))
    return rows, 1 if hits or noref or paper else 0


ENTRY = __import__("re").compile(r"^- \[[^\]]*\]\(([^)]+\.md)\)")


def moved(before: str, memdir: str) -> tuple[list[tuple[str, str]], int]:
    """索引の削りの照らし（#1 G 7527691127 の 3、F の決め）：前の索引に在って今の索引に無い行を、4 つに分ける：
    役割の一覧（*-role-memory-list.md）に**文字のまま**在る／索引に同じリンク先で残る（文を替えた）／ほかの記憶の
    ファイルに文字のまま在る／どこにも無い。あわせてリンク先のファイルが残っているか。読むだけ。
    どこにも無い行は「まとめた・外した行なら、#199 の表で名指す」（機械は意図を決めない）。"""
    with open(before, encoding="utf-8") as f:
        old = [l.rstrip("\n") for l in f if ENTRY.match(l)]
    with open(os.path.join(memdir, "MEMORY.md"), encoding="utf-8") as f:
        now = {l.rstrip("\n") for l in f}
    files = {}
    for n in sorted(os.listdir(memdir)):
        if n.endswith(".md") and n != "MEMORY.md" and not os.path.islink(os.path.join(memdir, n)):
            with open(os.path.join(memdir, n), encoding="utf-8") as f:
                files[n] = {l.rstrip("\n") for l in f}
    now_targets = {m.group(1) for m in map(ENTRY.match, now) if m}
    rows, missing = [], 0
    for l in old:
        if l in now:
            continue
        target = ENTRY.match(l).group(1)
        lists = [n for n, ls in files.items() if n.endswith("-role-memory-list.md") and l in ls]
        others = [n for n, ls in files.items() if not n.endswith("-role-memory-list.md") and l in ls]
        alive = os.path.isfile(os.path.join(memdir, target))
        if lists:
            state = "一覧に同じ文で在る（" + "・".join(lists) + "）"
        elif target in now_targets:
            state = "索引に残る（同じリンク先。文を替えた）"
        elif others:
            state = "ほかの記憶のファイルに同じ文で在る（" + "・".join(others) + "）"
        else:
            state = "どこにも同じ文で無い（まとめた・外した行なら、表で名指す）"
            missing += 1
        rows.append((target, state + ("" if alive else "。**リンク先のファイルが無い**")))
        missing += 0 if alive else 1
    return rows, (1 if missing else 0)


def main(argv: list[str] | None = None, out=sys.stdout) -> int:
    ap = argparse.ArgumentParser(prog="memo.py")
    ap.add_argument("--work", default=_roles.work_home())
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("template")
    c = sub.add_parser("check")
    c.add_argument("role")
    mv = sub.add_parser("moved", help="前の索引から外れた行が、役割の一覧に同じ文で在るか（読むだけ）")
    mv.add_argument("before", help="前の索引（MEMORY.md）のファイル。保全の写しの memory/MEMORY.md など")
    mv.add_argument("--memory", help="記憶の場所（既定：<ホーム>/.claude/projects/<作業の場所の名>/memory）")
    a = ap.parse_args(argv)
    if a.cmd == "template":
        out.write(TEMPLATE)
        return 0
    if a.cmd == "moved":
        memdir = a.memory or os.path.join(os.path.expanduser("~"), ".claude", "projects", slug(a.work), "memory")
        try:
            rows, code = moved(a.before, memdir)
        except OSError as e:
            print(f"=== MEMO STOP：読めない（{type(e).__name__}） ===", file=out)
            return 1
        print("| 外れた行のリンク先 | 状態 |", file=out)
        print("| --- | --- |", file=out)
        for k, v in rows:
            print(f"| {k} | {v} |", file=out)
        print(f"== 前の索引から外れた行：{len(rows)}。同じ文で一覧に無い・リンク先が無い物が在れば終了 1", file=out)
        return code
    if len(a.role) != 1 or a.role not in ROLES:
        print(f"=== MEMO STOP：役割は {TEAM.words()} の 1 文字 ===", file=out)
        return 1
    rows, code = check(os.path.abspath(a.work), a.role)
    print("| 項目 | 状態 |", file=out)
    print("| --- | --- |", file=out)
    for k, v in rows:
        print(f"| {k} | {v} |", file=out)
    return code


if __name__ == "__main__":
    sys.exit(main())
