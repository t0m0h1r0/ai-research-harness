#!/usr/bin/env python3
"""v0.4 Meter（ai-research-harness #200、B 7488613737）：役割が、命令 1 つで自分の今の状態を読む計測。読むだけ。

    python3 -I tools/ops/meter.py [--role <役割>] [--work <作業の場所>] [--since <時刻>] [--until <時刻>] [--refs <owner/repo#番号> …]

課題の始めと終わりの差（v0.4、#1 B 7492107839 の 4）：--since・--until（UTC の ISO の時刻。--until の既定は今）を渡すと、会話の
  記録と待ちの記録を、その間の物だけで数える（会話の全体の累積ではなく、その課題のために増えた分）。--refs は、その課題の成果・
  手戻りの GitHub の番号を並べるだけ（質は監修の結果で読む。この命令は GitHub を読まない）。

取る所（既に在るログと公式の機能だけ。計測のために利用量を使わない・hook や許可の設定は変えない）：
  - この会話の記録：Claude Code が書く会話の記録（~/.claude/projects/<作業の場所の名>/<会話の識別>.jsonl）。会話の識別は、この命令を
    呼んだ道具の環境の CLAUDE_CODE_SESSION_ID から取る。識別・場所・会話の中身は出さない（数だけ）。
    1 つの応答が複数の行に分かれて記録されるので、利用量は応答（message.id）ごとに 1 回だけ数える。
  - 待ちの記録：waits.py の <作業>/.arh-waits/<x>.log（--role の時）。
  会話の記録は、この命令を呼んだ会話の物だけ。--role の役割の会話かどうかを、この命令は見分けられない（全ての役割が同じ OS の
  利用者で、記録が同じ場所に並ぶ。#65 F 7504600566：F が --role c・e で流して F の記録が出た）。そのため --role の時は、会話の
  記録の行を「未計測」と出す。自分の役割を測る時は --role <自分> --self（呼んだ側が「この会話はその役割」と言う）か、--role を
  付けない。
取れない物は「未計測」と出す（推しはかった値・0 で埋めない）。数の使い方（いつ引き継ぐか等）は、役割が決める（行動の指示は出さない）。
"""

from __future__ import annotations

import argparse
import collections
import datetime as _dt
import glob
import json
import os
import re
import sys
from typing import Any, Callable

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import roles as _roles  # noqa: E402
from waits import ROLES, TEAM, history  # noqa: E402

GAP = 300                      # 「動いていた時間」：記録の間隔が 5 分未満の区間の和（5 分以上の間は動いていないと数える）
WATCH = 3                      # 「見張り」：同じ Bash の命令（同じ文字列）を 3 回以上流した物


def transcript(home: str, sid: str | None) -> str | None:
    if not sid or "/" in sid or sid.startswith("."):
        return None
    hits = sorted(glob.glob(os.path.join(glob.escape(home), ".claude", "projects", "*", glob.escape(sid) + ".jsonl")))   # C の #202
    return hits[0] if len(hits) == 1 and not os.path.islink(hits[0]) else None


def _t(x: Any) -> _dt.datetime | None:
    try:
        t = _dt.datetime.fromisoformat(str(x).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=_dt.timezone.utc)


