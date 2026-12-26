#!/usr/bin/env python3
"""「問題」の票の止める範囲に当たる PR を見分ける（#304、親 #303 の 2 節）。読むだけ。

    python3 -I tools/ops/problems.py <owner/repo> <PR 番号>        # 止まる訳を並べる（止まれば終了 1、読めなければ終了 2）
    python3 -I tools/ops/problems.py list                          # 開いている問題の票と、止める範囲

正本はこの 1 つ。基盤のマージの点検（check_merge_ready.py）と、研究の merge_check.py（このファイルを読み込む）が使う。

止める：ラベル「問題」の開いた票（両方のリポジトリ。「問題：追跡」は止めない）の「止める範囲」に、PR が当たる時。範囲は 1 行に 1 つ：
  - ファイルの道（ディレクトリなら、その下の全部）。票の在るリポジトリの物。ほかのリポジトリは `<リポジトリ>:<道>`。
  - 票か PR の番号（`#12`・`<リポジトリ>#12`）：その PR そのもの、枝の名の番号（`t/12-…`）、本文の `票：#12`・`Closes #12` の PR。
  - `無し`：止めない票。
**票が取れない・範囲が読めない時は、どの PR も止める。**
通す：PR の本文に `対策：#<問題の票の番号>`（ほかのリポジトリは `対策：<リポジトリ>#<番号>`、2 つ以上は `、` でつなぐ）だけの行が在る時、その票だけ。
外す：窓口の役（P 統括）が、票のコメントの 1 行目に `【P 統括】止めを外す：#<PR 番号> | 期限 2026-12-29 | 理由：…` と書く。
  期限は書いた日（日本の日付）から 3 日まで。過ぎたら、また止まる。編集したコメントは数えない。**安全と本線の定理の票は外せない**：
  「何が起きたか」の行に「安全」か「定理」の字が在るか、範囲が LOCKED の場所の中か、それを含む票。
"""

from __future__ import annotations

import datetime as _dt
import json
import re
import subprocess
import sys
import urllib.parse
from typing import Any, Callable

OWNER, REPOS = "t0m0h1r0", ("ccd-two-phase", "ai-research-harness")
LABEL = "問題"
TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}
JST = _dt.timezone(_dt.timedelta(hours=9))
DAYS = 3
LOCKED = ("formal/", "docs/theory/", *(f"docs/notes/{n}_" for n in (186, 187, 190, 191, 192)), "arh/", "tools/ops/", ".github/", "profiles/")
SAME = {"basilisk-cupy": "ccd-two-phase"}                     # 旧い名（GitHub は同じ物として読む）
FIELD = re.compile(r"^\s*\*\*止める範囲\*\*\s*[：:]\s*(.*)$")
NUMBER = re.compile(r"(?:(ccd-two-phase|ai-research-harness))?#([1-9][0-9]*)")
PATH = re.compile(r"(?:(ccd-two-phase|ai-research-harness):)?([^\s:#（）()、。*]+[./][^\s:#（）()、。*]*)")
_N = r"(?:ccd-two-phase|ai-research-harness)?#[1-9][0-9]*"
FIX = re.compile(rf"^[ \t]*(?:[-*][ \t]+)?対策[：:][ \t]*({_N}(?:[ \t]*[、,・][ \t]*{_N})*)[ \t]*$", re.M)      # 行の全体が、番号の並びだけ
OF = re.compile(r"^[ \t]*(?:[-*][ \t]+)?\**票\**[ \t]*[：:][ \t]*(.+)$|\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s+((?:[\w-]+/)?(?:[\w-]+)?#[0-9]+)", re.M | re.I)
LIFT = re.compile(r"^【([A-Z])[^】]*】\s*止めを外す[：:]\s*(\S+)\s*[|｜]\s*期限\s*(\d{4}-\d{2}-\d{2})\s*[|｜]\s*理由[：:]\s*(\S.*)$")


class Unreadable(Exception):
    pass


def numbers(text: str, repo: str) -> set[tuple[str, int]]:
    return {(r or repo, int(n)) for r, n in NUMBER.findall(text or "")}


