#!/usr/bin/env python3
"""全部の役割の利用の集計（ユーザーの指示、研究 #145 8083741973 の 1）。読むだけ。数だけを出し、会話の識別・場所・中身は出さない。

    python3 -I tools/ops/meter_roles.py --since 2026-12-25T00:00:00Z [--until <時刻>] [--dir <会話の記録の場所>]

役割ごとに出す物（窓の中だけ）：
  - 応答の数・出力の量・応答 1 回あたりの文脈（入力＋キャッシュの読み＋書き、トークン）の中央値と最大。応答は message.id ごとに 1 回。
  - 起きた回と、その訳：人の指示／ほかの役の知らせ／定期の起動（予約した自分への文を含む）／背景の仕事の終わり／副エージェントなど／ほか。
    1 回 ＝ 会話の記録に、道具の結果でない利用者の行が入った事。訳は、その行の欄（turnOrigin・origin・fromAnotherSession・promptSource）で決める。
    動いている回の途中で受け取った知らせは、起きた回に入れず、別に数える（待ち行列の「remove」の行）。
  - 起きた訳ごとの、応答の数（その行の後、次に起きるまでの応答）。
  - 文脈の圧縮の回数。副エージェントの数・応答・出力（役割の応答には足さない）。
どの会話がどの役割か：会話の始めの hook（wait_status.sh）が会話に入れた「【役割 X の待ちの今の状態」の字の数で決める。一番多い役割が、2 番目の
  3 倍以上の時だけ。決まらない会話は「分からない」の行に足す（推しはからない）。
限り：定期の起動と、道具が入れたほかの文は、欄だけでは見分けられない事が在る（「定期・予約」に入る）。利用枠の減りは分からない。
終了の値：0 出した／1 読めない／2 引数の誤り。
"""

from __future__ import annotations

import argparse
import collections
import datetime as _dt
import glob
import json
import os
import re
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from meter import _t  # noqa: E402

KINDS = ("人", "ほかの役", "定期・予約", "背景の仕事", "副エージェント・ほかの相手", "ほか")
MARK = re.compile(r"【役割 ([A-Z]) の待ちの今の状態")
UNKNOWN = "分からない"


def lines(path: str):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, encoding="utf-8", errors="replace") as f:
        for ln in f:
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            if isinstance(d, dict):
                yield d


def text_of(content) -> str:
    if isinstance(content, str):
        return content
    return " ".join(x["text"] for x in content or [] if isinstance(x, dict) and isinstance(x.get("text"), str))


def wake(d: dict) -> str | None:
    """起きた訳。道具の結果・圧縮の要約・手元の命令（/compact など）の行は None（起きた回に数えない）。"""
    m = d.get("message")
    if d.get("type") != "user" or d.get("isSidechain") or d.get("isCompactSummary") or not isinstance(m, dict):
        return None
    c = m.get("content")
    if isinstance(c, list) and any(isinstance(x, dict) and x.get("type") == "tool_result" for x in c):
        return None
    text = text_of(c).lstrip()
    if text.startswith(("<local-command", "<command-name", "<command-message", "[Request interrupted")):
        return None
    kind, turn = (d.get("origin") or {}).get("kind") if isinstance(d.get("origin"), dict) else None, d.get("turnOrigin")
    if d.get("fromAnotherSession") or "<cross-session-message" in text[:2000]:
        return "ほかの役"
    if kind == "task-notification" or turn == "task_notification":
        return "背景の仕事"
    if kind == "peer" or turn == "peer":
        return "副エージェント・ほかの相手"
    if kind == "human" or turn == "human":
        return "人"
    if d.get("promptSource") == "system":
        return "定期・予約"
    return "ほか"


