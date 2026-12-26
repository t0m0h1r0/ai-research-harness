#!/usr/bin/env python3
"""F の定型の確かめを 1 回の読みにまとめる（B の harness #65 その 38 の順 5。F 7351751252 の 2 (b)）。読み取りだけ。

    python3 tools/ops/queue_status.py [--repo owner/name] [--stale-hours H]

開いている Issue・PR を 1 行ずつ出す（PR が先）。PR は、C・E の判定（tools/ops/verdict.py の読み。手の道具と同じ 7 字以上）と、
次の印を付ける。判断は F に残す（この道具はマージしない・ラベルを変えない）。
- `マージ可`：C・E の最新の判定が今の head を名指す OK で、`needs:` が無く、base が main。
- `ラベル：needs:<役> が残るが <役> は OK`：判定とラベルが食い違う（外し忘れ・付け忘れ）。
- `ラベル：owner が 0／2 以上`、`status:review なのに needs が無い`、監修の役が今の head で OK なのに、マージの役の owner・status:decision でない。
- `止まっている（H 時間）`：最後の更新から --stale-hours（既定 6）より長い。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from verdict import DESK, HANDOVER as HAND, api_reader, judge, verdict  # noqa: E402


HANDOVER = "ラベル：" + HAND


def gh_api(path: str) -> object:
    p = subprocess.run(["gh", "api", "--paginate", path], capture_output=True, text=True, timeout=120)
    if p.returncode != 0:
        raise RuntimeError(f"gh api の失敗（終了 {p.returncode}）")
    return json.loads(p.stdout)


def _age_hours(ts: str, now: float) -> float:
    return (now - datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()) / 3600


def marks(item: dict, labels: list[str], now: float, stale_h: float, pr: dict | None = None,
          comments: list[dict] | None = None, reader=None) -> list[str]:
    out = []
    owners = [l for l in labels if l.startswith("owner:")]
    needs = [l for l in labels if l.startswith("needs:")]
    if len(owners) != 1:
        out.append(f"ラベル：owner が {len(owners)}")
    if "status:review" in labels and not needs:
        out.append("ラベル：status:review なのに needs が無い")
    if pr is not None:
        head = pr["head"]["sha"]
        ok, _ = judge(pr, comments or [], reader=reader)
        if ok:
            out.append("マージ可")
        for who, prefix in DESK.reviewers.items():
            good, _ = verdict(comments or [], prefix, head)
            for r in DESK.members[who] if good else "":
                if f"needs:{r}" in needs and f"ラベル：needs:{r} が残るが {who} は OK" not in out:
                    out.append(f"ラベル：needs:{r} が残るが {who} は OK")
        both = all(verdict(comments or [], p, head)[0] for p in DESK.reviewers.values())
        if both and not needs and not ok:
            out.append(f"{'・'.join(DESK.reviewers)} は OK だがマージ可でない（base・状態を見る）")
        if both and not (any(f"owner:{r}" in labels for r in DESK.team.duty("merge")) and "status:decision" in labels):
            out.append(HANDOVER)                                 # #1 G 7527691127 の 2（12-08 に #232・#233 で 2 回）
    age = _age_hours(item.get("updated_at") or item.get("created_at"), now)
    if age > stale_h:
        out.append(f"止まっている（{age:.0f} 時間）")
    return out


def main(argv: list[str], api=None, now: float | None = None) -> int:
    api, now = api or gh_api, now or time.time()
    repo = argv[argv.index("--repo") + 1] if "--repo" in argv else "t0m0h1r0/ai-research-harness"
    stale_h = float(argv[argv.index("--stale-hours") + 1]) if "--stale-hours" in argv else 6.0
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
        m = marks(it, labels, now, stale_h, pr, comments, api_reader(api, repo))
        lab = ",".join(l for l in labels if l.split(":")[0] in ("owner", "status", "needs"))
        print(f"{kind} #{it['number']} [{lab}] {it.get('title', '')[:50]}" + (f" → {'；'.join(m)}" if m else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
