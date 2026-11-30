"""利用量の現状の集計（#65 の T1、#66）。このホストのローカルの会話の記録（`~/.claude/projects/<作業の場所>/*.jsonl`）を
読み、役割別・日別（UTC）に、トークン・応答・ツールの呼び出し・利用の上限による停止を数える。読み取りだけ。

- **記録にある数**（公式の値として扱う）：応答ごとの `usage`（入力・出力・キャッシュの読み・キャッシュの書き・思考）、応答の数、
  ツールの呼び出しの数、利用の上限の通知（`isApiErrorMessage` かつ `error = rate_limit`）。応答は `message.id` で 1 つに数える
  （1 つの応答が内容の塊ごとに複数の行に記録される：重ねて数えない）。
- **推定の値**（`estimated` の下。推定と明記）：大きいツールの出力、同じファイル・同じ Issue／PR の取り直し、起動の由来
  （人・別のセッションの通知・予約・背景の作業の通知）、キャッシュの書きの大きい応答（失効の目安）、文脈の圧縮、停止の時間。
- **出力に識別の値を入れない**：セッションの ID・パス・会話の本文・ホスト名を出さない。役割は、セッションの名前（`agent-name`）を
  ローカルの対応の表（`--role-map`、公開しない）で役割のキーに変える。対応の無いセッションは `other`。
"""

from __future__ import annotations

import collections
import json
import os
import re
from datetime import datetime, timezone
from typing import Any, Iterable

BIG_RESULT = 20_000            # これより長いツールの出力を「大きい」と数える（文字数。推定）
CACHE_WRITE_BIG = 50_000       # これより大きいキャッシュの書きの応答を、失効の目安として数える（トークン。推定）
ISSUE_VIEW = re.compile(r"\bgh\s+(?:issue|pr)\s+view\s+(\d+)")
API_ISSUE = re.compile(r"\bgh\s+api\s+\S*?/(?:issues|pulls)/(\d+)(?:/comments)?\b")


def _day(ts: str | None) -> str | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(timezone.utc).strftime("%Y-%m-%d")
    except ValueError:
        return None


def _ts(ts: str | None) -> float | None:
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def role_of_title(title: str | None, role_map: list[tuple[str, str]]) -> str:
    for pat, role in role_map:
        if title and re.search(pat, title):
            return role
    return "other"


def _records(path: str) -> Iterable[dict]:
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if isinstance(o, dict):
                yield o


def _origin(text: str) -> str:
    """利用者の側の 1 回の入力の由来（推定）。本文は返さない。"""
    t = text.lstrip()
    if t.startswith("<cross-session-message"):
        return "cross_session"
    if t.startswith("[SYSTEM NOTIFICATION") or "<task-notification>" in t[:400]:
        return "task_notification"
    if "<scheduled-" in t[:200] or t.startswith("G：") or t.startswith("G:"):
        return "scheduled"
    return "human_or_other"


