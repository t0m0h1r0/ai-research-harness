#!/usr/bin/env python3
"""Issue・PR を、要る欄と「前回の後のコメントだけ」に絞って読む（B の harness #65 その 38 の順 2。F 7351751252 の 2 (a)）。

    python3 tools/ops/ghview.py <番号> [--repo owner/name] [--all] [--full] [--max N] [--seen FILE] [--out DIR]

- 出すのは、題・状態・ラベル・（PR なら）head の完全な SHA・base・マージの状態と、**前回この道具で読んだ後のコメントだけ**
  （読んだ所は --seen のファイルに、リポジトリと番号ごとに最後のコメントの id で覚える。--all で全てを出す）。
- 各コメントは、書き手の印（先頭の【…】）・時刻・id・1 行目と、本文の頭 --max 字（既定 600）。長い本文は切り詰め、
  **切り詰めた印**（全文の字数）を必ず付ける。全文が要る時は --full か、--out に書いたファイルを読む。
- 失敗の行（要修正・NG・ABORT・FAIL・Error・Traceback を含む行）は、切り詰めの外でも、本文の頭の後に必ず出す（落とさない）。
- 本文の全体は --out の場所（既定は一時の場所）のファイルに書き、その場所を出す。読み取りだけ（gh api）。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile

FAIL_RE = re.compile(r"要修正|不成立|\bNG\b|ABORT|FAIL|Error|Traceback|差し戻し")
DEFAULT_SEEN = os.path.expanduser("~/.cache/arh-ghview/seen.json")


def gh_api(path: str) -> object:
    p = subprocess.run(["gh", "api", "--paginate", path], capture_output=True, text=True, timeout=120)
    if p.returncode != 0:
        raise RuntimeError(f"gh api の失敗（終了 {p.returncode}）：{p.stderr.strip()[:200]}")
    return json.loads(p.stdout)


def who(body: str) -> str:
    m = re.match(r"\s*(【[^】]{1,20}】)", body or "")
    return m.group(1) if m else "（印なし）"


def comment_text(c: dict, maxlen: int, full: bool) -> list[str]:
    body = (c.get("body") or "").strip()
    first = body.split("\n", 1)[0]
    edited = " 編集あり" if c.get("updated_at") and c.get("updated_at") != c.get("created_at") else ""
    out = [f"--- {who(body)} {c.get('created_at', '')} id={c.get('id')}{edited}", first if full else first[:maxlen]]
    rest = body[len(first):].lstrip("\n")
    if full:
        if rest:
            out.append(rest)
        return out
    if rest:
        head = rest[:max(0, maxlen - len(first))]
        if head:
            out.append(head)
        if len(body) > maxlen:
            fails = [l for l in rest[len(head):].splitlines() if FAIL_RE.search(l)]
            for l in fails[:10]:
                out.append(f"  ！{l.strip()[:200]}")
            if len(fails) > 10:
                out.append(f"  ！（失敗の行がほかに {len(fails) - 10} 行）")
            out.append(f"  （切り詰めた：全文 {len(body)} 字。--full か、出力のファイルで全文）")
    return out


def view(n: int, repo: str, comments: list[dict], issue: dict, pr: dict | None, seen: dict | None,
         show_all: bool, maxlen: int, full: bool) -> tuple[list[str], dict | None]:
    """seen：前回の {"id": 最後のコメントの id, "updated": 最も新しい更新の時刻}。前回より前のコメントでも、
    その後に編集された物は出す（E の #141 の軽微）。"""
    seen_id = (seen or {}).get("id")
    seen_up = (seen or {}).get("updated")                    # 古い形には無い：その時は編集で選ばない
    labels = ",".join(l["name"] for l in issue.get("labels", []))
    lines = [f"#{n} {issue.get('title', '')}", f"状態={issue.get('state')} ラベル={labels or '（なし）'}"]
    if pr is not None:
        lines.append(f"PR：head={pr['head']['sha']} base={pr['base']['ref']} マージ済み={bool(pr.get('merged_at'))} "
                     f"mergeable={pr.get('mergeable_state') or pr.get('mergeable')}")
    new = [c for c in comments if show_all or seen_id is None or c["id"] > seen_id
           or (seen_up is not None and (c.get("updated_at") or "") > seen_up)]
    if seen_id is not None and not show_all:
        lines.append(f"前回の後のコメント：{len(new)} 件（全 {len(comments)} 件）")
    else:
        lines.append(f"コメント：{len(new)} 件")
    for c in new:
        lines += comment_text(c, maxlen, full)
    if not comments:
        return lines, seen
    return lines, {"id": max(c["id"] for c in comments),
                   "updated": max(c.get("updated_at") or c.get("created_at") or "" for c in comments)}


def load_seen(path: str) -> dict:
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_seen(path: str, data: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def main(argv: list[str], api=None) -> int:
    api = api or gh_api
    args = list(argv)
    if not args or not args[0].isdigit():
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2

    def opt(name, default=None):
        if name in args:
            i = args.index(name)
            return args[i + 1]
        return default
    n = int(args[0])
    repo = opt("--repo", "t0m0h1r0/ai-research-harness")
    maxlen = int(opt("--max", "600"))
    seen_path = opt("--seen", DEFAULT_SEEN)
    out_dir = opt("--out")
    show_all, full = "--all" in args, "--full" in args
    key = f"{repo}#{n}"
    seen = load_seen(seen_path)
    try:
        issue = api(f"repos/{repo}/issues/{n}")
        comments = api(f"repos/{repo}/issues/{n}/comments?per_page=100")
        pr = api(f"repos/{repo}/pulls/{n}") if "pull_request" in issue else None
    except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired) as e:
        print(f"読めない（{e}）")
        return 1
    prev = seen.get(key)
    if isinstance(prev, int):                                  # 古い形（id だけ）
        prev = {"id": prev}
    lines, last = view(n, repo, comments, issue, pr, prev, show_all, maxlen, full)
    d = out_dir or tempfile.mkdtemp(prefix="arh-ghview-")
    os.makedirs(d, exist_ok=True)
    fp = os.path.join(d, f"{repo.replace('/', '_')}_{n}.json")
    with open(fp, "w") as f:
        json.dump({"issue": issue, "pr": pr, "comments": comments}, f, ensure_ascii=False)
    print("\n".join(lines))
    print(f"（全文：{fp}）")
    if last is not None:
        seen[key] = last
        save_seen(seen_path, seen)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
