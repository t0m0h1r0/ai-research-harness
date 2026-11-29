"""GitHub のキューの判定（読み取りだけ・dry-run）。#5、R-ORC-2〜5

役割ごとに「起こすべきか」を、LLM を使わずに決める。材料は、開いている Issue・PR の
番号・種類・ラベル・更新の時刻だけ（本文と題名は読まない。R-ORC-4、R-SEC-6）。
GitHub への呼び出しは、リポジトリごとに 1 回の一覧（ページ送りを含む）。

規則（上から順。docs/verification/queue-judge.md に同じ表）
  項目の扱い
    Q1 `type:epic` → 除く（親タスクは実行タスクでない）
    Q2 `status:blocked`・`status:backlog` のどちらかがある → 除く（待ち）
    Q3 `status:doing`(1)・`status:decision`(2)・`status:review`(3)・`status:ready`(4) のどれかがある → 仕事（数の小さい方が先）
    Q4 状態のラベルが無い → 仕事にしない。ラベルの不整合として報告する（F の定期の確認で直す）
    Q5 状態のラベルが 2 つ以上 → Q2・Q3 を適用し、不整合として報告する
  役割の判定
    W1 役割のキューの規則に当たる仕事が 1 つ以上ある → 起こす（true）
    W2 仕事が無く、キューの対象のリポジトリの全てを読めた → 起こさない（false）
    W3 仕事が無く、読めなかったリポジトリがある → 不明（null。起こすとも起こさないとも決めない）
    W5 ラベルの不整合（全ての開いている項目で検査：担当なし・担当が複数・状態なし・状態が複数・未知の状態・
       長時間の status:doing）は anomalies に出し、設定の dispatch.anomaly_role の役割（F）を起こす根拠にする（R-ORC-12）
    W4（--with-sessions のとき）セッションが動作中・利用枠で停止（解除の前）なら、W1 でも起こさない
        （同じ会話への同時の指示の防止。理由に書く）。不明のときは理由に書くだけで、W1〜W3 を変えない
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from dataclasses import dataclass, field
from typing import Any, Callable

STATUS_RANK = {"status:doing": 1, "status:decision": 2, "status:review": 3, "status:ready": 4}
STATUS_WAIT = {"status:blocked", "status:backlog"}
EPIC = "type:epic"
DEFAULT_DOING_STALE_H = 48.0  # 長時間の status:doing（p0 が 48 時間進まない場合の上申の規約に合わせる）


@dataclass(frozen=True)
class Item:
    repo: str
    number: int
    kind: str           # "issue" か "pr"
    labels: frozenset[str]
    updated_at: str


@dataclass
class RepoRead:
    ok: bool
    items: list[Item] = field(default_factory=list)
    error: str | None = None


# ---------------------------------------------------------------- 取得

_JQ = ".[] | {number, labels: [.labels[].name], updated_at, pr: (.pull_request != null)}"


def owner_repo(url: str) -> str:
    m = re.match(r"^https://github\.com/([\w.-]+)/([\w.-]+?)(\.git)?$", url)
    if not m:
        raise ValueError(f"GitHub の URL でない: {url}")
    return f"{m.group(1)}/{m.group(2)}"


def fetch_gh(key: str, url: str, run: Callable[..., Any] = subprocess.run, timeout: int = 60) -> RepoRead:
    """`gh api` で開いている Issue・PR の一覧を読む。失敗は ok=False（例外にしない）。"""
    try:
        slug = owner_repo(url)
        p = run(["gh", "api", "--paginate", f"repos/{slug}/issues?state=open&per_page=100", "--jq", _JQ],
                capture_output=True, text=True, timeout=timeout)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        return RepoRead(False, error=f"{type(e).__name__}")
    if p.returncode != 0:
        return RepoRead(False, error=f"gh の終了の状態 {p.returncode}")
    return parse_lines(key, p.stdout)


def parse_lines(key: str, text: str) -> RepoRead:
    items = []
    for i, line in enumerate(text.splitlines()):
        if not line.strip():
            continue
        try:
            o = json.loads(line)
            items.append(Item(key, int(o["number"]), "pr" if o["pr"] else "issue",
                              frozenset(str(x) for x in o["labels"]), str(o["updated_at"])))
        except (ValueError, KeyError, TypeError):
            return RepoRead(False, error=f"{i + 1} 行目を読めない")
    return RepoRead(True, items)


# ---------------------------------------------------------------- 判定

def classify_item(it: Item) -> tuple[int | None, str, str | None]:
    """(順位 or None, 理由, 不整合 or None)。"""
    statuses = sorted(l for l in it.labels if l.startswith("status:"))
    anomaly = None
    if len(statuses) >= 2:
        anomaly = f"状態のラベルが複数（{', '.join(statuses)}）"
    if EPIC in it.labels:
        return None, "親タスク", anomaly
    waits = [s for s in statuses if s in STATUS_WAIT]
    if waits:
        return None, f"待ち（{waits[0]}）", anomaly
    ranks = [STATUS_RANK[s] for s in statuses if s in STATUS_RANK]
    if ranks:
        r = min(ranks)
        return r, next(s for s, v in STATUS_RANK.items() if v == r), anomaly
    if not statuses:
        return None, "状態のラベルが無い", "状態のラベルが無い"
    return None, f"未知の状態（{', '.join(statuses)}）", f"未知の状態（{', '.join(statuses)}）"


def label_anomalies(it: Item, now: float | None, doing_stale_h: float) -> list[str]:
    """1 つの項目のラベルの不整合（R-ORC-12）。親タスクは担当だけを見る。"""
    out = []
    owners = sorted(l for l in it.labels if l.startswith("owner:"))
    if not owners:
        out.append("担当のラベルが無い")
    elif len(owners) >= 2:
        out.append(f"担当のラベルが複数（{', '.join(owners)}）")
    if EPIC in it.labels:
        return out
    _, _, st = classify_item(it)
    if st:
        out.append(st)
    if now is not None and "status:doing" in it.labels:
        t = _parse_ts(it.updated_at)
        if t is not None and now - t > doing_stale_h * 3600:
            out.append(f"status:doing のまま {int((now - t) // 3600)} 時間更新が無い")
    return out


def _parse_ts(s: str) -> float | None:
    import datetime as dt
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _matches(it: Item, rule: dict) -> bool:
    if rule["repo"] != it.repo:
        return False
    if "kind" in rule and it.kind not in rule["kind"]:
        return False
    return set(rule["labels_all"]) <= it.labels


def signature(items: list[Item]) -> str:
    """仕事の集合の要約（番号・ラベル・更新の時刻）。後の起動の判定で「変わったか」を見る。"""
    h = hashlib.sha256()
    for it in sorted(items, key=lambda x: (x.repo, x.number)):
        h.update(f"{it.repo}#{it.number}|{','.join(sorted(it.labels))}|{it.updated_at}\n".encode())
    return h.hexdigest()[:16]


def judge(cfg: dict, reads: dict[str, RepoRead], sessions: dict[str, dict] | None = None,
          now: float | None = None, doing_stale_h: float = DEFAULT_DOING_STALE_H) -> dict:
    anomalies: dict[tuple[str, int], str] = {}
    for rk, rd in reads.items():
        if rd.ok:
            for it in rd.items:
                found = label_anomalies(it, now, doing_stale_h)
                if found:
                    anomalies[(it.repo, it.number)] = "；".join(found)
    anomaly_role = cfg.get("dispatch", {}).get("anomaly_role")
    out_roles = []
    for role_key in sorted(cfg["roles"]):
        role = cfg["roles"][role_key]
        repos = sorted({q["repo"] for q in role["queue"]})
        unread = [r for r in repos if not reads.get(r, RepoRead(False)).ok]
        work: dict[tuple[str, int], tuple[int, str, Item]] = {}
        excluded = 0
        for rk in repos:
            rd = reads.get(rk)
            if not rd or not rd.ok:
                continue
            for it in rd.items:
                if not any(_matches(it, q) for q in role["queue"]):
                    continue
                rank, why, _ = classify_item(it)
                if rank is None:
                    excluded += 1
                    continue
                work[(it.repo, it.number)] = (rank, why, it)
        items = sorted(work.values(), key=lambda x: (x[0], x[2].repo, x[2].number))
        if role_key == anomaly_role and anomalies:
            reason_extra = f"ラベルの不整合が {len(anomalies)} 件"
        else:
            reason_extra = None
        if items:
            wake, reason = True, f"仕事が {len(items)} 件（最優先 {items[0][2].repo}#{items[0][2].number} {items[0][1]}）"
            if reason_extra:
                reason += f"。{reason_extra}"
        elif reason_extra:
            wake, reason = True, reason_extra
        elif unread:
            wake, reason = None, f"読めないリポジトリ（{', '.join(unread)}）があり、仕事の有無を決められない"
        else:
            wake, reason = False, "仕事が無い"
        entry: dict[str, Any] = {
            "role": role_key,
            "wake": wake,
            "reason": reason,
            "work": [{"repo": it.repo, "number": it.number, "kind": it.kind, "status": why}
                     for _, why, it in items],
            "excluded": excluded,
            "signature": signature([it for _, _, it in items]),
            "unread_repos": unread,
        }
        if sessions is not None:
            s = sessions.get(role_key)
            entry["session_state"] = s.get("state") if s else None
            entry["last_active"] = s.get("last_active") if s else None
            if wake and s and s.get("state") == "running":
                entry["wake"], entry["reason"] = False, reason + "。ただしセッションが動作中なので起こさない"
            elif wake and s and s.get("state") == "rate_limited" and s.get("reset_passed") is False:
                entry["wake"], entry["reason"] = False, reason + "。ただし利用枠の解除の前なので起こさない"
            elif not s or s.get("state") == "unknown":
                entry["reason"] = reason + "（セッションの状態は不明）"
        out_roles.append(entry)
    return {
        "repos": {k: {"ok": v.ok, "open_items": len(v.items), "error": v.error} for k, v in sorted(reads.items())},
        "roles": out_roles,
        "anomalies": [{"repo": r, "number": n, "problem": p} for (r, n), p in sorted(anomalies.items())],
    }


def read_all(cfg: dict, fetch: Callable[[str, str], RepoRead] = fetch_gh) -> dict[str, RepoRead]:
    needed = sorted({q["repo"] for r in cfg["roles"].values() for q in r["queue"]})
    return {k: fetch(k, cfg["repositories"][k]["url"]) for k in needed}
