#!/usr/bin/env python3
"""起動の道具（`~/.claude/arh-launch.py`）の中身を、実行の直前に照らす PreToolUse の hook（ARH48 の版 2、
#65 C 7451682911 の要判断への F の決定）。許可の 1 行は道具の「場所」を信頼するので、会話がそのファイルを書き換えれば
任意の命令を流せる。それを止める。

働くのは、命令の文に `arh-launch` の語がある時だけ（他の命令には何もしない）：
  1. 起動の形（`python3 -I <道具の絶対パス> …`）：シェルの制御の記号（`; & | ` $ ( ) < > { } \` と引用符・改行）が
     無く、道具のファイルが記号リンクでない普通のファイルで、SHA-256 が EXPECT_TOOL_SHA256 と同じ時だけ通す
     （許可の判断は、その後の許可の規則に任せる）。違う・無い・読めない時は止める。
  2. それ以外で `arh-launch` に触れる命令（書き換え・写し・消し・この hook の名を含む物）：止める。
入力が読めない時：命令の文に `arh-launch` が在るか分からないので、何もしない（他の hook・許可の規則に任せる）。
登録は `Bash|Monitor`（ARH47 の記録：`Bash` だけの登録では Monitor の命令が Bash の形で届く。どちらでも command を見る）。
道具を変える時は、この EXPECT_TOOL_SHA256 も同じ PR で変え、承認し直す。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys

TOOL = os.path.expanduser("~/.claude/arh-launch.py")
EXPECT_TOOL_SHA256 = "6c2f9e80dee9ce7d931d5cbd65a2b85d025c7004003dcdb37940efd82baebbea"   # 基盤の main の launch_approved.py
WORD = "arh-launch"
SHELL = re.compile(r"[;&|`$()<>{}\\'\"\n\r]")     # 起動の道具の引数には要らない記号


def _deny(why: str) -> dict:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": "止めた（起動の道具の守り）：%s" % why}}


def tool_ok(path: str = TOOL, expect: str = EXPECT_TOOL_SHA256) -> str | None:
    """None なら道具は承認の版。そうでなければ理由。"""
    if os.path.islink(path) or not os.path.isfile(path):
        return "道具のファイルが無いか、普通のファイルでない"
    try:
        with open(path, "rb") as f:
            got = hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return "道具のファイルが読めない"
    if got != expect:
        return "道具のファイルの SHA-256 が承認の版と違う（%s…）" % got[:12]
    return None


def decide(payload: dict, path: str = TOOL, expect: str = EXPECT_TOOL_SHA256) -> dict | None:
    if payload.get("tool_name") not in ("Bash", "Monitor"):
        return None
    cmd = (payload.get("tool_input") or {}).get("command")
    if not isinstance(cmd, str) or WORD not in cmd:
        return None
    run = re.match(r"^\s*python3 -I %s(\s|$)" % re.escape(path), cmd)
    if not run:
        return _deny("起動の形（python3 -I %s …）でなく、起動の道具か守りに触れる命令" % path)
    if SHELL.search(cmd):                    # C の #158：起動の形で始まる複合の命令の後半を通さない
        return _deny("起動の形の命令に、シェルの制御の記号（; & | ` $ ( ) < > { } \\ 引用符・改行）がある")
    why = tool_ok(path, expect)
    return _deny(why) if why else None


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except (ValueError, OSError):
        return 0
    out = decide(payload)
    if out:
        print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
