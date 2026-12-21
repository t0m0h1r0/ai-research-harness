#!/usr/bin/env python3
"""引用の照らし（#65 の ④、B 7930424436 の 1・G 7930394162 の 1 節 (6)+(2)）：下書きの中の「コメントの ID＋かぎ括弧の引用」が、
出所のコメントの本文にそのまま在るかを、投稿の前に機械で確かめる。台帳は作らない（原文が正本、この道具は照らすだけ）。

    python3 -I citecheck.py <下書きのファイル> [--repo owner/name …] [--src-dir D]

照らす引用（書き手が付けた形だけ。かぎ括弧の全てではない）：
    7909961038「期待される階数（31）」        ID の直後のかぎ括弧
    7909961038 の「…」・7909961038：「…」      ID と「の」か「：」の後のかぎ括弧
    「期待される階数（31）」（7909961038）     かぎ括弧の直後の括弧の中の ID だけ
  ID は 7 桁以上の数（GitHub のコメントの ID）。引用の中の「…」は省略の印：前後の部分が、その順に出所に在れば合。
  照らしは、字のまま／記法（** と `）と空白の違いを除いて、の 2 段。後者で合なら「記法を除いて合」と出す。
照らさない物：ID と離れたかぎ括弧（語の強調・言い換えと区別できない）。数だけを「照らさない引用」として出す（見落としの量を見せる）。

出所：--repo の各リポジトリで順に GitHub の API を引く（既定：t0m0h1r0/ccd-two-phase と t0m0h1r0/ai-research-harness）。
  --src-dir D：GitHub に届かない所（#201 の試す会話）で、D/<repo>_<番号>_<ID>.md の写しを原文にする（番号は問わない）。
終了の値：0 全て合（照らす引用が 0 も含む）／1 外れが在る・読めない。読み取りだけ。
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import subprocess
import sys
from typing import Callable

DEFAULT_REPOS = ("t0m0h1r0/ccd-two-phase", "t0m0h1r0/ai-research-harness")
CID = r"(?<![0-9A-Za-z#/])([0-9]{7,})(?![0-9A-Za-z])"
ATTACHED = re.compile(CID + r"[ \t]*(?:の|：|:)?[ \t]*「")
TRAILING = re.compile(r"」[ \t]*[（(]" + CID + r"[）)]")
FENCE = re.compile(r"^(```|~~~)")


class Bad(Exception):
    pass


def quote_at(line: str, start: int) -> tuple[str, int] | None:
    """line[start] が「の時、対の」までの中身と、」の位置。入れ子を数える。対が無ければ None。"""
    depth = 0
    for i in range(start, len(line)):
        if line[i] == "「":
            depth += 1
        elif line[i] == "」":
            depth -= 1
            if depth == 0:
                return line[start + 1:i], i
    return None


def opening_for(line: str, close: int) -> int | None:
    """line[close] が」の時、対の「の位置。"""
    depth = 0
    for i in range(close, -1, -1):
        if line[i] == "」":
            depth += 1
        elif line[i] == "「":
            depth -= 1
            if depth == 0:
                return i
    return None


def citations(text: str) -> tuple[list[tuple[int, str, str]], int]:
    """(行の番号, コメントの ID, 引用の中身) の並びと、照らさないかぎ括弧の数。コードの囲みの中は読まない。"""
    out, loose, fenced = [], 0, False
    for no, line in enumerate(text.splitlines(), 1):
        if FENCE.match(line.lstrip()):
            fenced = not fenced
            continue
        if fenced:
            continue
        used: set[int] = set()
        for m in ATTACHED.finditer(line):
            q = quote_at(line, m.end() - 1)
            if q:
                out.append((no, m.group(1), q[0]))
                used.add(m.end() - 1)
        for m in TRAILING.finditer(line):
            o = opening_for(line, m.start())
            if o is not None and o not in used:
                out.append((no, m.group(1), line[o + 1:m.start()]))
                used.add(o)
        depth = 0
        for i, ch in enumerate(line):           # 外側のかぎ括弧だけを数える
            if ch == "「":
                if depth == 0 and i not in used and quote_at(line, i):
                    loose += 1
                depth += 1
            elif ch == "」" and depth:
                depth -= 1
    return out, loose


def _plain(s: str) -> str:
    return re.sub(r"\s+", " ", s.replace("**", "").replace("`", "")).strip()


def found(quote: str, body: str) -> str | None:
    """"字のまま"・"記法を除いて" か、無ければ None。「…」の前後は、その順に在ればよい。"""
    for how, f in (("字のまま", lambda s: s), ("記法を除いて", _plain)):
        parts = [f(p) for p in re.split(r"…+|\.\.\.", quote)]
        parts = [p for p in parts if p]
        if not parts:
            return None
        b, at = f(body), 0
        for p in parts:
            k = b.find(p, at)
            if k < 0:
                break
            at = k + len(p)
        else:
            return how
    return None


def fetch_gh(repos: tuple[str, ...]) -> Callable[[str], str | None]:
    cache: dict[str, str | None] = {}

    def get(cid: str) -> str | None:
        if cid in cache:
            return cache[cid]
        for r in repos:
            p = subprocess.run(["gh", "api", f"repos/{r}/issues/comments/{cid}"], capture_output=True, text=True, timeout=60)
            if p.returncode == 0:
                try:
                    cache[cid] = json.loads(p.stdout).get("body") or ""
                except (json.JSONDecodeError, AttributeError) as e:
                    raise Bad(f"gh api の答えが読めない（{cid}）") from e
                return cache[cid]
            if "Not Found" not in p.stderr and "404" not in p.stderr:
                raise Bad(f"gh api が失敗した（{r} の {cid}）")
        cache[cid] = None
        return None
    return get


def fetch_dir(d: str) -> Callable[[str], str | None]:
    def get(cid: str) -> str | None:
        hits = [p for p in glob.glob(os.path.join(glob.escape(d), f"*_{cid}.md"))
                if re.fullmatch(r"[A-Za-z0-9._-]+_[0-9]+_" + cid + r"\.md", os.path.basename(p))]
        if len(hits) > 1:
            raise Bad(f"写しが複数在る（{cid}）")
        if not hits or os.path.islink(hits[0]) or not os.path.isfile(hits[0]):
            return None
        with open(hits[0], encoding="utf-8") as f:
            return f.read()
    return get


def check(text: str, get: Callable[[str], str | None]) -> tuple[list[str], int, int]:
    """(各引用の結果の行, 外れ・読めないの数, 照らさない引用の数)。"""
    cits, loose = citations(text)
    lines, bad = [], 0
    for no, cid, q in cits:
        short = q if len(q) <= 60 else q[:60] + "…"
        try:
            body = get(cid)
        except Bad as e:
            lines.append(f"- {no} 行：{cid}「{short}」：読めない：{e}")
            bad += 1
            continue
        if body is None:
            lines.append(f"- {no} 行：{cid}「{short}」：外れ：出所のコメントが無い")
            bad += 1
            continue
        how = found(q, body)
        if how is None:
            lines.append(f"- {no} 行：{cid}「{short}」：外れ：出所の本文にそのまま無い")
            bad += 1
        else:
            lines.append(f"- {no} 行：{cid}「{short}」：合（{how}）")
    return lines, bad, loose


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="引用の照らし（#65 の ④）")
    ap.add_argument("draft")
    ap.add_argument("--repo", action="append")
    ap.add_argument("--src-dir")
    a = ap.parse_args(argv)
    try:
        with open(a.draft, encoding="utf-8") as f:
            text = f.read()
    except (OSError, UnicodeDecodeError) as e:
        print(f"== 止めた：下書きが読めない：{e}", file=sys.stderr)
        return 1
    get = fetch_dir(a.src_dir) if a.src_dir else fetch_gh(tuple(a.repo or DEFAULT_REPOS))
    lines, bad, loose = check(text, get)
    for ln in lines:
        print(ln)
    print(f"== 照らした引用 {len(lines)}・外れと読めない {bad}・照らさない引用（ID と離れたかぎ括弧）{loose}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
