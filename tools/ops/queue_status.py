#!/usr/bin/env python3
"""F の定型の確かめを 1 回の読みにまとめる（B の harness #65 その 38 の順 5。F 7351751252 の 2 (b)）。読み取りだけ。

    python3 tools/ops/queue_status.py [--repo owner/name] [--stale-hours H] [--stages N,N]

開いている Issue・PR を 1 行ずつ出す（PR が先）。PR は、C・E の判定（tools/ops/verdict.py の読み。手の道具と同じ 7 字以上）と、
次の印を付ける。判断は F に残す（この道具はマージしない・ラベルを変えない）。
- `マージ可`：C・E の最新の判定が今の head を名指す OK で、`needs:` が無く、base が main。
- `ラベル：needs:c が残るが C は OK` など：判定とラベルが食い違う（外し忘れ・付け忘れ）。
- `ラベル：owner が 0／2 以上`、`status:review なのに needs が無い`。
- `止まっている（H 時間）`：最後の更新から --stale-hours（既定 6）より長い。
- `F 待ち（N 分）`：`マージ可` の PR で、C・E の OK がそろってからの経過（F の承認・マージの遅れを見える形に。研究の側の
  #422 の記録：F の遅れの 3 回目、F の頼み）。
- 試験用のホストの段の Issue（--stages、既定は基盤の #128）：最新の段の本文（先頭が【G、1 行目に「本文」、```bash の区画）
  について、C・E の OK（1 行目で本文のコメントの番号か、コメント全体の SHA-256 の頭 12 字以上を名指す）がそろい、
  F の「承認します」（同じく名指す）が無ければ `段の本文 <番号>：C・E は OK、F の承認が無い（N 分）`、そろっていなければ
  `判定待ち（C・E）`。承認があれば何も出さない。
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from verdict import HEX, REVIEWERS, TRUSTED, edited, first_line, judge, verdict, word  # noqa: E402

STAGE_ISSUES = {"t0m0h1r0/ai-research-harness": (128,)}    # 試験用のホストの段を出す Issue（--stages で替える）
APPROVE = "承認します"


def gh_api(path: str) -> object:
    p = subprocess.run(["gh", "api", "--paginate", path], capture_output=True, text=True, timeout=120)
    if p.returncode != 0:
        raise RuntimeError(f"gh api の失敗（終了 {p.returncode}）")
    return json.loads(p.stdout)


def _age_hours(ts: str, now: float) -> float:
    return (now - datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()) / 3600


def _latest(comments: list[dict], prefix: str, names=None) -> dict | None:
    """その書き手（【C など、持ち主・協力者）の、時刻で最新の判定のコメント。names があれば、1 行目がそれに当たる物だけ。"""
    mine = [c for c in comments if (c.get("body") or "").lstrip().startswith(prefix)
            and c.get("author_association") in TRUSTED and word(c.get("body") or "") is not None
            and (names is None or names(first_line(c.get("body") or "")))]
    return max(mine, key=lambda c: c.get("created_at", "")) if mine else None


def _minutes(ts: str, now: float) -> float:
    return _age_hours(ts, now) * 60


def stage_marks(comments: list[dict], now: float) -> list[str]:
    """最新の段の本文の、C・E の判定と F の承認のそろい（読み取りだけ）。"""
    bodies = [c for c in comments if (c.get("body") or "").lstrip().startswith("【G")
              and c.get("author_association") in TRUSTED and "本文" in first_line(c.get("body") or "")
              and "```bash" in (c.get("body") or "")]
    if not bodies:
        return []
    b = max(bodies, key=lambda c: c.get("created_at", ""))
    raw = b.get("body") or ""
    # コメント全体の SHA-256（F・C は gh api --jq .body の出力〔末尾に改行が付く〕で数える。両方を受ける）
    digests = [hashlib.sha256(x.encode("utf-8")).hexdigest() for x in (raw, raw + "\n")]
    bid = str(b.get("id"))

    def names(line: str) -> bool:
        if bid in line:
            return True
        return any(len(h) >= 12 and any(d.startswith(h) for d in digests) for h in HEX.findall(line.lower()))
    later = [c for c in comments if c.get("created_at", "") >= b.get("created_at", "") and c is not b]
    approved = any((c.get("body") or "").lstrip().startswith("【F") and c.get("author_association") in TRUSTED
                   and not edited(c) and APPROVE in first_line(c.get("body") or "")
                   and names(first_line(c.get("body") or "")) for c in later)
    if approved:
        return []
    ok_at = {}
    for who, prefix in REVIEWERS.items():
        last = _latest(later, prefix, names)
        if last is not None and not edited(last) and word(last.get("body") or "") == "ok":
            ok_at[who] = last.get("created_at", "")
    label = f"段の本文 {bid}"
    if len(ok_at) == len(REVIEWERS):
        return [f"{label}：C・E は OK、F の承認が無い（{_minutes(max(ok_at.values()), now):.0f} 分）"]
    return [f"{label}：判定待ち（{'・'.join(w for w in REVIEWERS if w not in ok_at)}）"]


def marks(item: dict, labels: list[str], now: float, stale_h: float, pr: dict | None = None,
          comments: list[dict] | None = None) -> list[str]:
    out = []
    owners = [l for l in labels if l.startswith("owner:")]
    needs = [l for l in labels if l.startswith("needs:")]
    if len(owners) != 1:
        out.append(f"ラベル：owner が {len(owners)}")
    if "status:review" in labels and not needs:
        out.append("ラベル：status:review なのに needs が無い")
    if pr is not None:
        head = pr["head"]["sha"]
        ok, _ = judge(pr, comments or [])
        if ok:
            out.append("マージ可")
            ts = [(_latest(comments or [], p) or {}).get("created_at", "") for p in REVIEWERS.values()]
            if all(ts):
                out.append(f"F 待ち（{_minutes(max(ts), now):.0f} 分）")
        for who, prefix in REVIEWERS.items():
            good, _ = verdict(comments or [], prefix, head)
            lab = f"needs:{who.lower()}"
            if good and lab in needs:
                out.append(f"ラベル：{lab} が残るが {who} は OK")
        both = all(verdict(comments or [], p, head)[0] for p in REVIEWERS.values())
        if both and not needs and not ok:
            out.append("C・E は OK だがマージ可でない（base・状態を見る）")
    age = _age_hours(item.get("updated_at") or item.get("created_at"), now)
    if age > stale_h:
        out.append(f"止まっている（{age:.0f} 時間）")
    return out


def main(argv: list[str], api=None, now: float | None = None) -> int:
    api, now = api or gh_api, now or time.time()
    repo = argv[argv.index("--repo") + 1] if "--repo" in argv else "t0m0h1r0/ai-research-harness"
    stale_h = float(argv[argv.index("--stale-hours") + 1]) if "--stale-hours" in argv else 6.0
    stages = (tuple(int(x) for x in argv[argv.index("--stages") + 1].split(",") if x.strip())
              if "--stages" in argv else STAGE_ISSUES.get(repo, ()))
    try:
        items = api(f"repos/{repo}/issues?state=open&per_page=100")
    except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired) as e:
        print(f"読めない（{e}）")
        return 1
    items = sorted(items, key=lambda i: (0 if "pull_request" in i else 1, i["number"]))
    for it in items:
        labels = [l["name"] for l in it.get("labels", [])]
        pr = comments = None
        kind = "Issue"
        if "pull_request" in it:
            kind = "PR"
            try:
                pr = api(f"repos/{repo}/pulls/{it['number']}")
                comments = api(f"repos/{repo}/issues/{it['number']}/comments?per_page=100")
            except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired) as e:
                print(f"{kind} #{it['number']}：読めない（{e}）")
                continue
        m = marks(it, labels, now, stale_h, pr, comments)
        if kind == "Issue" and it["number"] in stages:
            try:
                m += stage_marks(api(f"repos/{repo}/issues/{it['number']}/comments?per_page=100"), now)
            except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired) as e:
                m.append(f"段：読めない（{e}）")
        lab = ",".join(l for l in labels if l.split(":")[0] in ("owner", "status", "needs"))
        print(f"{kind} #{it['number']} [{lab}] {it.get('title', '')[:50]}" + (f" → {'；'.join(m)}" if m else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
