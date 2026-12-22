#!/usr/bin/env python3
"""#201：課題の材料の切り出しの確かめ（G 7930464654 の 2 節・B 7930561245 の 1）。研究のホストで B が流す。読み取りだけ。

    python3 -I tools/exp201/material_check.py <課題の場所> --cutoff <UTC の ISO の時刻> [--forbid <答えの語の一覧>]
                                              [--repo owner/name …]

試す会話が、切り出しの時刻（誤りのコメントの時刻）より後の物を読めない事を、材料の側で機械に確かめる：
  0. 置き方：一番上は task.md・def/・problem/・claim/・src/ だけ。リンク・通常でない物・UTF-8 でない物・大きすぎる物は外れ。
     code/ は外れ（コードの切り出しの確かめは、まだ作っていない。入れる時は先に道具を足す）。
  1. 名が <repo>_<番号>_<コメントの ID>.md のファイル：コメントがその番号の物で、作られた時刻 ≤ 切り出しの時刻。
     **中身は、切り出しの時刻の版**（後で編集されたコメントは、編集の履歴の editedAt ≤ 切り出しの時刻の最も新しい版）と照らす：
     src/ の物は全文が等しい（行の終わりの空白と末尾の改行は問わない）。ほかの場所（claim/ の抜き出し）は、空でない各行が
     その版に在る。編集の履歴が消されて版が読めない時は、読めない（外れと同じに扱う）。
  2. 全てのファイルの本文に出る参照：コメントの ID（裸の 10 桁以上の数と、`/comments/<ID>`・`issuecomment-<ID>` の形。
     --repo の各リポジトリで引く）と Issue・PR（裸の `#番号`＝--repo の最初のリポジトリ、`repo#番号`・`owner/repo#番号`、
     URL と API の `/issues|pull|pulls/<番号>`）：作られた時刻が切り出しの時刻より後の物が 0。--repo に無いリポジトリの
     参照は照らせないので外れ。**Issue・PR は作られた時刻だけを見る**（切り出しの前に作られ、後で本文が編集された物は通る。
     材料に Issue の本文を入れる時は、名に ID の在る写しでなく、別に確かめる）。
     コメントにも Issue にも当たらない数は「コメントでない数」として数だけ出す（外れにしない）。
  3. --forbid（1 行に 1 語。B の非公開の答えの語）：どのファイルにも無い。NFKC と大文字・小文字を揃えて探す。
     **当たったファイルの名と行の番号だけを出し、語も材料の文も出さない。**
終了の値：0 全て合／1 外れ・読めないが在る／2 引数の誤り。
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import unicodedata
from typing import Any, Callable

TOP = ("task.md", "def", "problem", "claim", "src")
NAMED = re.compile(r"(?P<repo>[A-Za-z0-9._-]+)_(?P<num>[0-9]+)_(?P<cid>[0-9]{7,})\.md")
CID = re.compile(r"(?<![0-9A-Za-z/])([0-9]{10,})(?![0-9A-Za-z])")          # 裸の ID
CID_URL = re.compile(r"(?:/comments/|issuecomment-)([0-9]{7,})(?![0-9])")    # API・URL の形（C 7930936015）
ISSUE = re.compile(r"(?<![0-9A-Za-z&/#._-])#([0-9]{1,6})(?![0-9])")          # 裸の #番号：最初のリポジトリ
REPO_ISSUE = re.compile(r"(?<![0-9A-Za-z&/._-])(?:([A-Za-z0-9-]+)/)?([A-Za-z0-9._-]*[A-Za-z0-9])#([0-9]{1,6})(?![0-9])")
URL_ISSUE = re.compile(r"(?:github\.com/|repos/)([A-Za-z0-9-]+)/([A-Za-z0-9._-]+)/(?:issues|pulls?)/([0-9]{1,6})(?![0-9])")
DEFAULT_REPOS = ("t0m0h1r0/ccd-two-phase", "t0m0h1r0/ai-research-harness")
MAX_FILE = 2 * 1024 * 1024
GQL = ("query($id:ID!){node(id:$id){... on IssueComment{createdAt userContentEdits(first:100)"
       "{totalCount nodes{editedAt deletedAt diff}}}}}")


class Bad(Exception):
    """読めない（GitHub の失敗・形の違い）。"""


def when(s: str) -> dt.datetime:
    try:
        t = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except (ValueError, AttributeError) as e:
        raise Bad(f"時刻が読めない：{s!r}") from e
    if t.tzinfo is None:
        raise Bad(f"時刻に時差が無い：{s!r}")
    return t


def gh_json(args: list[str]) -> Any | None:
    """gh の答えの JSON。404 は None、ほかの失敗は Bad。"""
    p = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=60)
    if p.returncode != 0:
        if "Not Found" in p.stderr or "HTTP 404" in p.stderr:
            return None
        raise Bad("gh が失敗した（" + " ".join(args[:2])[:80] + "）")
    try:
        return json.loads(p.stdout)
    except json.JSONDecodeError as e:
        raise Bad("gh の答えが読めない") from e


class GitHub:
    """読むだけ。同じ物は 1 回だけ引く。"""

    def __init__(self, repos: tuple[str, ...], call: Callable[[list[str]], Any] = gh_json):
        self.repos, self.call, self.cache = repos, call, {}

    def _get(self, key: tuple, args: list[str]) -> Any | None:
        if key not in self.cache:
            self.cache[key] = self.call(args)
        return self.cache[key]

    def comment(self, cid: str, repo: str | None = None) -> tuple[str, dict] | None:
        for r in ([repo] if repo else self.repos):
            d = self._get(("c", r, cid), ["api", f"repos/{r}/issues/comments/{cid}"])
            if d is not None:
                if not isinstance(d, dict) or "created_at" not in d:
                    raise Bad(f"コメント {cid} の答えの形が違う")
                return r, d
        return None

    def issue(self, repo: str, num: str) -> dict | None:
        d = self._get(("i", repo, num), ["api", f"repos/{repo}/issues/{num}"])
        if d is not None and (not isinstance(d, dict) or "created_at" not in d):
            raise Bad(f"#{num} の答えの形が違う")
        return d

    def version_at(self, d: dict, cut: dt.datetime) -> str:
        """切り出しの時刻の版の本文。"""
        if when(d.get("updated_at") or d["created_at"]) <= cut:
            return d.get("body") or ""
        g = self._get(("e", d.get("node_id")), ["api", "graphql", "-f", f"query={GQL}", "-f", f"id={d.get('node_id')}"])
        try:
            e = g["data"]["node"]["userContentEdits"]
            nodes, total = e["nodes"], e["totalCount"]
        except (TypeError, KeyError) as x:
            raise Bad("編集の履歴の答えの形が違う") from x
        if total == 0:
            return d.get("body") or ""                  # 編集されていない（updated_at は編集の外の事で動いた）
        if total > len(nodes):
            raise Bad(f"編集の履歴が 100 を超える（{total}）")
        old = [n for n in nodes if when(n["editedAt"]) <= cut]
        if not old:
            raise Bad("切り出しの時刻の版が編集の履歴に無い")
        best = max(old, key=lambda n: when(n["editedAt"]))
        if best.get("deletedAt") or best.get("diff") is None:
            raise Bad("切り出しの時刻の版が消されている")
        return best["diff"]


def _lines(s: str) -> list[str]:
    return [ln.rstrip() for ln in s.replace("\r\n", "\n").split("\n")]


def same_text(a: str, b: str) -> bool:
    x, y = _lines(a), _lines(b)
    while x and not x[-1]:
        x.pop()
    while y and not y[-1]:
        y.pop()
    return x == y


def norm(s: str) -> str:
    return unicodedata.normalize("NFKC", s).casefold()


def walk(root: str) -> tuple[list[str], list[str]]:
    """(読むファイルの相対の場所, 置き方の外れ)。"""
    files, bad = [], []
    for name in sorted(os.listdir(root)):
        if name not in TOP:
            bad.append(f"{name}：一番上に置けない（{'・'.join(TOP)} だけ）")
    for dirpath, dirnames, filenames in os.walk(root):
        for n in sorted(dirnames):
            if os.path.islink(os.path.join(dirpath, n)):
                bad.append(f"{os.path.relpath(os.path.join(dirpath, n), root)}：リンク")
        dirnames.sort()                                   # os.walk はリンクの場所に入らない
        for n in sorted(filenames):
            p = os.path.join(dirpath, n)
            rel = os.path.relpath(p, root)
            if rel.split(os.sep)[0] not in TOP:
                continue
            if os.path.islink(p) or not os.path.isfile(p):
                bad.append(f"{rel}：リンクか通常でない物")
            elif os.path.getsize(p) > MAX_FILE:
                bad.append(f"{rel}：大きすぎる")
            else:
                files.append(rel)
    return files, bad


def issue_refs(text: str, repos: tuple[str, ...]) -> list[tuple[str | None, str]]:
    """本文の Issue・PR の参照（裸の #番号・repo#番号・owner/repo#番号・URL と API の /issues|pull|pulls/番号）を、
    (照らすリポジトリ, 番号) の組に。--repo に無いリポジトリは None（照らせない）。"""
    by_name = {r.split("/")[-1]: r for r in repos}
    found: set[tuple[str | None, str]] = {(repos[0], n) for n in ISSUE.findall(text)}
    for owner, name, num in REPO_ISSUE.findall(text):
        full = f"{owner}/{name}" if owner else by_name.get(name)
        found.add((full if full in repos else None, num))
    for owner, name, num in URL_ISSUE.findall(text):
        full = f"{owner}/{name}"
        found.add((full if full in repos else None, num))
    return sorted(found, key=lambda t: (t[0] or "", int(t[1])))


def check(root: str, cut: dt.datetime, gh: GitHub, forbid: list[str]) -> tuple[list[str], int, int]:
    """(結果の行, 外れと読めないの数, コメントでない数の数)。行には材料の文も答えの語も入れない。"""
    out, bad_n, other = [], 0, 0
    files, bad = walk(root)
    for b in bad:
        out.append(f"- 外れ：{b}")
    bad_n += len(bad)
    words = [norm(w) for w in forbid if w.strip()]
    for rel in files:
        try:
            with open(os.path.join(root, rel), encoding="utf-8") as f:
                text = f.read()
        except UnicodeDecodeError:
            out.append(f"- 外れ：{rel}：UTF-8 の文でない")
            bad_n += 1
            continue
        probs: list[str] = []
        m = NAMED.fullmatch(os.path.basename(rel))
        try:
            if m:
                hit = None
                for r in gh.repos:
                    if r.split("/")[-1] == m["repo"]:
                        hit = gh.comment(m["cid"], r)
                        break
                else:
                    probs.append(f"名のリポジトリ {m['repo']} は --repo に無い")
                if hit is None and not probs:
                    probs.append("名のコメントが無い")
                elif hit:
                    _, d = hit
                    if not str(d.get("issue_url", "")).endswith(f"/issues/{m['num']}"):
                        probs.append(f"名のコメントは #{m['num']} の物でない")
                    elif when(d["created_at"]) > cut:
                        probs.append("名のコメントが切り出しの時刻より後に作られた")
                    else:
                        ver = gh.version_at(d, cut)
                        if rel.split(os.sep)[0] == "src":
                            if not same_text(text, ver):
                                probs.append("写しが切り出しの時刻の版と違う")
                        else:
                            have = set(_lines(ver))
                            miss = [i for i, ln in enumerate(_lines(text), 1) if ln.strip() and ln not in have]
                            if miss:
                                probs.append("抜き出しの行が切り出しの時刻の版に無い（" + "・".join(map(str, miss[:10])) + " 行）")
            url_ids = set(CID_URL.findall(text))
            for cid in sorted(set(CID.findall(text)) | url_ids):
                hit = gh.comment(cid)
                if hit is None and cid in url_ids:
                    probs.append(f"参照したコメント {cid} が照らし元のリポジトリに無い")
                elif hit is None:
                    other += 1
                elif when(hit[1]["created_at"]) > cut:
                    probs.append(f"後のコメントの ID を参照（{cid}）")
            for repo, num in issue_refs(text, gh.repos):
                if repo is None:
                    probs.append(f"照らせないリポジトリの #{num} を参照（--repo に無い）")
                    continue
                d = gh.issue(repo, num)
                if d is None:
                    probs.append(f"{repo}#{num} が無い")
                elif when(d["created_at"]) > cut:
                    probs.append(f"{repo}#{num} が切り出しの時刻より後に作られた")
        except Bad as e:
            probs.append(f"読めない：{e}")
        if words:
            low = [norm(ln) for ln in text.split("\n")]
            rows = sorted({i for i, ln in enumerate(low, 1) for w in words if w in ln})
            if rows:
                probs.append("答えの語の一覧に当たる（" + "・".join(map(str, rows[:20])) + " 行）")
        if probs:
            bad_n += 1
            out.append(f"- 外れ：{rel}：" + "；".join(probs))
        else:
            out.append(f"- 合：{rel}")
    return out, bad_n, other


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="#201 の課題の材料の切り出しの確かめ")
    ap.add_argument("task")
    ap.add_argument("--cutoff", required=True)
    ap.add_argument("--forbid")
    ap.add_argument("--repo", action="append")
    a = ap.parse_args(argv)
    try:
        cut = when(a.cutoff)
    except Bad as e:
        print(f"== 止めた：{e}", file=sys.stderr)
        return 2
    if not os.path.isdir(a.task) or os.path.islink(a.task):
        print("== 止めた：課題の場所が無い", file=sys.stderr)
        return 2
    forbid: list[str] = []
    if a.forbid:
        try:
            with open(a.forbid, encoding="utf-8") as f:
                forbid = [ln.strip() for ln in f if ln.strip()]
        except (OSError, UnicodeDecodeError):
            print("== 止めた：答えの語の一覧が読めない", file=sys.stderr)
            return 2
        if not forbid:
            print("== 止めた：答えの語の一覧が空", file=sys.stderr)
            return 2
    lines, bad, other = check(a.task, cut, GitHub(tuple(a.repo or DEFAULT_REPOS)), forbid)
    for ln in lines:
        print(ln)
    print(f"== 結果 {len(lines)} 行・外れと読めない {bad}・"
          f"コメントでない数 {other}・答えの語 {len(forbid)} 語で照らした")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
