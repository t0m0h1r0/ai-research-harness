#!/usr/bin/env python3
"""長い Markdown のノートの「節・定理・補題・仮定・表の行 → 行の範囲」を、その場で出す（#404）。読むだけ。何も保存しない。

    python3 -I tools/ops/sakuin.py <ファイル>           # 目次（見出しと、定理・補題・命題・系の段）
    python3 -I tools/ops/sakuin.py <ファイル> <探す語>  # 名に当たる項と、本文に当たる行を含む一番内側の項

出す字：行の範囲、字数（改行を含む）、名。語は字のとおりの部分一致。ただし「仮 6」「量 2」「出 5」「相 3」の形の語は、
「仮 1・6」「仮 5〜8」の中の番号にも当たる（番号はそのものだけ：「仮 1」は「仮 16」に当たらない）。
項の終わりは、同じ段か上の段の次の項の手前。段は、見出し 1〜6 ＞ 定理などの太字の段落 ＞ ほかの太字の段落 ＞ 表の 1 行。
"""

from __future__ import annotations

import re
import sys
from typing import Callable, NamedTuple

NAMED, BOLD, ROW = 7, 8, 9
HEADING = re.compile(r"(#{1,6})\s+(.*)")
LEAD = re.compile(r"\s*(?:>\s*)?((?:[-*+]|\d+\.)\s+)?\*\*(.+?)(?:\*\*|$)")
NAMED_LABEL = re.compile(r"(?:[0-9.]+\s+)?(?:定理|補題|命題|系|付け替え|数えの定理)")
SEPARATOR = re.compile(r"\|[\s:|-]+\|?\s*$")
REFERENCE = re.compile(r"【?(仮|量|出|相) ?([0-9]+)】?")
WIDTH = 70


class Item(NamedTuple):
    level: int
    start: int  # 1 から数える行
    end: int
    name: str


def _short(text: str) -> str:
    text = text.strip()
    return text if len(text) <= WIDTH else text[:WIDTH] + "…"


def _find(lines: list[str]) -> list[tuple[int, int, str]]:
    found, fenced = [], False
    for number, line in enumerate(lines, 1):
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if fenced:
            continue
        if m := HEADING.match(line):
            found.append((len(m[1]), number, m[2]))
        elif line.startswith("|"):
            header = number < len(lines) and SEPARATOR.match(lines[number])
            if not header and not SEPARATOR.match(line):
                cells = re.split(r"(?<!\\)\|", line.strip())[1:3]
                found.append((ROW, number, "| " + " | ".join(c.strip() for c in cells)))
        elif m := LEAD.match(line):
            named = not m[1] and NAMED_LABEL.match(m[2])
            found.append((NAMED if named else BOLD, number, m[2]))
    return found


def index(lines: list[str]) -> list[Item]:
    found = _find(lines)
    items = []
    for i, (level, start, name) in enumerate(found):
        end = start
        if level != ROW:
            end = next((s - 1 for lv, s, _ in found[i + 1:] if lv <= level), len(lines))
            while end > start and not lines[end - 1].strip():
                end -= 1
        items.append(Item(level, start, end, _short(name)))
    return items


def _matcher(word: str) -> Callable[[str], bool]:
    """番号の引き（仮・量・出・相）は、並べた形（仮 1・6）と幅（仮 9〜16）の中の番号も当てる。ほかは字のとおり。"""
    if not (ref := REFERENCE.fullmatch(word)):
        return lambda text: word in text
    kind, wanted = ref[1], int(ref[2])
    listed = re.compile(kind + r" ?([0-9]+(?:[・〜][0-9]+)*)")

    def hit(text: str) -> bool:
        for m in listed.finditer(text):
            for part in m[1].split("・"):
                ends = [int(n) for n in part.split("〜")]
                if ends[0] <= wanted <= ends[-1]:
                    return True
        return False

    return hit


def _row(lines: list[str], item: Item) -> str:
    size = sum(len(line) for line in lines[item.start - 1:item.end])
    return f"{item.start}-{item.end}\t{size}字\t{item.name}"


def report(lines: list[str], word: str | None = None) -> str:
    """lines は改行つき（splitlines(keepends=True) の形）。"""
    items = index(lines)
    if not word:
        return "\n".join("  " * (min(i.level, NAMED) - 1) + _row(lines, i) for i in items if i.level <= NAMED)
    hit = _matcher(word)
    named = [i for i in items if hit(i.name)]
    inside: dict[Item | None, list[int]] = {}
    for number, line in enumerate(lines, 1):
        if not hit(line):
            continue
        # 一番内側＝その行を含む項のうち、始まりが一番後
        owner = next((i for i in reversed(items) if i.start <= number <= i.end), None)
        if owner is None or owner not in named or number != owner.start:
            inside.setdefault(owner, []).append(number)
    out = []
    if named:
        out += ["名に当たる項："] + [_row(lines, i) for i in named]
    if inside:
        out.append("本文に当たる行（それを含む一番内側の項）：")
        for item, numbers in inside.items():
            head = _row(lines, item) if item else "（最初の項より前）"
            out.append(f"{head}\t当たる行 {','.join(map(str, numbers))}")
    return "\n".join(out) or "当たる項は無い"


def main(argv: list[str]) -> int:
    if len(argv) not in (1, 2):
        print("使い方：sakuin.py <ファイル> [探す語]", file=sys.stderr)
        return 2
    try:
        with open(argv[0], encoding="utf-8", newline="\n") as f:
            # 行の数え方は改行だけ（splitlines は U+2028 などでも切り、行番号がずれる）
            lines = f.readlines()
    except (OSError, UnicodeDecodeError) as e:
        print(f"読めない：{e}", file=sys.stderr)
        return 1
    print(report(lines, argv[1] if len(argv) == 2 else None))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
