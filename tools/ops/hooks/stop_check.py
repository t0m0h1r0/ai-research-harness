#!/usr/bin/env python3
"""回の終わりの前の確かめ（Stop の hook。#272 の順 3：B 7881385358 の 3 節の 4、B 7881428376 の条件 3・4、G 7881423538 の 4 節）。

役割の会話が回を終える時に、その役割に READY の作業が在れば、1 回だけ止めて先頭の作業を名指す。止めるのは READY が在る時だけ
（条件 3）。利用枠の限りは hook から見えないので、reason に「利用枠で続けられない時は、待ちを記録して終えてよい」を書く。

順（入力の鍵は研究のホストの Claude Code 2.1.337 の実物：#272 7881423538 の 1 節）：
1. 入力が読めない・役割が分からない（cwd に session-<役割の 1 字> が無い）→ 通す（この hook は安全の境界ではない）。
2. `stop_hook_active` が真 → 通す（続けは最多 1 回。無限の続けをしない）。
3. `background_tasks` に status が running の物が在る → 通す（COMPUTING：終わりの知らせで会話が起き直す）。
4. `waits.py next <役割> --json` を時間の上限つきで読む：
   - READY が 1 つ以上 → 止める（reason に先頭の id・目当て・完了の条件と、利用枠の文）。
   - READY が 0 → 通す（全てが WAITING・FROZEN・承認待ちなど：正しく終える）。
   - 読めない（GitHub の失敗・時間切れ・形の違い）→ 1 回だけ止め、「作業の確かめが読めない」と書く（作業が無い、とは読まない）。
書く物は無い（読むだけ）。呼ぶのは `python3 -I <共有の道具>/tools/ops/waits.py --work <作業の場所> next <役割> --json` の 1 つだけ。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from session_start import role_of  # noqa: E402

TIMEOUT = 50                         # 秒。設定の hook の上限（貼る文で 60 にする）より短く
QUOTA = "利用枠で続けられない時は、待ちを記録して（waits.py set）終えてよい。"
CAP = 120                            # 理由に入れる 1 つの欄の字数の上限（E 7881689667 の所見 1：コメントの文をそのまま流し込まない）


def _cut(x: object) -> str:
    s = "" if x is None else str(x)
    return s if len(s) <= CAP else s[:CAP] + "…（切った）"


def decide(d: dict, run=subprocess.run) -> dict | None:
    """止める時は {"decision": "block", "reason": …}、通す時は None。"""
    if not isinstance(d, dict) or d.get("stop_hook_active") is True:
        return None
    if any(isinstance(t, dict) and t.get("status") == "running" for t in (d.get("background_tasks") or [])):
        return None
    who = role_of(d.get("cwd") if isinstance(d.get("cwd"), str) else "")
    if who is None:
        return None
    role, work = who
    tool = os.path.join(os.environ.get("ARH_TOOL", "/opt/arh-tool"), "tools", "ops", "waits.py")
    why = ""
    try:
        p = run([sys.executable, "-I", tool, "--work", work, "next", role, "--json"], capture_output=True, text=True,
                timeout=TIMEOUT, stdin=subprocess.DEVNULL)
        if p.returncode == 0:
            plan = json.loads(p.stdout)
            ready = plan["ready"]
            if not isinstance(ready, list):                      # 形の違い（null を含む）は READY 0 と読まない
                raise TypeError("ready")
            if not ready:
                return None
            top = ready[0]
            return {"decision": "block", "reason": (
                f"【回の終わりの前の確かめ（基盤の hook）】役割 {role.upper()} に READY の作業が {len(ready)} つ在る。"
                f"先頭：{_cut(top['id'])}（{_cut(top['priority'])}・{_cut(top['goal'])}・完了＝{_cut(top.get('done_when')) or '―'}）。"
                f"`waits.py next {role}` で確かめて始める。{QUOTA}")}
        why = f"終了の値 {p.returncode}"
    except subprocess.TimeoutExpired:
        why = f"{TIMEOUT} 秒で終わらない"
    except (OSError, ValueError, KeyError, TypeError, IndexError) as e:
        why = type(e).__name__
    return {"decision": "block", "reason": (
        f"【回の終わりの前の確かめ（基盤の hook）】役割 {role.upper()} の作業の確かめが読めない（{why}）。作業が無い、とは読まない。"
        f"手で `waits.py next {role}` を流し、READY が無ければ待ちを記録して終える。{QUOTA}")}


def main() -> int:
    try:
        d = json.load(sys.stdin)
    except (ValueError, OSError):
        return 0
    try:
        out = decide(d)
    except Exception:                                 # noqa: BLE001  どんな異常でも、回の終わりを妨げない
        return 0
    if out:
        print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
