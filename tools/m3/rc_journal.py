#!/usr/bin/env python3
"""M3 の確かめ（#107）の回収の補助。読み取りだけ。

- `rc_journal.py redact -- <名前>...`：標準の入力の各行から、端末の制御の文字を除き、URL・セッション等の識別・UUID・
  メール・IP・ホスト名・利用者名を置き換えて出す（rc_collect.sh の写しの全てに通す）。
- `rc_journal.py after <unit> <t0> [<t1>] -- <名前>...`：unit の journal を、時刻 t0（再起動の要求）から t1（後片付け。
  無ければ今）まで読み、**起動の単位ごと**に分けて出す（0.5 の回の C の軽微 3・F の 0.6 の指示：起動の後の全ての起動の単位）。
  systemd 自身の行（終了の状態・起動し直しの理由）は全て、サーバの出力の行は先頭 20 行と末尾 40 行を出す（画面の描き直しで
  行が多いため）。起動の単位の識別そのものは出さない（順の番号だけ）。journal に何も無ければ、その旨を出す。
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import datetime, timezone

HEAD, TAIL = 20, 40


def redactor(names: list[str]):
    names = sorted({x for x in names if len(x) >= 3}, key=len, reverse=True)

    def red(line: str) -> str:
        # 端末の OSC の並び（リンクの OSC 8 など。ESC ] … BEL か ESC \\ で終わる）を先に除く（E の #107 の r3 の軽微 3：
        # `]8;;` が写しに残った）。続けて CSI の並び
        s = re.sub(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)", "", line.rstrip("\n"))
        s = re.sub(r"\x1b\][^\x07\x1b]*$", "", s)          # 終わりの無い OSC は行末まで（C の PR #126 の軽微 1）
        s = re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]", "", s)
        s = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", s)
        s = re.sub(r"https?://\S+", "<URL>", s)
        s = re.sub(r"\b(session|env|cse|trig)_[A-Za-z0-9]{6,}", r"<\1-ID>", s)
        s = re.sub(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", "<UUID>", s)
        s = re.sub(r"\b[0-9a-f]{32}\b", "<ID>", s)                      # 起動の単位などの 128 ビットの識別
        s = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "<EMAIL>", s)
        s = re.sub(r"\b\d{1,3}(\.\d{1,3}){3}\b", "<IP>", s)
        for x in names:
            s = s.replace(x, "<NAME>")
        return s
    return red


def _iso(us: str) -> str:
    try:
        return datetime.fromtimestamp(int(us) / 1e6, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError):
        return "?"


def after(unit: str, t0: str, t1: str | None, red) -> int:
    argv = ["journalctl", "-a", "--no-pager", "-o", "json", "-u", unit, "--since", f"@{t0}"]
    if t1:
        argv += ["--until", f"@{t1}"]
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired):
        print("（journal を読めない）")
        return 0
    if p.returncode != 0:
        print(f"（journal を読めない：終了 {p.returncode}）")
        return 0
    groups: dict[str, list[dict]] = {}
    order: list[str] = []
    for raw in p.stdout.splitlines():
        try:
            e = json.loads(raw)
        except ValueError:
            continue
        key = e.get("_SYSTEMD_INVOCATION_ID") or e.get("INVOCATION_ID") or "-"
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(e)
    if not order:
        print("（この時刻の範囲の journal は残っていない）")
        return 0
    # 範囲が再起動の要求からなので、再起動で止まる前の単位も 1 つに数える（C の PR #118 の軽微 1）
    print(f"起動の単位の数：{sum(1 for k in order if k != '-')}（再起動で止まる前の単位を含む。起動し直しの回数とは読まない。"
          f"識別の無い行の組：{'あり' if '-' in groups else 'なし'}）")
    for n, key in enumerate(order, 1):
        es = groups[key]
        label = "識別の無い行" if key == "-" else f"起動の単位 {n}"
        print(f"=== M3 JOURNAL after-reboot {label} BEGIN（{_iso(es[0].get('__REALTIME_TIMESTAMP'))}〜"
              f"{_iso(es[-1].get('__REALTIME_TIMESTAMP'))}、{len(es)} 行。systemd の行は全て、ほかは先頭 {HEAD}・末尾 {TAIL} 行） ===")
        other = [i for i, e in enumerate(es) if e.get("SYSLOG_IDENTIFIER") != "systemd"]
        keep = set(other[:HEAD]) | set(other[-TAIL:]) if len(other) > HEAD + TAIL else set(other)
        skipped = False
        for i, e in enumerate(es):
            if e.get("SYSLOG_IDENTIFIER") == "systemd" or i in keep:
                if skipped:
                    print(f"…（サーバの出力の {len(other) - len(keep)} 行を省いた）…")
                    skipped = False
                msg = e.get("MESSAGE")
                if isinstance(msg, list):                     # journal が文字列にできない本文は数の並び
                    msg = bytes(x for x in msg if isinstance(x, int) and 0 <= x < 256).decode("utf-8", "replace")
                print(red(f"{_iso(e.get('__REALTIME_TIMESTAMP'))} {e.get('SYSLOG_IDENTIFIER', '?')}: {msg}"))
            else:
                skipped = True
        if skipped:
            print(f"…（サーバの出力の {len(other) - len(keep)} 行を省いた）…")
        print(f"=== M3 JOURNAL after-reboot {label} END ===")
    return 0


def main(argv: list[str]) -> int:
    if "--" in argv:
        i = argv.index("--")
        args, names = argv[:i], argv[i + 1:]
    else:
        args, names = argv, []
    red = redactor(names)
    if args[:1] == ["redact"]:
        for line in sys.stdin:
            print(red(line))
        return 0
    if args[:1] == ["after"] and len(args) in (3, 4) and re.fullmatch(r"[0-9]+", args[2]) and \
            (len(args) == 3 or re.fullmatch(r"[0-9]*", args[3])):
        return after(args[1], args[2], args[3] if len(args) == 4 and args[3] else None, red)
    print("使い方：rc_journal.py redact -- <名前>... ／ rc_journal.py after <unit> <t0> [<t1>] -- <名前>...", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
