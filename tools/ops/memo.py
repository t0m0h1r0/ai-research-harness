#!/usr/bin/env python3
"""v0.5「Memory と安全な移し」（ai-research-harness #1 G 7489020594・F 7489029389）：役割ごとの作業の紙の、雛形と確かめ。

    python3 -I tools/ops/memo.py template
    python3 -I tools/ops/memo.py [--work <作業の場所>] check <a〜g>

作業の紙：<作業>/session-<x>/handover/now.md（このホストの中。GitHub には書かない。保全は写す：非公開の置き先、認証の形の門）。
会話にしか無い物（今の仕事・次の具体の 1 手・実験の状態・途中の考え）だけを書き、GitHub に在る物は番号で指す。書くのは役割。
check（読むだけ）：在るか・行の数（40 行を超えたら知らせるだけ）・4 つの見出し・最後の更新（待ちの記録・止めた印の時刻と並べる）・
認証の形の門（当たれば終了 1：保全の全体が止まるため、先に知らせる）。数の使い方・いつ書き直すかは役割が決める。
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from preserve import MAX_FILE, gate_bytes  # noqa: E402
from role import ROLES, LOCKDIR  # noqa: E402

MAX_LINES = 40
HEADINGS = ("# 今の仕事", "# 次の具体の 1 手", "# 実験の状態", "# 途中の考え")
TEMPLATE = """# 今の仕事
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
    hits = gate_bytes([("now.md", data)])
    rows.append(("認証の形の門", "当たらない" if not hits else "当たる：" + "；".join(hits)))
    return rows, 1 if hits else 0


def main(argv: list[str] | None = None, out=sys.stdout) -> int:
    ap = argparse.ArgumentParser(prog="memo.py")
    ap.add_argument("--work", default=os.path.join(os.path.expanduser("~"), "work"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("template")
    c = sub.add_parser("check")
    c.add_argument("role")
    a = ap.parse_args(argv)
    if a.cmd == "template":
        out.write(TEMPLATE)
        return 0
    if len(a.role) != 1 or a.role not in ROLES:
        print("=== MEMO STOP：役割は a〜g の 1 文字 ===", file=out)
        return 1
    rows, code = check(os.path.abspath(a.work), a.role)
    print("| 項目 | 状態 |", file=out)
    print("| --- | --- |", file=out)
    for k, v in rows:
        print(f"| {k} | {v} |", file=out)
    return code


if __name__ == "__main__":
    sys.exit(main())
