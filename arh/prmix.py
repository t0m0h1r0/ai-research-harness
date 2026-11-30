"""数える PR の構成（#67 の T2 の 3 節「仕事の中身の変化で参考に下げる」）。読み取りだけ。

期間のマージした PR を、リポジトリごとに 1 回の一覧で数え、件数・文書の PR の割合・変えた行数の中央値を出す。
**打ち切りを見落とさない**：`gh pr list` の既定は 30 件なので上限を明示し、返った件数が上限に達したら誤りにする
（期間を分けて数える。E の判定 PR #79 の Major 1）。PR の `files` は 100 件で切れうるので、100 件以上の PR は
「文書かどうか分からない」として別に数える（E の Minor 2）。本文・題名は読まない。

2 つの期間の比べ方（参考に下げるかどうか）：**施策の期間の仕事が軽い向きだけ**を見る（重い向きの変化は、
削減を小さく見せる側なので、効果を偽って主張する誤りにならない）。
  - 文書の PR の割合が大きい向き：Fisher の正確な検定（片側）。
  - 変えた行数が小さい向き：Mann-Whitney の順位の検定（片側、正規の近似、同順位の補正）。
  どちらかが p < 0.05 なら「参考」に下げる。固定の幅（割合 20 ポイント・中央値 1.25 倍）は、中身が同じでも
  件数が少ないと 47〜73% 当たったので使わない（E の判定 PR #79 の Minor 1）。
"""

from __future__ import annotations

import json
import math
import re
import statistics
import subprocess
from typing import Any, Callable

