#!/usr/bin/env python3
"""承認済みのリリースの検証（ai-research-harness #1 B 7528598112 の S3、G 7528415004 の 3、F の決め直し）。

    python3 -I tools/ops/release_check.py [--tag <タグ>]

照らす物（全てが合う時だけ終了 0。合わない・読めない時は終了 1 で、理由の 1 行。何も書かない）：
  1. リリース：GitHub の公開の API の「最新のリリース」（--tag の時はそのタグのリリース）。下書き・試しのリリースは取らない。
     リリースの無いタグ・main の先頭は取らない。
  2. タグ → commit：`git ls-remote` でタグの指す commit の 40 桁（注釈つきのタグは ^{} の先）。
     v0.8.3 からは、その commit の arh/__init__.py の版の字がタグと同じ事も照らす（#328）。
  3. 承認の記録：#1 の、1 行目が固定の形のコメント（F の決め）：先頭が `【F`・`**<タグ> のリリースの承認。**` を含み・
     同じ行に、その commit の 40 桁が在る。書き手が持ち主・協力者・編集されていない。同じタグの承認が 2 つ以上で、
     commit が食い違えば止まる（タグを動かした時：F の決めの「稽古の注入」）。
出す物：`== 流す版：<タグ>（<commit の 7 字>）、承認：#1 のコメント <番号>` と、最後の行に commit の 40 桁だけ。
既知の制約：全ての担当が同じ GitHub の利用者で書くので、承認のコメントが F の会話の物かは、機械では分からない
（`launch_approved.py` と同じ）。署名つきの目録は入れていない（将来の候補）。
認証は使わない（新しい環境では gh のログインの前に流すため。公開のリポジトリの読みだけ）。
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import subprocess
import sys
import datetime as _dt
import os
import urllib.error
import urllib.request
from typing import Any, Callable

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    import roles as _roles  # noqa: E402
except ImportError:                          # 空のホストの入口（deploy_entry.sh）は、このファイル 1 つだけを取って流す
    _roles = None

REPO = "t0m0h1r0/ai-research-harness"
URL = f"https://github.com/{REPO}.git"
API = "https://api.github.com"
TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}
TAG_RE = re.compile(r"v\d+\.\d+\.\d+")
SHA40 = re.compile(r"(?<![0-9a-fA-F])[0-9a-f]{40}(?![0-9a-fA-F])")
VERSIONED = (0, 8, 3)                       # この版から、タグと arh/__init__.py の版の字が同じ事を照らす（前の版の字は 0.0.1 のまま）


class Stop(Exception):
    pass


def fetch(path: str) -> Any:
    """公開の API を認証なしで読む（1 頁ずつ。次の頁は Link の見出し）。"""
    out, url = None, f"{API}/{path}"
    while url:
        req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "arh-release-check",
                                                   "X-GitHub-Api-Version": "2022-11-28"})
        with urllib.request.urlopen(req, timeout=30) as r:
            page = json.loads(r.read() or b"null")
            link = r.headers.get("Link") or ""
        out = page if out is None else out + page
        nxt = [p.split(";")[0].strip("<> ") for p in link.split(",") if 'rel="next"' in p]
        url = nxt[0] if nxt else ""
    return out


def release(get: Callable[[str], Any], tag: str | None) -> tuple[str, str]:
    """(タグ, 読む承認の始めの時刻)。承認はリリースの前後に書くので、出した時刻の 2 日前から読む（認証なしの読みの回数を抑える）。"""
    try:
        r = get(f"repos/{REPO}/releases/tags/{tag}" if tag else f"repos/{REPO}/releases/latest")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise Stop("リリースが無い（リリースの無いタグ・main の先頭は取らない）") from None
        raise
    if not isinstance(r, dict) or r.get("draft") or r.get("prerelease"):
        raise Stop("リリースが無いか、下書き・試しのリリース（取らない）")
    t = r.get("tag_name") or ""
    if not TAG_RE.fullmatch(t) or (tag and t != tag):
        raise Stop(f"リリースのタグの形が違う（{t[:20]}）")
    when = _dt.datetime.fromisoformat(str(r.get("published_at") or r.get("created_at")).replace("Z", "+00:00"))
    return t, (when - _dt.timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")


def tag_commit(run: Callable[..., Any], tag: str) -> str:
    p = run(["git", "ls-remote", URL, f"refs/tags/{tag}", f"refs/tags/{tag}^{{}}"], capture_output=True, text=True,
            timeout=120, env={"GIT_TERMINAL_PROMPT": "0", "PATH": "/usr/bin:/bin:/usr/local/bin"})
    if p.returncode != 0:
        raise Stop(f"タグ {tag} の commit を読めない（git ls-remote の終了 {p.returncode}）")
    refs = dict(reversed(l.split("\t")) for l in (p.stdout or "").splitlines() if "\t" in l)
    sha = refs.get(f"refs/tags/{tag}^{{}}") or refs.get(f"refs/tags/{tag}") or ""
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise Stop(f"タグ {tag} が無いか、commit を読めない")
    return sha


ALONE = ("【K", "【F")                      # 1 つだけで流す時の、マージの役の頭（project.toml が無い。役を替えたら、ここと deploy_entry.sh の SHA-256 も）


def heads() -> tuple[str, ...]:
    """承認の記録を書く役の頭：マージの役（前の役の、過去のリリースの承認も読む）。"""
    if _roles is None:
        return ALONE
    t = _roles.load(env=False)
    return t.heads(t.duty("merge", t.known))


def approval(comments: list[dict], tag: str, commit: str) -> int:
    """#1 の承認の記録を照らし、コメントの番号を返す。"""
    form = f"**{tag} のリリースの承認。**"
    mine = []
    for c in comments:
        line = (c.get("body") or "").lstrip().split("\n", 1)[0]
        if line.startswith(heads()) and form in line and c.get("author_association") in TRUSTED:
            mine.append((c, set(SHA40.findall(line))))
    if not mine:
        raise Stop(f"#1 に {tag} の承認の記録（1 行目が固定の形の、マージの役のコメント）が無い")
    named = {s for _, shas in mine for s in shas}
    if len(named) > 1:
        raise Stop(f"#1 の {tag} の承認が、違う commit を名指す物を含む（タグを動かした形）：止まる")
    c, shas = max(mine, key=lambda x: x[0].get("created_at", ""))
    if c.get("updated_at") and c.get("updated_at") != c.get("created_at"):
        raise Stop("承認のコメントが編集されている（数えない）")
    if commit not in shas:
        raise Stop(f"承認の記録の commit と、タグ {tag} の指す commit が違う（タグを動かした形）：止まる")
    return int(c.get("id") or 0)