def read_transcript(path: str, since: _dt.datetime | None = None, until: _dt.datetime | None = None) -> dict[str, Any]:
    usage: dict[str, dict[str, int]] = {}
    last_ctx = None
    times: list[_dt.datetime] = []
    tools: collections.Counter = collections.Counter()
    cmds: collections.Counter = collections.Counter()
    compactions = 0
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, encoding="utf-8", errors="replace") as f:
        for ln in f:
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            if not isinstance(d, dict):
                continue
            t = _t(d.get("timestamp"))
            if since or until:                                    # 窓：時刻の無い行・窓の外の行は数えない
                if t is None or (since and t < since) or (until and t > until):
                    continue
            if t:
                times.append(t)
            if d.get("isCompactSummary"):
                compactions += 1
            m = d.get("message")
            if d.get("type") != "assistant" or not isinstance(m, dict) or d.get("isSidechain"):
                continue
            u = m.get("usage")
            mid = m.get("id") or d.get("requestId")
            if isinstance(u, dict) and mid and mid not in usage:
                usage[mid] = {k: u.get(k) for k in ("input_tokens", "output_tokens", "cache_read_input_tokens",
                                                    "cache_creation_input_tokens") if isinstance(u.get(k), int)}
                last_ctx = sum(usage[mid].get(k, 0) for k in ("input_tokens", "cache_read_input_tokens",
                                                              "cache_creation_input_tokens"))
            for c in m.get("content") or []:
                if isinstance(c, dict) and c.get("type") == "tool_use":
                    tools[c.get("name") or "?"] += 1
                    if c.get("name") == "Bash" and isinstance((c.get("input") or {}).get("command"), str):
                        cmds[c["input"]["command"]] += 1
    times.sort()
    active = sum((b - a).total_seconds() for a, b in zip(times, times[1:]) if (b - a).total_seconds() < GAP)
    tot = {k: sum(u.get(k, 0) for u in usage.values()) for k in ("input_tokens", "output_tokens", "cache_read_input_tokens",
                                                                   "cache_creation_input_tokens")}
    return {"responses": len(usage), "last_ctx": last_ctx, "tot": tot, "first": times[0] if times else None,
            "last": times[-1] if times else None, "active_h": active / 3600, "tools": tools,
            "watch": sum(1 for n in cmds.values() if n >= WATCH), "watch_runs": sum(n for n in cmds.values() if n >= WATCH),
            "compactions": compactions}


