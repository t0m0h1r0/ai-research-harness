#!/usr/bin/env python3
"""merge の前の機械の確かめ（研究のリポジトリ #180 の F 7347809305 の 3 の、基盤の側）。

    python3 tools/ops/check_merge_ready.py <PR 番号> [--repo owner/name] [--merge]

次の全てを満たす時だけ終了 0（merge してよい）。どれかが違えば終了 1 で、理由を出す（merge しない）：
- PR が開いていて、base が main。
- `needs:` で始まるラベルが残っていない。
- 開いている「問題」の票の止める範囲に当たらない（problems.py。票が読めない時も止める）。
- 今の head の CI の検査 `unit`（GitHub Actions の物）が在り、その全部が終わって success（失敗・走行中・読めない・検査が無いは、どれも断る）。
- C（先頭が【C）と E（先頭が【E）の、持ち主・協力者（OWNER・MEMBER・COLLABORATOR）が書いた**判定のコメント**
  （本文のどこかに「判定」の語か 7 字以上のハッシュがある物。無い物＝引き継ぎの連絡は数えない）のうち、時刻で最新の物が：
  - **1 行目だけ**を読み、1 行目の最初の `判定：` の直後の語（間の太字の印・空白は許す）が `OK` で、その後に閉じの
    `**` と空白があってよく、続くのが行末か「（」「(」「。」のどれか（＝OK）。「、」「`」・語が続けば読めない。
    要修正・不成立・NG・差し戻し・保留・取り下げ は NG。ほか
    （「OK ではない」「OK ただし…」、1 行目に `判定：` が無い）は「読めない」で、OK でない（安全な側に止まる）。
  - **1 行目に**今の head のコミットの短いハッシュ（7 字以上、head の頭からの一致）がある。
  書式（F の #137 7348018349）：C・E は 1 行目に `判定：OK` か `判定：要修正` と head の 7 字を書く。
  研究のリポジトリの tools/ops/merge_check.py（#501）と同じ規則。読みの実装は tools/ops/verdict.py（CI と共通）。
  編集された判定のコメントは、読めない＝OK でない（新しいコメントで取り直す）。
  レビューを頼んだ後の push は、OK の取り直しが要る。
既定は読み取りだけ（gh api の読み）。確かめた head の完全な SHA を出す。`--merge` の時だけ、全てを満たせば、
確かめた完全な SHA を取り直さずに `gh pr merge --match-head-commit` に渡す（確かめの後の push は GitHub が拒む）。
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import problems  # noqa: E402
from verdict import DESK, HANDOVER, HEX, JUDGE, NG_RE, OK_RE, REVIEWERS, TRUSTED, api_reader, approvals, changed_paths, first_line, judge, verdict, word  # noqa: E402,F401,E501
# 読みの規則は verdict.py の 1 つの実装（CI と同じ。B その 34 の 4：2 つの実装を作らない）


def _gh(path: str) -> object:
    p = subprocess.run(["gh", "api", "--paginate", path], capture_output=True, text=True, timeout=120)
    if p.returncode != 0:
        raise RuntimeError(f"gh api の失敗（終了 {p.returncode}）")
    return json.loads(p.stdout)                 # gh の --paginate は 1 つの配列にして出す（E の軽微 1：手でつながない）


def unit_refusal(gh, repo: str, sha: str) -> str | None:
    """head の検査 `unit` が success と言えなければ、その理由。言えれば None。読めない形は全て理由にする。"""
    try:
        got = gh(f"repos/{repo}/commits/{sha}/check-runs?check_name=unit&filter=latest&per_page=100")
        runs = got["check_runs"]
        if not isinstance(runs, list) or got["total_count"] != len(runs):
            return "unit の結果が読めない（一覧が欠けている）"
        mine = [r for r in runs if r["name"] == "unit" and r["head_sha"] == sha and r["app"]["slug"] == "github-actions"]
        states = [(r["status"], r["conclusion"]) for r in mine]
    except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired, KeyError, TypeError) as e:
        return f"unit の結果が読めない（{type(e).__name__}）"
    if not states:
        return "head に unit の検査が無い"
    if any(s != "completed" for s, _ in states):
        return "unit が走行中（終わっていない）"
    if any(c != "success" for _, c in states):
        return "unit が success でない"
    return None


def main(argv: list[str], gh=None, run=None) -> int:
    gh, run = gh or _gh, run or subprocess.run
    if not argv or not argv[0].isdigit():
        print("使い方：check_merge_ready.py <PR 番号> [--repo owner/name] [--merge | --approvals <文のファイルの道>]", file=sys.stderr)
        return 2
    n = argv[0]
    repo = argv[argv.index("--repo") + 1] if "--repo" in argv else "t0m0h1r0/ai-research-harness"
    try:
        pr = gh(f"repos/{repo}/pulls/{n}")
        comments = gh(f"repos/{repo}/issues/{n}/comments?per_page=100")
        files = changed_paths(gh(f"repos/{repo}/pulls/{n}/files?per_page=100"))   # 要る監修を場所から決める（改名は元も）
    except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired, KeyError, TypeError) as e:
        print(f"PR {n}：確かめられない（{e}）。merge しない")
        return 1
    if "--approvals" in argv:                                   # 利用者に渡す文の承認の一致（#1 G 7527691127 の 1）。merge しない
        path = argv[argv.index("--approvals") + 1] if argv.index("--approvals") + 1 < len(argv) else ""
        sha = (pr.get("head") or {}).get("sha") or ""
        try:
            got = gh(f"repos/{repo}/contents/{path}?ref={sha}")
            fsha = hashlib.sha256(base64.b64decode(got["content"])).hexdigest()
        except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired, KeyError, TypeError) as e:
            print(f"PR {n}：文のファイルが読めない（{type(e).__name__}）")
            return 1
        ok, lines = approvals(comments, sha, fsha, str((pr.get('head') or {}).get('ref') or ''), files, api_reader(gh, repo))
        for l in lines:
            print(f"PR {n}：{l}")
        print(f"PR {n}：{'・'.join([*DESK.reviewers, '/'.join(DESK.team.duty('merge').upper())]) + ' が同じ本文（SHA-256 の全桁）を名指す' if ok else 'そろっていない（流さない・渡さない）'}")
        return 0 if ok else 1
    ok, lines = judge(pr, comments, files=files, env=dict(os.environ), reader=api_reader(gh, repo))
    held = problems.stops(repo.split("/")[-1], int(n), pr.get("body") or "", (pr.get("head") or {}).get("ref"), files, gh, problems.bosses())
    ok = ok and not held
    lines += held                                               # 開いている「問題」の票の止める範囲（#304）
    sha = (pr.get("head") or {}).get("sha") or ""
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        ok = False
        lines.append("head の完全な SHA が読めない")
    else:
        red = unit_refusal(gh, repo, sha)
        if red:
            ok = False
            lines.append(red)
    names = [l.get("name") for l in pr.get("labels") or [] if isinstance(l, dict)]
    if all(verdict(comments, p, sha)[0] for p in DESK.reviewers.values()) and not (
            any(f"owner:{r}" in names for r in DESK.team.duty("merge")) and "status:decision" in names):     # 判定を書いた役割が、その場で見る（#1 G 7527691127 の 2）
        lines.append(HANDOVER)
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