def version_matches(get: Callable[[str], Any], tag: str, commit: str) -> None:
    """タグの commit の arh/__init__.py の __version__ が、タグと同じ字か（#328）。"""
    if tuple(int(x) for x in tag[1:].split(".")) < VERSIONED:
        return
    r = get(f"repos/{REPO}/contents/arh/__init__.py?ref={commit}")
    if not isinstance(r, dict):
        raise Stop("版の字（arh/__init__.py）を読めない")
    text = base64.b64decode(r.get("content") or "").decode("utf-8")
    m = re.search(r'^__version__\s*=\s*"([^"\n]+)"', text, re.M)
    if not m or "v" + m.group(1) != tag:
        raise Stop(f"版の字とタグが違う（字 {m.group(1)[:20] if m else '無い'}・タグ {tag}）")


def verify(get: Callable[[str], Any], run: Callable[..., Any], tag: str | None = None) -> tuple[str, str, int]:
    t, since = release(get, tag)
    commit = tag_commit(run, t)
    version_matches(get, t, commit)
    cid = approval(get(f"repos/{REPO}/issues/1/comments?per_page=100&since={since}"), t, commit)
    return t, commit, cid


def main(argv: list[str] | None = None, get: Callable[[str], Any] = fetch, run: Callable[..., Any] = subprocess.run,
         out=sys.stdout) -> int:
    ap = argparse.ArgumentParser(prog="release_check.py")
    ap.add_argument("--tag", help="照らすタグ（無ければ最新のリリース）")
    a = ap.parse_args(argv)
    try:
        t, commit, cid = verify(get, run, a.tag)
    except Stop as e:
        print(f"=== RELEASE STOP：{e} ===", file=out)
        return 1
    except urllib.error.HTTPError as e:                         # 回数の上限（403・429）などを、番号で分かるように（E #245）
        print(f"=== RELEASE STOP：読めない（HTTP {e.code}{'：回数の上限の見込み。時間を置いて流し直す' if e.code in (403, 429) else ''}） ===",
              file=out)
        return 1
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as e:
        print(f"=== RELEASE STOP：読めない（{type(e).__name__}） ===", file=out)
        return 1
    print(f"== 流す版：{t}（{commit[:7]}）、承認：#1 のコメント {cid}", file=out)
    print(commit, file=out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