def main(argv: list[str] | None = None, out=sys.stdout, env: dict | None = None, home: str | None = None,
         now: Callable[[], _dt.datetime] = lambda: _dt.datetime.now(_dt.timezone.utc)) -> int:
    ap = argparse.ArgumentParser(prog="meter.py")
    ap.add_argument("--role")
    ap.add_argument("--work", default=_roles.work_home())
    ap.add_argument("--since")
    ap.add_argument("--until")
    ap.add_argument("--refs", nargs="*", default=None)
    ap.add_argument("--self", action="store_true", help="--role がこの会話の役割である（呼んだ側が言う）")
    a = ap.parse_args(argv)
    env = os.environ if env is None else env
    home = home or os.path.expanduser("~")
    if a.role is not None and (len(a.role) != 1 or a.role not in ROLES):
        print(f"=== METER STOP：役割は {TEAM.words()} の 1 文字 ===", file=out)
        return 1
    if a.self and a.role is None:
        print("=== METER STOP：--self は --role と一緒に（--role を付けなければ、この会話の記録だけを読む） ===", file=out)
        return 1
    since = _t(a.since) if a.since else None
    until = (_t(a.until) if a.until else now()) if a.since else (_t(a.until) if a.until else None)
    if (a.since and since is None) or (a.until and until is None) or (since and until and until < since):
        print("=== METER STOP：--since・--until は UTC の ISO の時刻（例 2026-12-07T18:00:00Z）で、始め ≦ 終わり ===", file=out)
        return 1
    if a.refs is not None and not all(re.fullmatch(r"[\w.-]+/[\w.-]+#\d+", x) for x in a.refs):
        print("=== METER STOP：--refs は <owner/repo#番号> の形 ===", file=out)
        return 1
    rows: list[tuple[str, str, str]] = []
    other = a.role is not None and not a.self
    path = None if other else transcript(home, env.get("CLAUDE_CODE_SESSION_ID"))
    if other:
        rows.append(("この会話の記録", "未計測", f"会話の記録は呼んだ会話の物だけを読み、役割 {a.role} の会話と見分けられない"
                     f"（自分の役割なら --self を付ける）"))
        m = None
    elif path is None:
        rows.append(("この会話の記録", "未計測", "CLAUDE_CODE_SESSION_ID が無いか、記録が 1 つに決まらない"))
        m = None
    else:
        m = read_transcript(path, since, until)
    fmt = lambda n: f"{n:,}"
    if m:
        rows += [
            ("最後の応答の入力の量（入力＋キャッシュの読み＋キャッシュの書き、トークン）",
             fmt(m["last_ctx"]) if m["last_ctx"] is not None else "未計測",
             "会話の記録の最後の応答の usage（モデルの窓の占有率とは別の量）"),
            ("応答の数（モデルを起こした回数）", fmt(m["responses"]), "会話の記録（応答ごとに 1 回）"),
            ("入力・出力・キャッシュの読み・キャッシュの書きの累積（トークン）",
             "・".join(fmt(m["tot"][k]) for k in ("input_tokens", "output_tokens", "cache_read_input_tokens",
                                                   "cache_creation_input_tokens")), "会話の記録の usage の和"),
            ("経過（時間）", f"{(m['last'] - m['first']).total_seconds() / 3600:.1f}" if m["first"] else "未計測",
             "会話の記録の最初と最後の時刻（窓の時は、窓の中の最初と最後）"),
            ("動いていた時間（時間）", f"{m['active_h']:.1f}",
             f"記録の間隔が {GAP // 60} 分未満の区間の和（定義の量。{GAP // 60} 分以上の計算・待ちの間は含まない）"),
            ("道具の呼びの回数", fmt(sum(m["tools"].values())) + "（" +
             "・".join(f"{k} {v}" for k, v in m["tools"].most_common(5)) + "）", "会話の記録の tool_use"),
            ("見張り（同じ Bash の命令を 3 回以上）", f"{m['watch']} 種・{m['watch_runs']} 回",
             "会話の記録の Bash の命令の文字列が全く同じ物だけ（一部が毎回違う繰り返しは数えない：0 でも見張りが無いとは読まない）"),
            ("要約（圧縮）の回数", fmt(m["compactions"]), "会話の記録の要約の印"),
        ]
    if a.role:
        hs = history(os.path.abspath(a.work), a.role)
        waited, cur = 0.0, None
        def clip(a_: _dt.datetime, b_: _dt.datetime) -> float:     # 窓の中の長さ（時間）
            a_, b_ = max(a_, since) if since else a_, min(b_, until) if until else b_
            return max(0.0, (b_ - a_).total_seconds() / 3600)
        for h in hs:
            if "kind" in h and _t(h.get("since")):
                cur = _t(h["since"])
            elif "clear" in h and cur and _t(h["clear"]):
                waited += clip(cur, _t(h["clear"]))
                cur = None
        openw = f"、今も開いている待ち {clip(cur, now()):.1f} 時間" if cur else ""
        rows.append(("待ちの時間（時間）", f"{waited:.1f}{openw}" if hs else "未計測",
                     "waits.py の履歴（set → clear。待ちを記録しなかった回と、clear の前に次の set で上書きされた待ちは入らない。waits.py stats の「待った時間の計」は上書きも次の set まで含むので、同じ数にならない）"))
    rows += [
        ("この窓で進んだ仕事（GitHub の番号）", "・".join(a.refs) if a.refs else "未（--refs で並べる）",
         "役割が渡した番号を並べるだけ。並んだ仕事が 2 つ以上なら、上の量を 1 つの仕事だけの消費と読まない（質は監修の結果で読む）"),
        ("利用枠の残り・回復の時刻", "未計測", "会話の記録・公式の出力に、この会話から読める値が無い"),
        ("成果（マージ・判定）当たりの消費", "未計測", "成果を役割に結びつける記録がこのホストに無い（GitHub を読む計測は使わない）"),
        ("API の定価での費用（利用枠の消費とは別の量）", "未計測", "価格の表がログに無い（推しはからない）"),
    ]
    if since:
        print(f"== 窓：{since.strftime('%Y-%m-%dT%H:%M:%SZ')} → {until.strftime('%Y-%m-%dT%H:%M:%SZ')}"
              "（課題の始めと終わりの差。会話の全体の累積ではない）", file=out)
    if m:
        print("== 会話の記録の行は、この命令を呼んだ会話の物（ほかの役割の会話は読まない）", file=out)
    print("| 量 | 値 | 取った所 |", file=out)
    print("| --- | --- | --- |", file=out)
    for k, v, s in rows:
        print(f"| {k} | {v} | {s} |", file=out)
    print("読みの限り：副の会話（sidechain）は数えていない。動いていた時間は、記録の間隔からの代わりの数。見張りは、同じ命令の"
          "全く同じ繰り返しだけを数える。取れない量は「未計測」のまま（推しはからない）。", file=out)
    print("比べに使う加重トークン（入力＋5×出力＋0.1×キャッシュの読み＋1.25×キャッシュの書き）は代わりの数で、週の利用枠"
          "そのものではない（利用枠の減りは未計測）。", file=out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
