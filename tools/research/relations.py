#!/usr/bin/env python3
"""既知の関係の登録簿と、確かめの台本の道具の行での表明（#65 の ②、B 7930424436 の 1・G 7930394162 の 1 節 (7)）。

ねらい：既に分かっている関係（例：ある作りの行の階数）を、出所のコメントの ID つきで 1 か所に置き、
台本の道具の行が「測った値 = 登録した値」を機械で確かめる。前提の値（独立な行の本数など）が会話の間で伝わらない型を、
人の記憶でなく表明で止める。SymPy は要らない（標準ライブラリだけ・有理数で厳密）。研究の台本の場所へ、この 1 ファイルを写して使ってよい。

登録簿（TOML。研究のリポジトリの design/relations.toml を想定。登録するのは関係を確かめた担当）：

    [[relation]]                          # 形の例（研究の値ではない。登録は関係を確かめた担当が出所つきで）
    id = "example.row_rank"               # 英数字と . _ - だけ。重ならない
    what = "例の作りの行の階数"
    value = "2*Nc - 1"                    # 有理数の式：整数・小数・名・+ - * / **（指数は 0〜64 の整数）・括弧だけ
    params = ["Nc"]                       # 式に出る名と同じ組
    scope = "例の前提"                     # 成立の範囲・前提（空にしない）
    source = "ccd-two-phase#1/1000000"    # 出所のコメント（<owner/>repo#番号/コメントの ID）
    quote = "階数（31）"                   # 出所の本文にそのまま在る字（sources で照らす）
    status = "確定"                        # 確定 | 見込み（見込みは、明示しない限り表明に使えない）

台本での使い方（道具の行）：

    import relations
    ok["R1 階数"] = relations.check("example.row_rank", rank, Nc=16)     # 合えば True。外れ・登録の誤りは理由と出所を出して False

命令：

    python3 -I relations.py lint [--file F]                 登録簿の形を確かめる（終了 0 正しい／1 誤り）
    python3 -I relations.py show <id> [名=値 …] [--file F]  値と出所を出す
    python3 -I relations.py sources [--file F] [--src-dir D] 各行の出所のコメントが在り、quote がそのまま在るかを照らす
                                                            （--src-dir：GitHub に届かない所で、<repo>_<番号>_<ID>.md の写しを原文にする）

登録簿の場所：--file、無ければ環境の ARH_RELATIONS、無ければ今の場所から上へ design/relations.toml を探す。
"""

from __future__ import annotations

import argparse
import ast
import json
import math
import os
import re
import subprocess
import sys
import tomllib
from fractions import Fraction
from typing import Any, Callable

ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}")
SOURCE = re.compile(r"(?:(?P<owner>[A-Za-z0-9-]+)/)?(?P<repo>[A-Za-z0-9._-]+)#(?P<num>[0-9]+)/(?P<cid>[0-9]{6,})")
STATUSES = ("確定", "見込み")
KEYS = {"id", "what", "value", "params", "scope", "source", "quote", "status"}
DEFAULT_OWNER = "t0m0h1r0"
MAX_POW = 64
MAX_DIGITS = 400        # 途中の値の大きさの上限（10 進の桁）。悪い式で止まらない事を防ぐ


class Bad(Exception):
    """登録簿・式・引数の誤り。"""


def find_file(start: str | None = None) -> str:
    env = os.environ.get("ARH_RELATIONS")
    if env:
        return env
    d = os.path.abspath(start or os.getcwd())
    while True:
        p = os.path.join(d, "design", "relations.toml")
        if os.path.isfile(p):
            return p
        up = os.path.dirname(d)
        if up == d:
            raise Bad("登録簿が見つからない（--file か ARH_RELATIONS か、上の場所の design/relations.toml）")
        d = up


def _size_ok(v: Fraction) -> Fraction:
    if len(str(abs(v.numerator))) > MAX_DIGITS or len(str(v.denominator)) > MAX_DIGITS:
        raise Bad(f"途中の値が大きすぎる（{MAX_DIGITS} 桁を超える）")
    return v