def add_answers(d: dict, seen: dict, now: str) -> None:
    m = d.get("message")
    if d.get("type") != "assistant" or not isinstance(m, dict) or not isinstance(m.get("usage"), dict):
        return
    ident = m.get("id") or d.get("requestId")
    if not ident or ident in seen:
        return
    n = {k: v for k, v in m["usage"].items() if type(v) is int}
    context = sum(n.get(k, 0) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
    if context or n.get("output_tokens"):                                       # 道具が作った 0 の応答は数えない
        seen[ident] = (context, n.get("output_tokens", 0), now)


def read(path: str, since: _dt.datetime, until: _dt.datetime) -> dict:
    marks, wakes, joined = collections.Counter(), collections.Counter(), 0
    seen: dict = {}
    now, compactions = "窓の前からの続き", 0
    for d in lines(path):
        if d.get("type") == "attachment" and "SessionStart" in json.dumps(d.get("attachment") or {}):
            marks.update(MARK.findall(json.dumps(d["attachment"], ensure_ascii=False)))
        t = _t(d.get("timestamp"))
        if t is None or not since <= t <= until:
            continue
        compactions += bool(d.get("isCompactSummary"))
        joined += d.get("type") == "queue-operation" and d.get("operation") == "remove"
        why = wake(d)
        if why:
            wakes[why] += 1
            now = why
        if not d.get("isSidechain"):
            add_answers(d, seen, now)
    top = marks.most_common(2)
    role = top[0][0] if top and (len(top) == 1 or top[0][1] >= 3 * top[1][1]) else UNKNOWN
    return dict(role=role, answers=list(seen.values()), wakes=wakes, joined=joined, compactions=compactions)


def read_side(path: str, since: _dt.datetime, until: _dt.datetime) -> list:
    seen: dict = {}
    for d in lines(path):
        t = _t(d.get("timestamp"))
        if t is not None and since <= t <= until:
            add_answers(d, seen, "")
    return list(seen.values())


def collect(base: str, since: _dt.datetime, until: _dt.datetime) -> dict:
    out: dict = {}
    for path in sorted(glob.glob(os.path.join(glob.escape(base), "*.jsonl"))):
        if os.path.islink(path) or os.path.getmtime(path) < since.timestamp():
            continue
        r = read(path, since, until)
        sides = [read_side(p, since, until) for p in sorted(glob.glob(os.path.join(glob.escape(path[:-6]), "subagents", "*.jsonl")))
                 if not os.path.islink(p) and os.path.getmtime(p) >= since.timestamp()]
        sides = [s for s in sides if s]
        if not (r["answers"] or r["wakes"] or sides):
            continue
        o = out.setdefault(r["role"], dict(talks=0, answers=[], wakes=collections.Counter(), joined=0, compactions=0, sides=[]))
        o["talks"] += 1
        for k in ("answers", "wakes", "joined", "compactions"):
            o[k] += r[k]
        o["sides"] += sides
    return out


def sheet(got: dict, since: _dt.datetime, until: _dt.datetime) -> str:
    k = lambda n: "%.0f" % (n / 1000)                                                                            # noqa: E731
    iso = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")                                                              # noqa: E731
    roles = sorted(got, key=lambda r: (r == UNKNOWN, r))
    out = ["# 役割ごとの利用（%s 〜 %s、%.1f 時間）" % (iso(since), iso(until), (until - since).total_seconds() / 3600), "",
           "| 役割 | 会話 | 応答 | 文脈の中央値／最大（千トークン） | 出力（千トークン） | 圧縮 | 副エージェント：数・応答・出力（千） |",
           "| --- | --- | --- | --- | --- | --- | --- |"]
    for r in roles:
        o = got[r]
        ctx, side = [a[0] for a in o["answers"]], [a for s in o["sides"] for a in s]
        out.append("| %s | %d | %d | %s | %s | %d | %s |" % (
            r, o["talks"], len(ctx), "%s／%s" % (k(statistics.median(ctx)), k(max(ctx))) if ctx else "—", k(sum(a[1] for a in o["answers"])),
            o["compactions"], "%d・%d・%s" % (len(o["sides"]), len(side), k(sum(a[1] for a in side))) if side else "0"))
    out += ["", "## 起きた回の訳（かっこは、その後の応答の数）", "",
            "| 役割 | 起きた回 | %s | 動いている途中で受けた知らせ |" % " | ".join(KINDS), "| --- " * (len(KINDS) + 3) + "|"]
    for r in roles:
        o = got[r]
        after = collections.Counter(a[2] for a in o["answers"])
        out.append("| %s | %d | %s | %d |" % (r, sum(o["wakes"].values()),
                                              " | ".join("%d（%d）" % (o["wakes"][w], after[w]) for w in KINDS), o["joined"]))
        if after["窓の前からの続き"]:
            out[-1] += " <!-- 窓の前からの続きの応答 %d -->" % after["窓の前からの続き"]
    out += ["", "数だけ（会話の記録から機械で）。役割は会話の始めの hook の字で決めた。「定期・予約」には、道具が入れたほかの文が混じり得る。利用枠の減りは分からない。"]
    return "\n".join(out)


def main(argv=None, out=None, now=lambda: _dt.datetime.now(_dt.timezone.utc)) -> int:
    out = out or sys.stdout
    ap = argparse.ArgumentParser(prog="meter_roles.py")
    ap.add_argument("--since", required=True)
    ap.add_argument("--until")
    ap.add_argument("--dir", help="既定は ~/.claude/projects の下の、<ホーム>/work の会話の記録")
    a = ap.parse_args(argv)
    since, until = _t(a.since), _t(a.until) if a.until else now()
    if since is None or until is None or until <= since:
        print("=== METER STOP：--since・--until は UTC の ISO の時刻（例 2026-12-25T00:00:00Z）で、始め < 終わり ===", file=out)
        return 2
    home = os.path.expanduser("~")
    base = a.dir or os.path.join(home, ".claude", "projects", re.sub(r"[^A-Za-z0-9]", "-", os.path.join(home, "work")))
    try:
        got = collect(base, since, until)
    except OSError as e:
        print("=== METER STOP：会話の記録を読めない（%s） ===" % type(e).__name__, file=out)
        return 1
    if not got:
        print("=== METER STOP：窓の中の会話の記録が無い ===", file=out)
        return 1
    print(sheet(got, since, until), file=out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
