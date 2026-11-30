#!/usr/bin/env python3
"""G のセッションから試験用のホストの root 専用のセッションへの連絡を、決まった相手・決まった中身だけに限る
PreToolUse のフック（#69）。**このフックは、合う呼び出しに allow を返すので、自動の許可の判定を飛ばす（許可を
広げる）面がある**。そのため既定は deny：決まった形に全て当たるときだけ allow、判断できない入力は全て deny。

- 対象：`mcp__claude-code-remote__send_message`（Claude Code の設定のフックの matcher で、この名前だけに当てる）。
- allow の条件（全て）：
  1. 引数は `session_id` と `message` だけ（`priority` などは deny）。
  2. `session_id` が、ローカルの設定のファイル（公開しない）の `allowed_session` と同じ。
  3. `message` が、固定の依頼の文に、決まったリポジトリ・Issue のコメントの URL を 1 つ入れた文と**完全に同じ**。
- **外への通信をしない**：URL の先のコメントの作者・編集の有無は確かめない（受ける側のセッションが、命令を動かす前に
  作者・本文の先頭・作成と更新の時刻を確かめる。今の約束のとおり）。
- 出力：`{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow"|"deny", ...}}`。
  理由の文にセッションの ID を入れない。
- 標準ライブラリだけ。`python3 -I` で動かす（呼び出し側の場所・PYTHONPATH の物を読み込まない）。
"""

from __future__ import annotations

import json
import os
import re
import sys

TOOL = "mcp__claude-code-remote__send_message"
DEFAULT_CONFIG = os.path.expanduser("~/.config/arh/send-guard.json")
CONFIG_ENV = "ARH_SEND_GUARD_CONFIG"
SESSION_ID = re.compile(r"^session_[A-Za-z0-9]{10,64}$")
REPO = re.compile(r"^[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}$")
TEMPLATE = ("【G 基盤開発】{url} の命令を、書かれたとおり 1 つの bash で動かしてください。"
            "書かれていない命令は、読み取りだけの物も含めて足さないでください。書き換え・分割もしないでください。"
            "動かす前に、そのコメントの作者・本文の先頭・作成と更新の時刻を確かめてください。"
            "止められたら回避せず、止められた行と理由を返して止まってください。"
            "結果は、そのコメントの「結果の形式」の印の間の JSON と sha256 だけを返してください。")


def load_config(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        c = json.load(f)
    if not isinstance(c, dict) or set(c) != {"allowed_session", "repo", "issue"}:
        raise ValueError("設定の形が違う")
    if not (isinstance(c["allowed_session"], str) and SESSION_ID.match(c["allowed_session"])
            and isinstance(c["repo"], str) and REPO.match(c["repo"])
            and isinstance(c["issue"], int) and not isinstance(c["issue"], bool) and 0 < c["issue"] < 10**7):
        raise ValueError("設定の値の形が違う")
    return c


def expected_message(url: str) -> str:
    return TEMPLATE.format(url=url)


def decide(event, config) -> tuple[str, str]:
    """（"allow" か "deny", 理由）。判断できない物は全て deny。"""
    if not isinstance(event, dict) or event.get("tool_name") != TOOL:
        return "deny", "対象の道具でない（このフックは send_message だけに当てる）"
    ti = event.get("tool_input")
    if not isinstance(ti, dict) or set(ti) != {"session_id", "message"}:
        return "deny", "引数は session_id と message だけ（ほかの引数は通さない）"
    sid, msg = ti["session_id"], ti["message"]
    if not isinstance(sid, str) or not isinstance(msg, str):
        return "deny", "引数の型が違う"
    if sid != config["allowed_session"]:
        return "deny", "連絡の相手が、許した 1 つのセッションでない"
    url_re = re.compile(r"https://github\.com/" + re.escape(config["repo"]) + r"/issues/" + str(config["issue"])
                        + r"#issuecomment-\d{1,20}")
    urls = url_re.findall(msg)
    if len(urls) != 1:
        return "deny", "本文に、決まった Issue のコメントの URL がちょうど 1 つ無い"
    if msg != expected_message(urls[0]):
        return "deny", "本文が、決まった依頼の文と同じでない"
    return "allow", "決まった相手・決まった依頼の文（#69 の send_guard）"


def main(stdin=None, stdout=None, env=None) -> int:
    stdin, stdout, env = stdin or sys.stdin, stdout or sys.stdout, env if env is not None else os.environ
    try:
        event = json.loads(stdin.read())
    except (ValueError, OSError):
        event = None
    try:
        config = load_config(env.get(CONFIG_ENV) or DEFAULT_CONFIG)
    except (OSError, ValueError, TypeError):
        decision, reason = "deny", "許した相手の設定を読めない（既定は deny）"
    else:
        try:
            decision, reason = decide(event, config)
        except Exception:                       # 想定外の形：判断できないので deny
            decision, reason = "deny", "入力を判断できない（既定は deny）"
    stdout.write(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision,
                                                    "permissionDecisionReason": reason}}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
