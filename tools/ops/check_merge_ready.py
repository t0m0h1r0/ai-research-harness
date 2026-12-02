#!/usr/bin/env python3
"""merge の前の機械の確かめ（研究のリポジトリ #180 の F 7347809305 の 3 の、基盤の側）。

    python3 tools/ops/check_merge_ready.py <PR 番号> [--repo owner/name]

次の全てを満たす時だけ終了 0（merge してよい）。どれかが違えば終了 1 で、理由を出す（merge しない）：
- PR が開いていて、base が main。
- `needs:` で始まるラベルが残っていない。
- C（先頭が【C）と E（先頭が【E）の**それぞれの最新のコメント**が、判定の OK を含み（「要修正」を含まない）、
  **今の head のコミットの短いハッシュ（頭 7 字以上）を名指している**。レビューを頼んだ後の push は、OK の取り直しが要る。
読み取りだけ（gh api の読み）。merge はしない。
"""

from __future__ import annotations

import json
import re
import subprocess
import sys

REVIEWERS = {"C": "【C", "E": "【E"}


def verdict(comments: list[dict], prefix: str, head: str) -> tuple[bool, str]:
    mine = sorted((c for c in comments if (c.get("body") or "").startswith(prefix)), key=lambda c: c.get("created_at", ""))
    if not mine:
        return False, "コメントが無い"
    body = mine[-1].get("body") or ""
    first = body.split("\n", 1)[0]
    if "要修正" in first or "OK" not in body:
        return False, "最新のコメントが OK でない"
    names = set(re.findall(r"\b[0-9a-f]{7,40}\b", body))
    if not any(head.startswith(n) for n in names):
        return False, f"最新の OK が今の head（{head[:7]}）を名指していない"
    return True, f"最新の OK が今の head（{head[:7]}）を名指す"


def judge(pr: dict, comments: list[dict]) -> tuple[bool, list[str]]:
    lines, ok = [], True
    if pr.get("state") != "open":
        ok = False
        lines.append(f"PR が開いていない（{pr.get('state')}）")
    if (pr.get("base") or {}).get("ref") != "main":
        ok = False
        lines.append("base が main でない")
    needs = [l["name"] for l in pr.get("labels", []) if l.get("name", "").startswith("needs:")]
    if needs:
        ok = False
        lines.append("needs のラベルが残る：" + "、".join(needs))
    head = (pr.get("head") or {}).get("sha") or ""
    for who, prefix in REVIEWERS.items():
        good, why = verdict(comments, prefix, head)
        ok = ok and good
        lines.append(f"{who}：{why}")
    return ok, lines


def _gh(path: str) -> object:
    p = subprocess.run(["gh", "api", "--paginate", path], capture_output=True, text=True, timeout=120)
    if p.returncode != 0:
        raise RuntimeError(f"gh api の失敗（終了 {p.returncode}）")
    txt = p.stdout.strip()
    if txt.startswith("[") and "][" in txt.replace("]\n[", "]["):     # --paginate の配列の連結
        txt = "[" + txt.replace("]\n[", ",").replace("][", ",")[1:]
    return json.loads(txt)


def main(argv: list[str]) -> int:
    if not argv or not argv[0].isdigit():
        print("使い方：check_merge_ready.py <PR 番号> [--repo owner/name]", file=sys.stderr)
        return 2
    n = argv[0]
    repo = argv[argv.index("--repo") + 1] if "--repo" in argv else "t0m0h1r0/ai-research-harness"
    try:
        pr = _gh(f"repos/{repo}/pulls/{n}")
        comments = _gh(f"repos/{repo}/issues/{n}/comments?per_page=100")
    except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired) as e:
        print(f"PR {n}：確かめられない（{e}）。merge しない")
        return 1
    ok, lines = judge(pr, comments)
    for l in lines:
        print(f"PR {n}：{l}")
    print(f"PR {n}：{'merge してよい' if ok else 'merge しない'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
