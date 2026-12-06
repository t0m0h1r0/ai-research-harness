"""GitHub のキューの判定（読み取りだけ・dry-run）。#5、R-ORC-2〜5・12、R-SAFE-1

役割ごとに「起こすべきか」と「その理由」を、LLM を使わずに決める。材料は、開いている Issue・PR の
番号・種類・ラベル・更新の時刻（本文と題名は読まない。R-ORC-4、R-SEC-6）、セッションの状態（#4）、
前回の実行の記録（ローカルの状態のファイル。この道具は読むだけ）。
GitHub への呼び出しは、リポジトリごとに 1 回の一覧（ページ送りを含む）。

**原則（R-SAFE-1）：確かめられないときは起こさない。** wake は true（起こす）・false（起こさない）・
null（不明のため起こさない）の 3 つ。null も起こさない。

項目の扱い（上から順）
  Q1 `type:epic` → 除く（親タスク）
  Q2 構造の不整合（担当のラベルが無い・複数、状態のラベルが無い・複数・未知）→ どの役割の根拠にもしない。
     anomalies に出し、dispatch.anomaly_role（F）に知らせる（R-ORC-12）。
     **例外（K3、F 7452920152 の (1)）**：役割の `needs:<役割>` の札で当たった項目は、担当・状態のラベルの不整合で
     その役割から除かない（判定を頼まれた側の仕事。担当が別でも数える）。状態のラベルが無ければ review の順位で数える。
     未知の状態だけの物は除く（確かめられない）。anomalies には今までどおり出す
  Q3 `status:blocked`・`status:backlog` → 除く（待ち）
  Q4 `status:doing`(1)・`status:decision`(2)・`status:review`(3)・`status:ready`(4) → 仕事。
     並びは（状態の順、優先度 p0→p1→p2→なし、リポジトリ、番号）。規約の 6 節（doing → review → ready、優先度の高い順）
  （`status:doing` のまま長時間の更新が無いものは、注意として anomalies に出すが、仕事からは除かない）

役割の判定（上から順。最初に当たったもの）
  W1 役割のキューのリポジトリのどれかを読めない → null（unread）
  W2 セッションの状態を確かめていない・不明 → null（session-unknown）。同じ役割の生きた登録が複数 → null（session-duplicate。F に知らせる）
     セッションの最後のターンが失敗（failed）で、前回の実行の記録が失敗でない → null（session-failed）
  W3 セッションが動作中 → false（running）。利用枠の解除の前 → false（rate-limited）
  W4 前回の実行の記録が壊れている → null（state-invalid）
  W5 前回の失敗が続き、再試行の上限に達した → false（retry-limit）。F に知らせる
     前回が失敗で、再試行の間隔の前 → false（retry-wait）。**ほかのどの理由でも起こさない**（失敗した実行自身がキューを変えても）
  W6 起こす理由（どれか 1 つ。優先の順）：
       retry         前回が失敗で、上限の前、再試行の間隔（倍々）を過ぎた
       limit-lifted  前回が利用枠で止まり、解除の時刻を過ぎた
       job-done      前回の実行の後に、ジョブが終わった
       queue-changed 仕事の集合の要約（signature）が前回の実行のときと違う（前回の記録が無い場合を含む）
       unfinished    要約は同じだが `status:doing` の仕事があり、前回が完了でない終わり方か、前回から resume_after を過ぎた
       anomaly       （anomaly_role だけ）不整合・通知の集合が前回と違う
     → true
  W7 どれにも当たらない → false（none：仕事が無い、または前回の実行の後に変化が無い）
再試行の間隔は retry_backoff × 2^(連続の失敗の回数 - 1)、上限は retry_max（設定の dispatch。既定は下の DEFAULTS）。
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from dataclasses import dataclass, field
from typing import Any, Callable

STATUS_RANK = {"status:doing": 1, "status:decision": 2, "status:review": 3, "status:ready": 4}
PRIORITY_RANK = {"priority:p0": 0, "priority:p1": 1, "priority:p2": 2}
END_REASONS = {"completed", "interrupted", "rate_limited", "failed", "timeout"}
DEFAULTS = {"retry_max": 3, "retry_backoff": "10min", "resume_after": "2h", "doing_stale": "48h"}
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


STRUCTURAL = "structural"
STALE = "stale"


def label_anomalies(it: Item, now: float | None, doing_stale_h: float) -> list[tuple[str, str]]:
    """1 つの項目のラベルの不整合（R-ORC-12）。(種類, 説明) の一覧。種類は structural（根拠にしない）か stale（注意だけ）。"""
    out = []
    owners = sorted(l for l in it.labels if l.startswith("owner:"))
    if not owners:
        out.append((STRUCTURAL, "担当のラベルが無い"))
    elif len(owners) >= 2:
        out.append((STRUCTURAL, f"担当のラベルが複数（{', '.join(owners)}）"))
    if EPIC in it.labels:
        return out
    prios = sorted(l for l in it.labels if l in PRIORITY_RANK)
    if len(prios) >= 2:
        out.append((STRUCTURAL, f"優先度のラベルが複数（{', '.join(prios)}）"))
    _, _, st = classify_item(it)
    if st:
        out.append((STRUCTURAL, st))
    if now is not None and "status:doing" in it.labels:
        t = _parse_ts(it.updated_at)
        if t is not None and now - t > doing_stale_h * 3600:
            out.append((STALE, f"status:doing のまま {int((now - t) // 3600)} 時間更新が無い"))
    return out


def priority_of(it: Item) -> str | None:
    ps = sorted(l for l in it.labels if l in PRIORITY_RANK)
    return ps[0].split(":")[1] if ps else None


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


def _duration(text: str) -> float:
    m = re.fullmatch(r"(\d+)(s|min|h|d)", text)
    if not m:
        raise ValueError(f"期間の形でない: {text!r}")
    return int(m.group(1)) * {"s": 1, "min": 60, "h": 3600, "d": 86400}[m.group(2)]


def _valid_last(d: Any) -> bool:
    if not isinstance(d, dict):
        return False
    if d.get("end_reason") not in END_REASONS:
        return False
    if _parse_ts(str(d.get("ended_at", ""))) is None or not isinstance(d.get("signature"), str):
        return False
    cf = d.get("consecutive_failures", 0)
    if not isinstance(cf, int) or isinstance(cf, bool) or cf < 0:
        return False
    if d.get("resets_at") is not None and _parse_ts(str(d["resets_at"])) is None:
        return False
    jd = d.get("jobs_done_since", [])
    return isinstance(jd, list)


def judge(cfg: dict, reads: dict[str, RepoRead], sessions: dict[str, dict] | None = None,
          now: float | None = None, doing_stale_h: float = DEFAULT_DOING_STALE_H,
          state: dict | None = None) -> dict:
    """sessions=None はセッションの状態を確かめていない（全ての役割が null）。state は前回の実行の記録
    （{"roles": {役割: {"last_run": {...}}}}）。None は記録なし（初回）。"""
    disp = cfg.get("dispatch", {})
    if "doing_stale" in disp:
        doing_stale_h = _duration(disp["doing_stale"]) / 3600
    retry_max = int(disp.get("retry_max", DEFAULTS["retry_max"]))
    backoff = _duration(disp.get("retry_backoff", DEFAULTS["retry_backoff"]))
    resume_after = _duration(disp.get("resume_after", DEFAULTS["resume_after"]))
    anomaly_role = disp.get("anomaly_role")

    anomalies: dict[tuple[str, int], list[tuple[str, str]]] = {}
    for rd in reads.values():
        if rd.ok:
            for it in rd.items:
                found = label_anomalies(it, now, doing_stale_h)
                if found:
                    anomalies[(it.repo, it.number)] = found
    structural = {k for k, v in anomalies.items() if any(kind == STRUCTURAL for kind, _ in v)}
    notifications: list[dict] = []
    # 状態の記録の形：指定があるのに全体・roles の形が違えば、全ての役割を不明にする（初回と扱わない）
    state_broken = state is not None and (not isinstance(state, dict) or not isinstance(state.get("roles", {}), dict))
    roles_state = state.get("roles", {}) if (isinstance(state, dict) and not state_broken) else {}

    out_roles = []
    for role_key in sorted(cfg["roles"]):
        role = cfg["roles"][role_key]
        repos = sorted({q["repo"] for q in role["queue"]})
        unread = [r for r in repos if not reads.get(r, RepoRead(False)).ok]
        work: dict[tuple[str, int], tuple[tuple, str, Item]] = {}
        excluded = excluded_anom = 0
        for rk in repos:
            rd = reads.get(rk)
            if not rd or not rd.ok:
                continue
            for it in rd.items:
                if not any(_matches(it, q) for q in role["queue"]):
                    continue
                via_needs = f"needs:{role_key}" in it.labels   # 判定の札（K3 の (1)）
                if (it.repo, it.number) in structural and not via_needs:
                    excluded_anom += 1
                    continue
                rank, why, _ = classify_item(it)
                if rank is None and via_needs and EPIC not in it.labels \
                        and not any(l.startswith("status:") for l in it.labels):
                    rank, why = STATUS_RANK["status:review"], f"needs:{role_key}（状態のラベルが無い）"
                if rank is None:
                    if (it.repo, it.number) in structural and not (why.startswith("待ち") or why == "親タスク"):
                        excluded_anom += 1
                    else:
                        excluded += 1
                    continue
                pr = priority_of(it)
                key = (rank, PRIORITY_RANK.get(f"priority:{pr}", 9), it.repo, it.number)
                work[(it.repo, it.number)] = (key, why, it)
        items = sorted(work.values(), key=lambda x: x[0])
        sig_items = [it for _, _, it in items]
        sig = signature(sig_items)
        if role_key == anomaly_role:
            anom_sig = hashlib.sha256(repr(sorted(structural)).encode()).hexdigest()[:16]
        else:
            anom_sig = None
        entry: dict[str, Any] = {
            "role": role_key,
            "wake": None, "reason_kind": "", "reason": "",
            "work": [{"repo": it.repo, "number": it.number, "kind": it.kind, "status": why,
                      "priority": priority_of(it)} for _, why, it in items],
            "excluded": excluded,
            "excluded_anomalous": excluded_anom,
            "signature": sig,
            "anomaly_signature": anom_sig,
            "unread_repos": unread,
        }
        s = sessions.get(role_key) if sessions is not None else None
        entry["session_state"] = (s or {}).get("state") if sessions is not None else "not-checked"
        entry["last_active"] = (s or {}).get("last_active")
        rs = roles_state.get(role_key)
        role_state_broken = state_broken or (rs is not None and not isinstance(rs, dict))
        last = rs.get("last_run") if isinstance(rs, dict) else None

        def decide(wake, kind, reason):
            entry["wake"], entry["reason_kind"], entry["reason"] = wake, kind, reason

        doing = any(it.labels and "status:doing" in it.labels for it in sig_items)
        if unread:
            decide(None, "unread", f"読めないリポジトリ（{', '.join(unread)}）がある")
        elif sessions is None:
            decide(None, "session-unknown", "セッションの状態を確かめていない")
        elif not s or s.get("state") not in ("idle", "running", "rate_limited", "failed"):
            # 起こしてよい状態を列挙する（列挙に無い値は不明。R-SAFE-1、C の軽微）
            decide(None, "session-unknown", "セッションの状態が不明か、知らない値")
        elif s.get("duplicates", 0):
            decide(None, "session-duplicate", "同じ役割の生きたセッションが複数（二重の稼働のおそれ）")
            notifications.append({"role": role_key, "problem": "セッションの重複"})
        elif s.get("state") == "running":
            decide(False, "running", "セッションが動作中（同じ会話に同時に指示しない）")
        elif s.get("state") == "rate_limited" and s.get("reset_passed") is not True:
            decide(False, "rate-limited", "利用枠で停止中（解除の前、または解除の時刻が不明）")
        elif role_state_broken or (last is not None and not _valid_last(last)):
            decide(None, "state-invalid", "前回の実行の記録の形が違う・読めない")
        elif s.get("state") == "failed" and not (last and last["end_reason"] in ("failed", "timeout")):
            decide(None, "session-failed", "セッションの最後のターンが失敗。再試行の記録が無いので起こさない")
        else:
            ended = _parse_ts(last["ended_at"]) if last else None
            end_reason = last["end_reason"] if last else None
            failures = last.get("consecutive_failures", 0) if last else 0
            reasons = []
            if last and end_reason in ("failed", "timeout"):
                if failures >= retry_max:
                    decide(False, "retry-limit", f"失敗が {failures} 回続き、再試行の上限（{retry_max}）に達した")
                    notifications.append({"role": role_key, "problem": "再試行の上限"})
                    out_roles.append(entry)
                    continue
                wait = backoff * (2 ** max(0, failures - 1))
                if now is None or ended is None or now - ended < wait:
                    decide(False, "retry-wait", f"前回が {end_reason}（{failures} 回目）。再試行の間隔 {int(wait // 60)} 分の前")
                    out_roles.append(entry)
                    continue
                reasons.append(("retry", f"前回が {end_reason}（{failures} 回目）。間隔 {int(wait // 60)} 分を過ぎた"))
            if last and end_reason == "rate_limited":
                ra = _parse_ts(str(last.get("resets_at") or ""))
                if ra is not None and now is not None and now >= ra:
                    reasons.append(("limit-lifted", "前回は利用枠で停止。解除の時刻を過ぎた"))
            if last and last.get("jobs_done_since"):
                reasons.append(("job-done", f"前回の実行の後にジョブが {len(last['jobs_done_since'])} 件終わった"))
            if items and (last is None or last["signature"] != sig):
                reasons.append(("queue-changed", f"仕事が {len(items)} 件で、前回の実行の後に変わった"
                                if last else f"仕事が {len(items)} 件（前回の実行の記録なし）"))
            if items and last is not None and last["signature"] == sig and doing:
                if end_reason != "completed" or (now is not None and ended is not None and now - ended >= resume_after):
                    reasons.append(("unfinished", "status:doing の仕事が未完了のまま"))
            if anom_sig is not None and structural and (not rs or rs.get("anomaly_signature") != anom_sig):
                reasons.append(("anomaly", f"ラベルの不整合が {len(structural)} 件"))
            if reasons and not items and not any(k in ("job-done", "anomaly", "limit-lifted", "retry") for k, _ in reasons):
                reasons = []
            if reasons:
                kind, why = reasons[0]
                decide(True, kind, why + (f"。最優先 {items[0][2].repo}#{items[0][2].number} {items[0][1]}" if items else ""))
                entry["other_reasons"] = [k for k, _ in reasons[1:]]
            elif not items:
                decide(False, "none", "仕事が無い")
            else:
                decide(False, "none", "前回の実行の後に変化が無い")
        out_roles.append(entry)
    if anomaly_role and anomaly_role in cfg["roles"]:
        for n in notifications:
            n["notify"] = anomaly_role
    return {
        "repos": {k: {"ok": v.ok, "open_items": len(v.items), "error": v.error} for k, v in sorted(reads.items())},
        "roles": out_roles,
        "anomalies": [{"repo": r, "number": n, "kind": ("structural" if (r, n) in structural else "stale"),
                       "problem": "；".join(d for _, d in v)} for (r, n), v in sorted(anomalies.items())],
        "notifications": notifications,
    }


def read_all(cfg: dict, fetch: Callable[[str, str], RepoRead] = fetch_gh) -> dict[str, RepoRead]:
    needed = sorted({q["repo"] for r in cfg["roles"].values() for q in r["queue"]})
    return {k: fetch(k, cfg["repositories"][k]["url"]) for k in needed}