def summarize_file(path: str, role_map: list[tuple[str, str]], since: str | None = None,
                   until: str | None = None) -> tuple[str, dict[str, dict[str, Any]]]:
    """1 つのセッションの記録を、日ごとに集計する。戻り値は（役割, {日: 集計}）。"""
    titles: collections.Counter = collections.Counter()
    msgs: dict[str, dict] = {}
    days: dict[str, dict[str, Any]] = collections.defaultdict(lambda: collections.defaultdict(int))
    reads: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    issues: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    tool_names: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    seen_tools: set[str] = set()
    limit_open: float | None = None
    limit_seen: set[tuple[str, str]] = set()

    def inside(d: str | None) -> bool:
        return d is not None and (since is None or d >= since) and (until is None or d <= until)

    for o in _records(path):
        t = o.get("type")
        if t in ("agent-name", "custom-title"):
            v = o.get("agentName") or o.get("customTitle")
            if isinstance(v, str):
                titles[v] += 1
            continue
        d = _day(o.get("timestamp"))
        if t == "system" and o.get("subtype") == "compact_boundary" and inside(d):
            days[d]["est_compactions"] += 1
            continue
        if t == "user":
            m = o.get("message") or {}
            c = m.get("content")
            if isinstance(c, str) and inside(d):
                days[d]["est_turns_" + _origin(c)] += 1
            if isinstance(c, list):
                for b in c:
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "text" and inside(d) and not o.get("isMeta"):
                        days[d]["est_turns_" + _origin(str(b.get("text", "")))] += 1
                    if b.get("type") == "tool_result" and inside(d):
                        cc = b.get("content")
                        n = len(cc) if isinstance(cc, str) else sum(len(str(x.get("text", ""))) for x in cc
                                                                     if isinstance(x, dict)) if isinstance(cc, list) else 0
                        days[d]["est_tool_result_chars"] += n
                        if n > BIG_RESULT:
                            days[d]["est_big_tool_results"] += 1
            continue
        if t != "assistant":
            continue
        m = o.get("message") or {}
        if o.get("isApiErrorMessage") and o.get("error") == "rate_limit":
            if inside(d):
                txt = " ".join(str(b.get("text", "")) for b in m.get("content", []) if isinstance(b, dict))
                kind = "weekly" if "weekly" in txt else "model" if re.search(r"hit your \w+ limit", txt) and \
                    "5-hour" not in txt else "5-hour"
                key = (kind, re.sub(r"\s+", " ", txt)[-40:])
                if key not in limit_seen:          # 同じ解除の時刻の通知は 1 回の停止として数える
                    limit_seen.add(key)
                    days[d]["limit_stops"] += 1
                    days[d][f"limit_stops_{kind.replace('-', '_')}"] += 1
                if limit_open is None:
                    limit_open = _ts(o.get("timestamp"))
            continue
        if m.get("model") == "<synthetic>":
            continue
        if limit_open is not None:                # 停止の後の最初の応答まで（推定の停止の時間）
            now = _ts(o.get("timestamp"))
            if now is not None and inside(d):
                days[d]["est_limit_wait_min"] += round((now - limit_open) / 60)
            limit_open = None
        mid = m.get("id") or o.get("requestId")
        if not mid or not inside(d):
            continue
        u = m.get("usage") or {}
        prev = msgs.get(mid)
        out = int(u.get("output_tokens") or 0)
        if prev is None:
            msgs[mid] = {"day": d, "in": int(u.get("input_tokens") or 0), "out": out,
                         "cr": int(u.get("cache_read_input_tokens") or 0),
                         "cw": int(u.get("cache_creation_input_tokens") or 0),
                         "think": int((u.get("output_tokens_details") or {}).get("thinking_tokens") or 0)}
        else:
            prev["out"] = max(prev["out"], out)
        for b in m.get("content", []) or []:
            if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("id") not in seen_tools:
                seen_tools.add(b.get("id"))
                days[d]["tool_calls"] += 1
                name = str(b.get("name") or "?")
                tool_names[d][name if not name.startswith("mcp__") else "mcp:" + name.split("__")[1]] += 1
                inp = b.get("input") or {}
                if name == "Read" and isinstance(inp.get("file_path"), str):
                    reads[d][inp["file_path"]] += 1
                if name == "Bash" and isinstance(inp.get("command"), str):
                    for mm in list(ISSUE_VIEW.finditer(inp["command"])) + list(API_ISSUE.finditer(inp["command"])):
                        issues[d][mm.group(1)] += 1
    for mid, v in msgs.items():
        dd = days[v["day"]]
        dd["responses"] += 1
        dd["input_tokens"] += v["in"]
        dd["output_tokens"] += v["out"]
        dd["cache_read_tokens"] += v["cr"]
        dd["cache_write_tokens"] += v["cw"]
        dd["thinking_tokens"] += v["think"]
        if v["cw"] > CACHE_WRITE_BIG:
            dd["est_big_cache_writes"] += 1
    for d in list(days):
        days[d]["est_repeated_reads"] = sum(n - 1 for n in reads[d].values() if n > 1)
        days[d]["est_repeated_issue_reads"] = sum(n - 1 for n in issues[d].values() if n > 1)
        days[d]["tools_by_name"] = dict(tool_names[d].most_common(8))
    role = role_of_title(titles.most_common(1)[0][0] if titles else None, role_map)
    return role, {d: dict(v) for d, v in days.items()}


def summarize(projects_dir: str, role_map: list[tuple[str, str]], since: str | None = None,
              until: str | None = None) -> dict[str, Any]:
    """全てのセッションを、役割別・日別に合わせる。セッションの数だけを出し、ID は出さない。"""
    agg: dict[str, dict[str, dict[str, Any]]] = collections.defaultdict(dict)
    sessions: collections.Counter = collections.Counter()
    for name in sorted(os.listdir(projects_dir)):
        if not name.endswith(".jsonl"):
            continue
        role, days = summarize_file(os.path.join(projects_dir, name), role_map, since, until)
        if not days:
            continue
        sessions[role] += 1
        for d, v in days.items():
            cur = agg[role].setdefault(d, collections.defaultdict(int))
            for k, x in v.items():
                if k == "tools_by_name":
                    tb = cur.setdefault("tools_by_name", collections.Counter())
                    tb.update(x)
                else:
                    cur[k] += x
    out = {"since": since, "until": until, "sessions_per_role": dict(sessions), "roles": {}}
    for role in sorted(agg):
        out["roles"][role] = {}
        for d in sorted(agg[role]):
            v = dict(agg[role][d])
            v["tools_by_name"] = dict(collections.Counter(v.get("tools_by_name", {})).most_common(8))
            tot_in = v.get("input_tokens", 0) + v.get("cache_read_tokens", 0) + v.get("cache_write_tokens", 0)
            v["est_cache_read_ratio"] = round(v.get("cache_read_tokens", 0) / tot_in, 3) if tot_in else None
            # 応答 1 回あたりの入力の側の大きさ（記録の数から割り出す値。キャッシュの読みを含む：毎回の文脈の全体）
            v["context_tokens_per_response"] = round(tot_in / v["responses"]) if v.get("responses") else None
            out["roles"][role][d] = {k: v[k] for k in sorted(v)}
    return out


def load_role_map(path: str) -> list[tuple[str, str]]:
    """ローカルの対応の表（JSON）：[["<セッションの名前の正規表現>", "<役割のキー>"], ...]。公開しない。"""
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    if not isinstance(d, list) or not all(isinstance(x, list) and len(x) == 2 and all(isinstance(y, str) for y in x)
                                          for x in d):
        raise ValueError("役割の対応の表は [[正規表現, 役割], ...] の JSON")
    return [(a, b) for a, b in d]
