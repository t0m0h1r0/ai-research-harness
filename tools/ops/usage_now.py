#!/usr/bin/env python3
"""利用枠の使用率とリセットの時刻を、Claude Code の出力から読む（#305、親 #303 の 6 節の 4）。

    python3 -I tools/ops/usage_now.py > <ファイル>        # plan.py --usage に渡す

小さい問いを 1 回だけ `claude -p --output-format stream-json` で流し、出力の `rate_limit_event` の数字だけを写す（遠隔の会話からも同じに
取れる）。**認証情報・利用者の設定ファイルは読まない。** 1 回分の小さい利用が掛かるので、見回りの時だけ流す。出ない枠は書かない（plan.py は
「不明」と読む）。
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time

CMD = ["claude", "-p", "--model", "haiku", "--output-format", "stream-json", "--verbose", "--max-turns", "1", "ok とだけ答える"]


def windows(lines: list[str]) -> dict:
    out: dict = {}
    for ln in lines:
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        if not isinstance(d, dict) or d.get("type") != "rate_limit_event":
            continue
        i = d.get("rate_limit_info") or {}
        got = dict(i.get("unifiedWindows") or {})
        if i.get("rateLimitType") and i["rateLimitType"] not in got:
            got[i["rateLimitType"]] = i
        for k, w in got.items():
            if k in ("five_hour", "seven_day") and isinstance(w, dict) and isinstance(w.get("resetsAt"), (int, float)):
                used = 100.0 if w.get("status") == "rejected" else w.get("utilization") * 100 if isinstance(w.get("utilization"), (int, float)) else None
                out[k] = dict(used=used, resets_at=w["resetsAt"])
    return out


def main(run=subprocess.run, out=sys.stdout, now=time.time) -> int:
    try:
        with tempfile.TemporaryDirectory(prefix="arh-usage-") as d:       # 作業の場所の決まりの文・hook を読ませない
            p = run(CMD, capture_output=True, text=True, timeout=120, cwd=d, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        print(f"利用枠が読めない（{type(e).__name__}）", file=sys.stderr)
        return 1
    got = windows((p.stdout or "").splitlines())
    print(json.dumps({"at": now(), **got}), file=out)
    return 0 if got else 1


if __name__ == "__main__":
    sys.exit(main())