def evaluate(expr: str, env: dict[str, Fraction]) -> Fraction:
    """有理数の式を厳密に計算する（eval は使わない。許す節だけ）。"""
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as e:
        raise Bad(f"式が読めない：{expr!r}") from e

    def ev(n: ast.AST) -> Fraction:
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and type(n.value) in (int, float) and not isinstance(n.value, bool):
            if isinstance(n.value, float) and not math.isfinite(n.value):
                raise Bad(f"有限でない数（{n.value}）")            # 1e999 など（E 7931159844 の 1）
            return Fraction(str(n.value)) if isinstance(n.value, float) else Fraction(n.value)
        if isinstance(n, ast.Name):
            if n.id not in env:
                raise Bad(f"式の名 {n.id} に値が無い")
            return env[n.id]
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            v = ev(n.operand)
            return -v if isinstance(n.op, ast.USub) else v
        if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)):
            a = ev(n.left)
            if isinstance(n.op, ast.Pow):
                b = ev(n.right)
                if b.denominator != 1 or not 0 <= b <= MAX_POW:
                    raise Bad(f"指数は 0〜{MAX_POW} の整数だけ")
                return _size_ok(a ** int(b))
            b = ev(n.right)
            if isinstance(n.op, ast.Add):
                return _size_ok(a + b)
            if isinstance(n.op, ast.Sub):
                return _size_ok(a - b)
            if isinstance(n.op, ast.Mult):
                return _size_ok(a * b)
            if b == 0:
                raise Bad("0 で割る")
            return _size_ok(a / b)
        raise Bad(f"式に許さない形が在る：{type(n).__name__}")

    return ev(tree)


def names_in(expr: str) -> set[str]:
    try:
        return {n.id for n in ast.walk(ast.parse(expr, mode="eval")) if isinstance(n, ast.Name)}
    except SyntaxError as e:
        raise Bad(f"式が読めない：{expr!r}") from e


def load(path: str) -> list[dict[str, Any]]:
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise Bad(f"登録簿が読めない：{e}") from e
    rows = data.get("relation")
    if set(data) - {"relation"} or not isinstance(rows, list) or not rows:
        raise Bad("登録簿は [[relation]] の並びだけ（1 つ以上）")
    return rows


def lint(rows: list[dict[str, Any]]) -> list[str]:
    """登録簿の形の誤りを全て返す（空なら正しい）。"""
    bad, seen = [], set()
    for i, r in enumerate(rows, 1):
        where = f"{i} 番目"
        if not isinstance(r, dict):
            bad.append(f"{where}：表でない")
            continue
        rid = r.get("id")
        if isinstance(rid, str):
            where = f"{i} 番目（{rid}）"
        miss, extra = KEYS - set(r), set(r) - KEYS
        if miss:
            bad.append(f"{where}：欄が無い：{'・'.join(sorted(miss))}")
        if extra:
            bad.append(f"{where}：知らない欄：{'・'.join(sorted(extra))}")
        if not isinstance(rid, str) or not ID.fullmatch(rid):
            bad.append(f"{where}：id は英数字と . _ - だけ（80 字まで）")
        elif rid in seen:
            bad.append(f"{where}：id が重なる")
        else:
            seen.add(rid)
        for k in ("what", "scope", "quote"):
            if k in r and (not isinstance(r[k], str) or not r[k].strip()):
                bad.append(f"{where}：{k} は空でない文")
        if "status" in r and r["status"] not in STATUSES:
            bad.append(f"{where}：status は {'・'.join(STATUSES)} のどれか")
        if "source" in r and (not isinstance(r["source"], str) or not SOURCE.fullmatch(r["source"])):
            bad.append(f"{where}：source は <owner/>repo#番号/コメントの ID")
        params = r.get("params")
        if "params" in r and (not isinstance(params, list) or not all(isinstance(p, str) and p.isidentifier() for p in params)
                              or len(set(params)) != len(params)):
            bad.append(f"{where}：params は重ならない名の並び")
            params = None
        if "value" in r:
            if not isinstance(r["value"], str):
                bad.append(f"{where}：value は式の文")
                continue
            try:
                used = names_in(r["value"])
            except Bad as e:
                bad.append(f"{where}：{e}")
                continue
            if params is not None and used != set(params):
                bad.append(f"{where}：式の名 {sorted(used)} と params {sorted(params)} が合わない")
            try:
                evaluate(r["value"], {p: Fraction(3) for p in used})     # 形の確かめ（名は全て 3 の見本で）
            except Bad as e:
                if "0 で割る" not in str(e):
                    bad.append(f"{where}：{e}")
    return bad