LIMIT = 1000
MIN_COUNT = 10      # 比べる期間ごとの件数の下限（これより少ないと、どちらの検定も何も言えず「下げない」になる）
FILES_CAP = 100
_SLUG = re.compile(r"^[\w.-]+/[\w.-]+$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class MixError(Exception):
    pass


def is_doc(paths: list[str]) -> bool:
    return bool(paths) and all(p.startswith("docs/") or p.endswith(".md") for p in paths)


def fetch(slug: str, since: str, until: str, run: Callable[..., Any] | None = None, timeout: int = 120) -> list[dict]:
    """1 つのリポジトリの、期間（UTC の日、両端を含む）にマージした PR の一覧。"""
    run = run or subprocess.run
    if not _SLUG.match(slug) or not (_DATE.match(since) and _DATE.match(until)):
        raise MixError("リポジトリは owner/name、日は YYYY-MM-DD")
    argv = ["gh", "pr", "list", "-R", slug, "--state", "merged", "--limit", str(LIMIT),
            "--search", f"merged:{since}..{until}", "--json", "number,additions,deletions,files"]
    try:
        p = run(argv, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise MixError(f"{slug} を読めない（{type(e).__name__}）") from None
    if p.returncode != 0:
        raise MixError(f"{slug} を読めない（gh の終了の状態 {p.returncode}）")
    try:
        rows = json.loads(p.stdout)
        out = [{"repo": slug, "number": int(r["number"]), "lines": int(r["additions"]) + int(r["deletions"]),
                "paths": [str(f["path"]) for f in r["files"]]} for r in rows]
    except (ValueError, KeyError, TypeError):
        raise MixError(f"{slug} の出力の形が違う") from None
    if len(out) >= LIMIT:
        raise MixError(f"{slug} の件数が上限（{LIMIT}）に達した：期間を分けて数える")
    return out


def summarize(prs: list[dict], exclude: set[str] = frozenset()) -> dict:
    """件数・文書の PR・文書かどうか分からない PR・行数の中央値。exclude は "owner/name#番号"（効率化の作業の PR）。"""
    rows = [p for p in prs if f"{p['repo']}#{p['number']}" not in exclude]
    unknown = [p for p in rows if len(p["paths"]) >= FILES_CAP]
    known = [p for p in rows if len(p["paths"]) < FILES_CAP]
    docs = sum(1 for p in known if is_doc(p["paths"]))
    lines = [p["lines"] for p in rows]
    return {"count": len(rows), "excluded": len(prs) - len(rows), "doc": docs, "kind_known": len(known),
            "kind_unknown": len(unknown), "doc_share": round(docs / len(known), 4) if known else None,
            "median_lines": statistics.median(lines) if lines else None, "lines": sorted(lines)}


def fisher_greater(a: int, b: int, c: int, d: int) -> float:
    """2×2 の表 [[a, b], [c, d]]（行 = 基準・施策、列 = 文書・ほか）の Fisher の正確な検定の片側の p：
    施策の期間の文書の割合が、基準より大きい向き（c が観測以上になる確率）。"""
    n1, n2, k = a + b, c + d, a + c

    def pmf(x):                     # 施策の行の文書の数が x
        return math.comb(n2, x) * math.comb(n1, k - x) / math.comb(n1 + n2, k)
    lo, hi = max(0, k - n1), min(k, n2)
    return min(1.0, sum(pmf(x) for x in range(max(c, lo), hi + 1)))


def mann_whitney_less(x: list[float], y: list[float]) -> float:
    """Mann-Whitney の U の検定の片側の p：y（施策）が x（基準）より小さい向き（正規の近似、同順位の補正、連続の補正）。"""
    n1, n2 = len(x), len(y)
    if n1 == 0 or n2 == 0:
        return 1.0
    allv = sorted((v, i) for i, v in enumerate(list(x) + list(y)))
    ranks = [0.0] * (n1 + n2)
    ties = 0.0
    i = 0
    while i < len(allv):
        j = i
        while j + 1 < len(allv) and allv[j + 1][0] == allv[i][0]:
            j += 1
        r = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[allv[k][1]] = r
        t = j - i + 1
        ties += t ** 3 - t
        i = j + 1
    u = sum(ranks[:n1]) - n1 * (n1 + 1) / 2
    n = n1 + n2
    var = n1 * n2 / 12 * ((n + 1) - ties / (n * (n - 1)))
    if var <= 0:
        return 1.0
    z = (u - n1 * n2 / 2 - 0.5) / math.sqrt(var)      # u は x の順位の和から：x が大きい（y が小さい）ほど大きい
    return min(1.0, 0.5 * math.erfc(z / math.sqrt(2)))


def compare(base: dict, trial: dict, alpha: float = 0.05) -> dict:
    """基準と施策の期間の構成を比べ、参考に下げるかを出す。**比べられない入力は誤りにする**（E の判定 PR #79 の
    Minor 1）：件数が MIN_COUNT より少ない（0 件でも p = 1 で「下げない」になっていた）、リポジトリの組が違う、
    期間が重なる・前後が逆。"""
    for name, d in (("基準", base), ("施策", trial)):
        if d["kind_known"] < MIN_COUNT:             # kind_known は count 以下なので、これで両方を見る
            raise MixError(f"{name}の期間の件数が少ない（{d['count']} 件、文書の別が分かる物 {d['kind_known']} 件。"
                           f"{MIN_COUNT} 件以上で比べる）")
    if sorted(base["repos"]) != sorted(trial["repos"]):
        raise MixError("基準と施策のリポジトリの組が違う")
    if not base["until"] < trial["since"]:
        raise MixError("期間が重なるか、基準が施策より後")
    p_doc = fisher_greater(base["doc"], base["kind_known"] - base["doc"], trial["doc"], trial["kind_known"] - trial["doc"])
    p_lines = mann_whitney_less(base["lines"], trial["lines"])
    why = ([f"施策の期間の文書の PR の割合が大きい（p = {p_doc:.3f}）"] if p_doc < alpha else []) + \
          ([f"施策の期間の変えた行数が小さい（p = {p_lines:.3f}）"] if p_lines < alpha else [])
    return {"p_doc": round(p_doc, 4), "p_lines": round(p_lines, 4), "downgrade": bool(why), "why": why}