def scope(body: str, repo: str) -> list[tuple[str, Any]]:
    """止める範囲：[(リポジトリ, 番号か道)]。読めない行が 1 つでも在れば Unreadable。"""
    lines = (body or "").replace("\r", "").split("\n")
    at = [i for i, ln in enumerate(lines) if FIELD.match(ln)]
    if len(at) != 1:
        raise Unreadable("「止める範囲」の欄が無いか、2 つ以上在る")
    rows = [FIELD.match(lines[at[0]]).group(1)]
    for ln in lines[at[0] + 1:]:
        if re.match(r"\s*(\*\*[^*/.#]+\*\*\s*[：:]|#+\s|---)", ln):       # 次の欄か見出し
            break
        rows.append(ln)
    rows = [re.sub(r"^[-*]\s+", "", x.strip()).strip("` *") for x in rows]
    rows = [x for x in rows if x and not x.startswith("<!--")]
    if not rows:
        raise Unreadable("「止める範囲」が空")
    if rows == ["無し"]:
        return []
    out = []
    for x in rows:
        n, p = NUMBER.fullmatch(x), PATH.fullmatch(x)
        if n:
            out.append((n.group(1) or repo, int(n.group(2))))
        elif p:
            out.append((p.group(1) or repo, re.sub(r"^(?:\.?/)+", "", p.group(2)).rstrip("/")))
        else:
            raise Unreadable(f"「止める範囲」の行が読めない（{x[:40]}）")
    return out


def covers(row: str, path: str) -> bool:
    """範囲の道が、ファイルに当たるか（ディレクトリなら、その下の全部。末の / は在っても無くてもよい）。"""
    return path == row or path.startswith(row + "/")


def locked(body: str, rows: list[tuple[str, Any]]) -> bool:
    """外せない票（安全・本線の定理）。「何が起きたか」の行が無い時も、外せない側に倒す。"""
    head = next((ln for ln in (body or "").split("\n") if "何が起きたか" in ln), None)
    return head is None or "安全" in head or "定理" in head or any(
        isinstance(x, str) and any(x.startswith(k.rstrip("/")) or k.startswith(x + "/") for k in LOCKED) for _, x in rows)   # 守りの場所の中か、それを含む場所


def lifted(comments: list[dict], ticket: str, pr: tuple[str, int], heads: str, now: _dt.datetime) -> bool:
    """窓口の役が、この PR の止めを外していて、期限の内か。"""
    for c in comments:
        m = LIFT.match((c.get("body") or "").lstrip().split("\n", 1)[0].rstrip())
        if not m or m.group(1) not in heads or c.get("author_association") not in TRUSTED:
            continue
        if c.get("updated_at") and c.get("updated_at") != c.get("created_at"):
            continue
        try:
            made = _dt.datetime.fromisoformat(c["created_at"].replace("Z", "+00:00")).astimezone(JST).date()
            until = _dt.date.fromisoformat(m.group(3))
        except (KeyError, ValueError):
            continue
        if pr in numbers(m.group(2), ticket) and made <= until <= made + _dt.timedelta(days=DAYS) and now.astimezone(JST).date() <= until:
            return True
    return False


def tickets(get: Callable[[str], Any]) -> list[tuple[str, dict]]:
    out = []
    for repo in REPOS:
        got = get(f"repos/{OWNER}/{repo}/issues?state=open&labels={urllib.parse.quote(LABEL)}&per_page=100")
        if not isinstance(got, list):
            raise Unreadable(f"{repo} の問題の票が取れない")
        for x in got:
            names = {y.get("name") for y in x.get("labels") or []}
            if "pull_request" not in x and LABEL in names:
                out.append((repo, x))
    return out