def _row(rows: list[dict[str, Any]], rid: str) -> dict[str, Any]:
    hit = [r for r in rows if isinstance(r, dict) and r.get("id") == rid]
    if len(hit) != 1:
        raise Bad(f"登録簿に {rid} が{'無い' if not hit else '複数在る'}")
    return hit[0]


def value(rid: str, *, file: str | None = None, allow_unconfirmed: bool = False, **params: Any) -> tuple[Fraction, dict[str, Any]]:
    """登録した関係の値（厳密）と、その行を返す。登録簿の誤り・見込みの行・引数の過不足は Bad。"""
    rows = load(file or find_file())
    bad = lint(rows)
    if bad:
        raise Bad("登録簿の形が正しくない：" + "；".join(bad[:5]))
    r = _row(rows, rid)
    if r["status"] != "確定" and not allow_unconfirmed:
        raise Bad(f"{rid} は「{r['status']}」（確定でない関係を表明に使わない。使うなら allow_unconfirmed=True と書く）")
    want = set(r["params"])
    if set(params) != want:
        raise Bad(f"{rid} の引数は {sorted(want)}（渡したのは {sorted(params)}）")
    env = {}
    for k, v in params.items():
        if isinstance(v, bool) or not isinstance(v, (int, Fraction, str)):
            raise Bad(f"引数 {k} は整数か Fraction か有理数の文（浮動小数は渡さない）")
        env[k] = Fraction(v)
    return evaluate(r["value"], env), r


def _exact(m: Any) -> Fraction | None:
    if isinstance(m, bool):
        return None
    if isinstance(m, (int, Fraction)):
        return Fraction(m)
    if hasattr(m, "item") and callable(m.item):        # numpy の 0 次元の値（整数の型だけ厳密に扱う）
        try:
            v = m.item()
        except (TypeError, ValueError):
            return None
        return Fraction(v) if isinstance(v, int) and not isinstance(v, bool) else None
    return None


def check(rid: str, measured: Any, *, tol: float = 0.0, file: str | None = None, allow_unconfirmed: bool = False,
          out: Callable[[str], None] = print, **params: Any) -> bool:
    """道具の行：測った値が登録した値と合うか。合えば True。外れ・登録の誤りは 1 行に理由と出所を出して False（例外にしない）。

    tol = 0：厳密に等しい（整数・Fraction で渡す。浮動小数は外れにする）。tol > 0：|測った − 登録| ≤ tol·max(1, |登録|)。
    """
    try:
        v, r = value(rid, file=file, allow_unconfirmed=allow_unconfirmed, **params)
    except Bad as e:
        out(f"[関係] {rid}：外れ（登録・引数の誤り）：{e}")
        return False
    src = f"出所 {r['source']}・範囲 {r['scope']}"
    if tol == 0:
        m = _exact(measured)
        if m is None:
            out(f"[関係] {rid}：外れ：tol = 0 では整数か Fraction で渡す（渡したのは {type(measured).__name__}）。{src}")
            return False
        ok = m == v
    else:
        if not (tol > 0 and math.isfinite(tol)):
            out(f"[関係] {rid}：外れ：tol は 0 か、有限の正の数")         # inf で何でも合にしない（E 7931159844 の 2）
            return False
        try:
            mf = float(measured)
        except (TypeError, ValueError):
            out(f"[関係] {rid}：外れ：測った値が数でない。{src}")
            return False
        ok = abs(mf - float(v)) <= tol * max(1.0, abs(float(v)))
        m = measured
    out(f"[関係] {rid}：{'合' if ok else '外れ'}：測った {m}・登録 {v}（{r['value']}、{params}）。{src}")
    return ok


