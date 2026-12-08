#!/usr/bin/env python3
"""少ないコマンドでの復旧（ai-research-harness #1 B 7527953548 の R1、G 7528243384・7528415004、F 7528277904）の入口。
既に在る道具を呼んで並べるだけ（作り直さない）。この版は**読むだけの 2 つ**（B 7528305697：R0 と並行で先に進めてよい物）：

    python3 -I tools/ops/arh_env.py [--work <作業の場所>] [--opt <置き場>] status
    python3 -I tools/ops/arh_env.py [--work <作業の場所>] [--opt <置き場>] doctor

status：環境の印（envmark.py status）・役割の状態（role.py status）・push の前の門と pin（restore.py --check-gates）・
  待ちの記録（waits.py check）・最後の保全の書庫のファイルの時刻・再開の段の印（<作業>/.arh-resume/）を、段ごとに並べる。
  どれかが読めなくても、ほかは出す（読めない段は「読めない」）。終了 0（読めた）／1（読めない段が在る）。
doctor：前提の確かめ（読むだけ。何も直さない）。門と pin・共有の写しの版と変更・gh のログインの有無（値は出さない）・
  Claude Code の版・印の状態・各役割の作業の紙の在り（memo.py check）。外れた所ごとに「次に流す命令」を 1 行で出す。
  終了 0（全て通った）／1（外れが在る）。
書く物は無い（GitHub・印・作業の場所・設定のどれにも書かない）。
"""

from __future__ import annotations

import argparse
import glob
import os
import re
import subprocess
import sys
from typing import Any, Callable

HERE = os.path.dirname(os.path.abspath(__file__))
ROLES = "abcdefg"
RESUME_STEPS = ("old-triggers-off", "roster", "triggers", "notices", "first-work")   # 再開の段（G 7528415004 の 2）


def tool(name: str, *args: str) -> list[str]:
    return [sys.executable, "-I", os.path.join(HERE, name), *args]


