r"""M5 の状態のファイル（bash の `declare -p` の出力）から、許した鍵の値を 1 つだけ、データとして読む。

設定・状態のファイルをコードとして実行しない（`source` しない）ため（5 回目に、区間 A の lib.sh を読み込んで自動の段が
落ちた：#23）。読むのは `declare -<印> 名="値"` の形の行だけで、値は bash の二重引用符の中の形（`\\` `\"` `\$` `` \` ``
の 4 つの逃がしだけ）として戻す。鍵ごとに値の形を決め、合わなければ何も出さずに終了 2。

使い方：python3 -I readvar.py <ファイル> <鍵>   （値を 1 行で出す）
"""
from __future__ import annotations

import re
import sys

# 許す鍵と値の形（場所は絶対のパスで、空白・引用符・$ などを含まない。ジョブの ID は arh/job.py の UNIT_RE の形）
PATH_RE = r"/[A-Za-z0-9._/@+-]*"
ALLOWED = {
    "TOOL": PATH_RE,
    "P": PATH_RE,
    "L": PATH_RE,
    "FXB": PATH_RE,
    "JR": r"arh-job-[a-z0-9][a-z0-9-]{0,40}-[0-9a-f]{12}",
    "p1": r"[A-Za-z]+ [A-Za-z]+ pid=(?:[0-9]+|other)",
    "RC_UNIT": r"arh-rc-[a-z0-9-]{1,40}\.service",       # M3 の確かめ（tools/m3/rc_auto.sh、#107）
    "AUTO_UNIT": r"arh-m3-auto(-r[0-9]{1,3})?\.service",          # 回ごとの名（#107。0.5 の回は名に回が無い）
}
LINE_RE = re.compile(r'^declare -[-a-zA-Z]* ([A-Za-z_][A-Za-z0-9_]*)="((?:[^"\\]|\\.)*)"$')
ESCAPES = {"\\": "\\", '"': '"', "$": "$", "`": "`"}


def unescape(v: str) -> str | None:
    out, i = [], 0
    while i < len(v):
        c = v[i]
        if c == "\\":
            if i + 1 >= len(v) or v[i + 1] not in ESCAPES:
                return None
            out.append(ESCAPES[v[i + 1]])
            i += 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


def read(path: str, key: str) -> str | None:
    if key not in ALLOWED:
        return None
    found = None
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                m = LINE_RE.match(line.rstrip("\n"))
                if not m or m.group(1) != key:
                    continue
                v = unescape(m.group(2))
                if v is None or not re.fullmatch(ALLOWED[key], v):
                    return None
                found = v                      # 同じ鍵が何回もあれば最後の物（declare -p を足していく形に合わせる）
    except (OSError, UnicodeDecodeError):
        return None
    return found


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("使い方：readvar.py <ファイル> <鍵>", file=sys.stderr)
        return 2
    v = read(argv[1], argv[2])
    if v is None:
        return 2
    print(v)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