def parse_source(s: str) -> tuple[str, str, int, int]:
    m = SOURCE.fullmatch(s)
    if not m:
        raise Bad(f"出所の形が違う：{s}")
    return m["owner"] or DEFAULT_OWNER, m["repo"], int(m["num"]), int(m["cid"])


def fetch_gh(owner: str, repo: str, num: int, cid: int) -> str | None:
    """GitHub のコメントの本文。無い（404）なら None、ほかの失敗は Bad。番号はコメントの issue_url と照らす。"""
    p = subprocess.run(["gh", "api", f"repos/{owner}/{repo}/issues/comments/{cid}"], capture_output=True, text=True, timeout=60)
    if p.returncode != 0:
        if "Not Found" in p.stderr or "404" in p.stderr:
            return None
        raise Bad(f"gh api が失敗した（{cid}）")
    try:
        d = json.loads(p.stdout)
    except json.JSONDecodeError as e:
        raise Bad(f"gh api の答えが読めない（{cid}）") from e
    if not str(d.get("issue_url", "")).endswith(f"/issues/{num}"):
        raise Bad(f"コメント {cid} は #{num} の物でない")
    return d.get("body") or ""


def fetch_dir(d: str, repo: str, num: int, cid: int) -> str | None:
    p = os.path.join(d, f"{repo}_{num}_{cid}.md")
    if not os.path.isfile(p) or os.path.islink(p):
        return None
    with open(p, encoding="utf-8") as f:
        return f.read()


def sources(rows: list[dict[str, Any]], fetch: Callable[[str, str, int, int], str | None]) -> list[str]:
    """各行の出所のコメントが在り、quote がそのまま在るか。外れの行を返す。"""
    bad = []
    for r in rows:
        try:
            owner, repo, num, cid = parse_source(r["source"])
            body = fetch(owner, repo, num, cid)
        except Bad as e:
            bad.append(f"{r['id']}：読めない：{e}")
            continue
        if body is None:
            bad.append(f"{r['id']}：出所のコメントが無い（{r['source']}）")
        elif r["quote"] not in body:
            bad.append(f"{r['id']}：quote が出所の本文にそのまま無い（{r['source']}）")
    return bad


def _params(items: list[str]) -> dict[str, str]:
    out = {}
    for it in items:
        k, sep, v = it.partition("=")
        if not sep or not k.isidentifier():
            raise Bad(f"引数は 名=値：{it}")
        out[k] = v
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="既知の関係の登録簿（#65 の ②）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("lint", "show", "sources"):
        s = sub.add_parser(name)
        s.add_argument("--file")
        if name == "show":
            s.add_argument("id")
            s.add_argument("params", nargs="*")
            s.add_argument("--allow-unconfirmed", action="store_true")
        if name == "sources":
            s.add_argument("--src-dir")
    a = ap.parse_args(argv)
    try:
        path = a.file or find_file()
        if a.cmd == "show":
            v, r = value(a.id, file=path, allow_unconfirmed=a.allow_unconfirmed, **_params(a.params))
            print(f"{a.id} = {v}（{r['value']}）・{r['status']}・範囲 {r['scope']}・出所 {r['source']}")
            return 0
        rows = load(path)
        bad = lint(rows)
        if a.cmd == "sources" and not bad:
            fetch = (lambda o, rp, n, c: fetch_dir(a.src_dir, rp, n, c)) if a.src_dir else fetch_gh
            bad = sources(rows, fetch)
    except Bad as e:
        print(f"== 止めた：{e}", file=sys.stderr)
        return 1
    for b in bad:
        print(f"- {b}")
    print(f"== {len(rows)} 行・外れ {len(bad)}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
