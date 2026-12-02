#!/usr/bin/env python3
"""merge の前の機械の確かめ（研究のリポジトリ #180 の F 7347809305 の 3 の、基盤の側）。

    python3 tools/ops/check_merge_ready.py <PR 番号> [--repo owner/name]

次の全てを満たす時だけ終了 0（merge してよい）。どれかが違えば終了 1 で、理由を出す（merge しない）：
- PR が開いていて、base が main。
- `needs:` で始まるラベルが残っていない。
- C（先頭が【C）と E（先頭が【E）の、**持ち主・協力者が書いた、`判定：` のある、時刻で最新のコメント**で、
  **本文の最初の `判定：` の直後の語が OK**（「OK ではない」等の打ち消しが続かない）で、**同じ行に今の head の
  コミットの短いハッシュ（頭 7 字以上）がある**。`判定：` の無いコメント（経過の連絡）は判定に数えない。
  書式（F の #137 7348018349）：C・E は `判定：OK` か `判定：要修正` と、同じ行に head の 7 字を書く。この書式に
  合わない文は OK と数えない（安全な側に止まる）。研究のリポジトリの merge の道具と同じ規則（コードは写さない）。
  レビューを頼んだ後の push は、OK の取り直しが要る。
読み取りだけ（gh api の読み）。merge はしない。
"""

from __future__ import annotations

import json
import re
import subprocess
import sys

REVIEWERS = {"C": "【C", "E": "【E"}
TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}        # 公開のリポジトリ：誰でも【C…と書けるので、書き手を限る（E の重要 2）
VERDICT = re.compile(r"判定[：:][ \t]*\**[ \t]*([^\s*（(。、，,：:`]+)")   # 本文の最初の「判定：」の直後の語
NEG_AFTER = re.compile(r"^\**[ \t]*(では|じゃ|で|に)?(な[いくかし]|ありません|なる前)")   # 「OK ではない」「OK になる前」


def word(body: str) -> tuple[str | None, str]:
    """(判定, その行)。判定は ok・ng（OK 以外の語、打ち消しの続く OK）・None（`判定：` が無い＝判定のコメントでない）。"""
    m = VERDICT.search(body or "")
    if not m:
        return None, ""
    a = body.rfind("\n", 0, m.start()) + 1
    b = body.find("\n", m.end())
    line = body[a:] if b < 0 else body[a:b]
    ok = m.group(1) == "OK" and not NEG_AFTER.match(body[m.end():len(line) + a])
    return ("ok" if ok else "ng"), line


def verdict(comments: list[dict], prefix: str, head: str) -> tuple[bool, str]:
    """その書き手の、`判定：` のある時刻で最新のコメントが ok で、同じ行で今の head を名指すか（経過の連絡は選ばない）。"""
    mine = [c for c in comments if (c.get("body") or "").startswith(prefix)
            and c.get("author_association") in TRUSTED and word(c.get("body") or "")[0] is not None]
    if not mine:
        return False, "判定のコメント（`判定：` のある、持ち主・協力者の書いた物）が無い"
    last = max(mine, key=lambda c: c.get("created_at", ""))
    w, line = word(last["body"])
    if w != "ok":
        return False, "最新の判定が OK でない"
    names = set(re.findall(r"(?<![0-9A-Za-z])[0-9a-f]{7,40}(?![0-9A-Za-z])", line))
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
    return json.loads(p.stdout)                 # gh の --paginate は 1 つの配列にして出す（E の軽微 1：手でつながない）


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