def call(run: Callable[..., Any], argv: list[str], timeout: int = 120) -> tuple[int | None, str]:
    """道具を呼び、(終了の値, 出力) を返す。呼べない時は (None, 理由)。"""
    try:
        p = run(argv, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, type(e).__name__
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def last_archive(home: str) -> str:
    names = sorted(os.path.basename(p) for p in glob.glob(os.path.join(glob.escape(home), "arh-preserve-archive", "*.tar.gz")))
    return names[-1].split(".")[0] if names else "無い"


def resume_marks(work: str) -> str:
    d = os.path.join(work, ".arh-resume")
    done = [s for s in RESUME_STEPS if os.path.isfile(os.path.join(d, s))]
    return f"{len(done)}/{len(RESUME_STEPS)}（済み：{'・'.join(done) or '無い'}）"


def status(a: argparse.Namespace, run: Callable[..., Any], out, home: str) -> int:
    w = ["--work", a.work]
    rows = [("環境の印", tool("envmark.py", *w, "status"), {0, 2, 3, 4}),
            ("役割の状態", tool("role.py", *w, "status"), {0}),
            ("push の前の門と pin", tool("restore.py", *w, "--opt", a.opt, "--check-gates"), {0, 1}),
            ("待ちの記録", tool("waits.py", *w, "check"), {0, 1})]
    unread = 0
    for name, argv, readable in rows:
        code, text = call(run, argv)
        ok = code is not None and code in readable
        unread += not ok
        print(f"== {name}（終了 {code if code is not None else '呼べない'}）" + ("" if ok else "：読めない"), file=out)
        for line in text.strip().splitlines()[-12:]:
            print("   " + line, file=out)
    print(f"== 最後の保全の書庫のファイル：{last_archive(home)}", file=out)
    print(f"== 再開の段の印：{resume_marks(a.work)}", file=out)
    return 1 if unread else 0


def doctor(a: argparse.Namespace, run: Callable[..., Any], out, home: str) -> int:
    rows: list[tuple[str, bool, str, str]] = []                 # (項目, 通った, 読んだ物, 次に流す命令)
    code, _ = call(run, tool("restore.py", "--work", a.work, "--opt", a.opt, "--check-gates"))
    rows.append(("push の前の門と pin（全てのクローン）", code == 0, f"終了 {code}",
                 f"python3 -I {HERE}/restore.py --work {a.work} --check-gates（門の無いクローンは、その持ち主が門を置く）"))
    tool_dir = os.path.join(a.opt, "arh-tool")
    c1, head = call(run, ["git", "--no-optional-locks", "-C", tool_dir, "rev-parse", "HEAD"])
    try:
        with open(os.path.join(a.opt, "arh-tool-local", "pin"), encoding="utf-8") as f:
            pin = f.read().strip()
    except OSError:
        pin = ""
    same = c1 == 0 and re.fullmatch(r"[0-9a-f]{40}", head.strip() or "") is not None and head.strip() == pin
    rows.append(("共有の写しの版 ＝ pin", same, f"写し {head.strip()[:7] or '読めない'}・pin {pin[:7] or '読めない'}",
                 "共有の写しと pin を一緒に替える承認済みの文（#231 の型）を B に聞く"))
    c2, dirty = call(run, ["git", "--no-optional-locks", "-C", tool_dir, "status", "--porcelain"])   # 共有の写しの index を書かない
    rows.append(("共有の写しに手の変更が無い", c2 == 0 and not dirty.strip(), "無い" if c2 == 0 and not dirty.strip() else "在る・読めない",
                 "共有の写しを手で替えない。替わっていたら B に 1 行"))
    c3, _ = call(run, ["gh", "auth", "status"])
    rows.append(("gh のログイン", c3 == 0, "済み" if c3 == 0 else "無い・読めない（値は出さない）",
                 "gh auth login --hostname github.com --git-protocol https --web（端末で。人の操作）"))
    c4, ver = call(run, ["claude", "--version"])
    rows.append(("Claude Code", c4 == 0, (ver.strip().splitlines() or ["読めない"])[0][:40] if c4 == 0 else "読めない",
                 "bootstrap.sh の段 2（版を固定した入れ方）"))
    c5, mark = call(run, tool("envmark.py", "--work", a.work, "status"))
    rows.append(("環境の印", c5 == 0, {0: "この環境が書いてよい", 2: "別の環境を指す", 3: "印が無い", 4: "この環境が手放した"}.get(
        c5 if c5 is not None else -1, "読めない"), f"python3 -I {HERE}/envmark.py --work {a.work} status（別の環境を指す時は、"
                                                  "その環境が止まった事を人が確かめてから claim）"))
    for r in ROLES:
        c6, _ = call(run, tool("memo.py", "--work", a.work, "check", r))
        rows.append((f"作業の紙（{r.upper()}）", c6 == 0, f"終了 {c6}", f"役割 {r.upper()} が作業の紙を書く（memo.py template）"))
    print("| 項目 | 結果 | 読んだ物 |", file=out)
    print("| --- | --- | --- |", file=out)
    for name, ok, seen, _ in rows:
        print(f"| {name} | {'通った' if ok else '外れ'} | {seen} |", file=out)
    bad = [(n, nxt) for n, ok, _, nxt in rows if not ok]
    for n, nxt in bad:
        print(f"== 次に流す命令（{n}）：{nxt}", file=out)
    print(f"== 外れ：{len(bad)}", file=out)
    return 1 if bad else 0


def main(argv: list[str] | None = None, run: Callable[..., Any] = subprocess.run, out=sys.stdout,
         home: str | None = None) -> int:
    ap = argparse.ArgumentParser(prog="arh_env.py")
    ap.add_argument("--work", default=os.path.join(os.path.expanduser("~"), "work"))
    ap.add_argument("--opt", default="/opt")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="環境の状態を段ごとに並べる（読むだけ）")
    sub.add_parser("doctor", help="前提の確かめと、外れた所の次の命令（読むだけ）")
    a = ap.parse_args(argv)
    a.work, a.opt = os.path.abspath(a.work), os.path.abspath(a.opt)
    home = home or os.path.expanduser("~")
    return status(a, run, out, home) if a.cmd == "status" else doctor(a, run, out, home)


if __name__ == "__main__":
    sys.exit(main())