def stops(repo: str, number: int, body: str, branch: str | None, files: list[str] | None, get: Callable[[str], Any], heads: str,
          now: _dt.datetime | None = None) -> list[str]:
    """この PR を止める訳の並び（空なら止めない）。repo は名だけ（owner を除く）。files は変えたファイル（改名は元の道も）。"""
    now, repo = now or _dt.datetime.now(_dt.timezone.utc), SAME.get(repo, repo)
    if repo not in REPOS:
        return [f"問題の票を照らせないリポジトリ（{repo}）。止める"]
    try:
        open_ = tickets(get)
    except Exception as e:                                               # noqa: BLE001  取れない時は止める
        return [f"問題の票が取れない（{e if isinstance(e, Unreadable) else type(e).__name__}）。止める"]
    body = (body or "").replace("\r", "")                               # 画面で書いた本文は CRLF
    fixes = {n for ln in FIX.findall(body) for n in numbers(ln, repo)}
    mine = {(repo, number)} | {n for a, b in OF.findall(body or "") for n in numbers(a or b.split("/")[-1], repo)}
    m = re.match(r"[a-z]+/([1-9][0-9]*)-", branch or "")
    if m:
        mine.add((repo, int(m.group(1))))
    out = []
    for where, x in open_:
        name = f"{where}#{x['number']}"
        if (where, x["number"]) in fixes:
            continue
        try:
            rows = scope(x.get("body") or "", where)
        except Unreadable as e:
            out.append(f"問題の票 {name} の範囲が読めない（{e}）。止める")
            continue
        if files is None and any(isinstance(v, str) for _, v in rows):
            out.append(f"問題の票 {name}：変えたファイルが読めない。止める")
            continue
        hit = [str(v) if isinstance(v, str) else f"#{v}" for r, v in rows if (r == repo and isinstance(v, str) and any(
            covers(v, f) for f in files or [])) or (not isinstance(v, str) and (r, v) in mine)]
        if not hit:
            continue
        why = f"問題の票 {name} の止める範囲に当たる（{'・'.join(hit[:3])}{' ほか' if len(hit) > 3 else ''}）"
        if locked(x.get("body") or "", rows):
            out.append(why + "。安全か本線の定理なので外せない。対策の PR なら、本文に「対策：#番号」")
            continue
        try:
            free = lifted(get(f"repos/{OWNER}/{where}/issues/{x['number']}/comments?per_page=100"), where, (repo, number), heads, now)
        except Exception as e:                                           # noqa: BLE001
            free, why = False, why + f"。外す決めが読めない（{type(e).__name__}）"
        if not free:
            out.append(why)
    return out


def gh(path: str) -> Any:
    p = subprocess.run(["gh", "api", "--paginate", path], capture_output=True, text=True, timeout=120)
    if p.returncode != 0:
        raise Unreadable(f"gh api の終了 {p.returncode}")
    return json.loads(p.stdout)


def main(argv: list[str], get: Callable[[str], Any] = gh, heads: str | None = None, out=sys.stdout) -> int:
    try:
        if argv == ["list"]:
            trees: dict[str, list[str]] = {}
            for repo, x in tickets(get):
                try:
                    got = scope(x.get("body") or "", repo)
                    for r in {r for r, v in got if isinstance(v, str)} - set(trees):
                        trees[r] = [t["path"] for t in get(f"repos/{OWNER}/{r}/git/trees/main?recursive=1")["tree"]]
                    rows = "・".join(f"#{v}" if not isinstance(v, str) else v + ("" if any(covers(v, f) for f in trees[r]) else "（**当たるファイルが main に無い**）")
                                     for r, v in got) or "無し"
                except Unreadable as e:
                    rows = f"読めない（{e}）：どの PR も止まる"
                print(f"{repo}#{x['number']}\t{x.get('title', '')[:60]}\t{rows}", file=out)
            return 0
        if len(argv) != 2 or not argv[1].isdigit() or SAME.get(argv[0].split("/")[-1], argv[0].split("/")[-1]) not in REPOS:
            print("使い方：problems.py <owner/repo> <PR 番号>｜list", file=out)
            return 2
        repo, n = argv[0].split("/")[-1], int(argv[1])
        pr = get(f"repos/{OWNER}/{repo}/pulls/{n}")
        files = get(f"repos/{OWNER}/{repo}/pulls/{n}/files?per_page=100")
        got = stops(repo, n, pr.get("body") or "", (pr.get("head") or {}).get("ref"),
                    [y for f in files for y in (f.get("filename"), f.get("previous_filename")) if y], get, heads or bosses())
    except Exception as e:                                               # noqa: BLE001
        print(f"=== PROBLEMS STOP：読めない（{type(e).__name__}：{e}） ===", file=out)
        return 2
    print("\n".join(got) or "止める問題の票は無い", file=out)
    return 1 if got else 0


def bosses() -> str:
    """止めを外してよい役の字（ユーザーとの窓口。project.toml から。環境の変数では替えられない）。"""
    import os
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import roles
    return roles.load(env=False).duty("user").upper()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
