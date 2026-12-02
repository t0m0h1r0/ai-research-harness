#!/usr/bin/env python3
"""merge の前の機械の確かめ（研究のリポジトリ #180 の F 7347809305 の 3 の、基盤の側）。

    python3 tools/ops/check_merge_ready.py <PR 番号> [--repo owner/name] [--merge]

次の全てを満たす時だけ終了 0（merge してよい）。どれかが違えば終了 1 で、理由を出す（merge しない）：
- PR が開いていて、base が main。
- `needs:` で始まるラベルが残っていない。
- C（先頭が【C）と E（先頭が【E）の、持ち主・協力者（OWNER・MEMBER・COLLABORATOR）が書いた**判定のコメント**
  （本文のどこかに「判定」の語か 7 字以上のハッシュがある物。無い物＝引き継ぎの連絡は数えない）のうち、時刻で最新の物が：
  - **1 行目だけ**を読み、1 行目の最初の `判定：` の直後の語（間の太字の印・空白は許す）が `OK` で、その後に閉じの
    `**` と空白があってよく、続くのが行末か「（」「(」「。」のどれか（＝OK）。「、」「`」・語が続けば読めない。
    要修正・不成立・NG・差し戻し・保留・取り下げ は NG。ほか
    （「OK ではない」「OK ただし…」、1 行目に `判定：` が無い）は「読めない」で、OK でない（安全な側に止まる）。
  - **1 行目に**今の head のコミットの短いハッシュ（7 字以上、head の頭からの一致）がある。
  書式（F の #137 7348018349）：C・E は 1 行目に `判定：OK` か `判定：要修正` と head の 7 字を書く。
  研究のリポジトリの tools/ops/merge_check.py（#501）と同じ規則（コードは写さない。規則を同じにする）。
  レビューを頼んだ後の push は、OK の取り直しが要る。
既定は読み取りだけ（gh api の読み）。確かめた head の完全な SHA を出す。`--merge` の時だけ、全てを満たせば、
確かめた完全な SHA を取り直さずに `gh pr merge --match-head-commit` に渡す（確かめの後の push は GitHub が拒む）。
"""

from __future__ import annotations

import json
import re
import subprocess
import sys

REVIEWERS = {"C": "【C", "E": "【E"}
TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}        # 公開のリポジトリ：誰でも【C…と書けるので、書き手を限る（E の重要 2）
JUDGE = re.compile(r"判定[：:][\s*]*(.*)")                 # 1 行目の最初の「判定：」の直後
HEX = re.compile(r"(?<![0-9a-fA-F])[0-9a-f]{7,40}(?![0-9a-fA-F])")
OK_RE = re.compile(r"^OK(?:\*\*)?\s*(?:$|[（(。])")       # 研究側 #501（8a0f943）と同じ：「、」「*」「`」・語は読めない
NG_RE = re.compile(r"^(要修正|不成立|NG|差し戻し|保留|取り下げ)")


def first_line(body: str) -> str:
    return (body or "").lstrip().split("\n", 1)[0]


def word(body: str) -> str | None:
    """ok・ng・unread（読めない＝OK でない）・None（判定のコメントでない：「判定」の語もハッシュも無い）。"""
    body = body or ""
    if "判定" not in body and not HEX.search(body):
        return None
    m = JUDGE.search(first_line(body))
    if not m:
        return "unread"
    if OK_RE.match(m.group(1)):
        return "ok"
    return "ng" if NG_RE.match(m.group(1)) else "unread"


def verdict(comments: list[dict], prefix: str, head: str) -> tuple[bool, str]:
    """その書き手の、時刻で最新の判定のコメントが ok で、1 行目で今の head を名指すか（引き継ぎの連絡は選ばない）。"""
    mine = [c for c in comments if (c.get("body") or "").lstrip().startswith(prefix)
            and c.get("author_association") in TRUSTED and word(c.get("body") or "") is not None]
    if not mine:
        return False, "判定のコメント（持ち主・協力者の書いた物）が無い"
    last = max(mine, key=lambda c: c.get("created_at", ""))
    w = word(last["body"])
    if w != "ok":
        return False, f"最新の判定が OK でない（{'読めない' if w == 'unread' else 'NG'}）"
    names = HEX.findall(first_line(last["body"]).lower())
    if not any(head.lower().startswith(n) for n in names):
        return False, f"最新の OK の 1 行目が今の head（{head[:7]}）を名指していない"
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


def main(argv: list[str], gh=None, run=None) -> int:
    gh, run = gh or _gh, run or subprocess.run
    if not argv or not argv[0].isdigit():
        print("使い方：check_merge_ready.py <PR 番号> [--repo owner/name] [--merge]", file=sys.stderr)
        return 2
    n = argv[0]
    repo = argv[argv.index("--repo") + 1] if "--repo" in argv else "t0m0h1r0/ai-research-harness"
    try:
        pr = gh(f"repos/{repo}/pulls/{n}")
        comments = gh(f"repos/{repo}/issues/{n}/comments?per_page=100")
    except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired) as e:
        print(f"PR {n}：確かめられない（{e}）。merge しない")
        return 1
    ok, lines = judge(pr, comments)
    sha = (pr.get("head") or {}).get("sha") or ""
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        ok = False
        lines.append("head の完全な SHA が読めない")
    for l in lines:
        print(f"PR {n}：{l}")
    print(f"PR {n}：確かめた head（完全な SHA）：{sha}")
    print(f"PR {n}：{'merge してよい' if ok else 'merge しない'}")
    if not ok or "--merge" not in argv:
        return 0 if ok else 1
    # 確かめた完全な SHA を、取り直さずにそのまま渡す（F 7348321067 の (a)）。確かめの後に push があれば GitHub が拒む
    p = run(["gh", "pr", "merge", n, "--repo", repo, "--merge", "--match-head-commit", sha],
            capture_output=True, text=True, timeout=120)
    if p.returncode != 0:
        print(f"PR {n}：merge が拒まれた（終了 {p.returncode}）：{(p.stderr or '').strip()[:300]}")
        return 1
    print(f"PR {n}：{sha} を merge した")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
