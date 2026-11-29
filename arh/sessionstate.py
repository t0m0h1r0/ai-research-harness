"""役割のセッションの状態の検出器（読み取りだけ）。#4

情報源（Claude Code 2.1.332 で確かめた。公式の文書に形式の記載は無い = 内部の形式）：
  - セッションの登録： <claude_home>/sessions/<pid>.json
      name, sessionId, cwd, status（busy・idle）, statusUpdatedAt（ミリ秒）, version
  - 会話の記録： <claude_home>/projects/<cwd を符号化>/<sessionId>.jsonl
      利用枠の停止は、type=assistant, isApiErrorMessage=true, error=rate_limit の記録で、
      apiErrorParams.rate_limit_info.resetsAt（秒）または quotaLimits.resetsAt に解除の時刻がある。
      正常の応答は message.model に実際のモデル、message.stop_reason に終わり方がある。
内部の形式なので、想定と違う形を見たら「不明」に倒す（推測で判定しない）。
このモジュールは、ファイルを読むだけで、書き込み・送信・プロセスへの信号の送付をしない
（生存の確認の os.kill(pid, 0) は信号を送らない）。
"""

from __future__ import annotations

import datetime as _dt
import glob
import json
import os
import re
from dataclasses import dataclass, field
from typing import Any, Iterable

RUNNING = "running"        # 動作中
IDLE = "idle"              # 待機
RATE_LIMITED = "rate_limited"  # 利用枠で停止
FAILED = "failed"          # 失敗
UNKNOWN = "unknown"        # 不明

STATE_LABELS = {
    RUNNING: "動作中",
    IDLE: "待機",
    RATE_LIMITED: "利用枠で停止",
    FAILED: "失敗",
    UNKNOWN: "不明",
}

# 会話の流れに入る記録の種類（ほかは付帯の情報として読み飛ばす）
_TURN_TYPES = ("user", "assistant")
_RATE_LIMIT_ERRORS = {"rate_limit"}
_RATE_LIMIT_API_ERRORS = {"usage_limit_reached"}
_RATE_LIMIT_API_TYPES = {"rate_limit_error"}


@dataclass
class RegistryEntry:
    pid: int | None
    session_id: str | None
    name: str | None
    cwd: str | None
    status: str | None
    status_updated_at: float | None  # 秒
    version: str | None
    source: str


@dataclass
class Result:
    role: str
    state: str
    reason: str
    stopped_at: float | None = None
    resets_at: float | None = None
    reset_passed: bool | None = None
    last_model: str | None = None
    registry_status: str | None = None
    duplicates: int = 0
    evidence: list[str] = field(default_factory=list)
    session_id: str | None = None
    pid: int | None = None

    def to_dict(self, include_ids: bool = False) -> dict[str, Any]:
        d: dict[str, Any] = {
            "role": self.role,
            "state": self.state,
            "state_label": STATE_LABELS[self.state],
            "reason": self.reason,
            "stopped_at": _iso(self.stopped_at),
            "resets_at": _iso(self.resets_at),
            "reset_passed": self.reset_passed,
            "needs_attention": self.needs_attention,
            "last_model": self.last_model,
            "registry_status": self.registry_status,
            "duplicates": self.duplicates,
            "evidence": self.evidence,
        }
        if include_ids:
            d["session_id"] = self.session_id
            d["pid"] = self.pid
        return d

    @property
    def needs_attention(self) -> bool:
        """人か復帰の仕組みが対応すべき状態か。"""
        if self.state == FAILED:
            return True
        if self.state == RATE_LIMITED and self.reset_passed:
            return True  # 解除の時刻を過ぎても再開していない（実例の型）
        return self.duplicates > 0


# ---------------------------------------------------------------- 時刻

def _iso(t: float | None) -> str | None:
    if t is None:
        return None
    return _dt.datetime.fromtimestamp(t, _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ts(s: Any) -> float | None:
    """記録の timestamp（ISO 8601、Z 付き）を秒に。読めなければ None。"""
    if not isinstance(s, str):
        return None
    try:
        return _dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


# ---------------------------------------------------------------- 登録

def load_registry(claude_home: str) -> tuple[list[RegistryEntry], list[str]]:
    entries: list[RegistryEntry] = []
    errors: list[str] = []
    for path in sorted(glob.glob(os.path.join(claude_home, "sessions", "*.json"))):
        base = os.path.basename(path)
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError) as e:
            errors.append(f"{base}: 読めない（{type(e).__name__}）")
            continue
        if not isinstance(d, dict):
            errors.append(f"{base}: 想定外の形")
            continue
        su = d.get("statusUpdatedAt")
        entries.append(RegistryEntry(
            pid=d.get("pid") if isinstance(d.get("pid"), int) else None,
            session_id=d.get("sessionId") if isinstance(d.get("sessionId"), str) else None,
            name=d.get("name") if isinstance(d.get("name"), str) else None,
            cwd=d.get("cwd") if isinstance(d.get("cwd"), str) else None,
            status=d.get("status") if isinstance(d.get("status"), str) else None,
            status_updated_at=su / 1000.0 if isinstance(su, (int, float)) else None,
            version=d.get("version") if isinstance(d.get("version"), str) else None,
            source=base,
        ))
    return entries, errors


def pid_alive(pid: int | None) -> bool | None:
    if pid is None:
        return None
    try:
        os.kill(pid, 0)  # 信号 0 は送らない（存在の確認だけ）
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return None
    return True


def transcript_path(claude_home: str, entry: RegistryEntry) -> str | None:
    if not entry.session_id or not re.fullmatch(r"[0-9A-Za-z-]+", entry.session_id):
        return None
    if entry.cwd:
        p = os.path.join(claude_home, "projects", re.sub(r"[^A-Za-z0-9]", "-", entry.cwd),
                         entry.session_id + ".jsonl")
        if os.path.exists(p):
            return p
    hits = glob.glob(os.path.join(claude_home, "projects", "*", entry.session_id + ".jsonl"))
    return hits[0] if len(hits) == 1 else None


# ---------------------------------------------------------------- 会話の記録

def tail_turn_records(path: str, max_bytes: int = 8 << 20, chunk: int = 1 << 20) -> list[dict]:
    """記録の末尾から、本流（サブエージェントでない）の user・assistant の記録を返す。

    末尾から chunk ずつ広げ、「正常に終わった assistant の記録」が見つかるか、
    max_bytes か先頭に達したら止める（大きい記録を全部は読まない）。
    """
    size = os.path.getsize(path)
    read = 0
    records: list[dict] = []
    with open(path, "rb") as f:
        while True:
            read = min(size, read + chunk)
            f.seek(size - read)
            data = f.read(read)
            lines = data.split(b"\n")
            if read < size:
                lines = lines[1:]  # 途中から読んだ最初の行は欠けている
            records = []
            for raw in lines:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    o = json.loads(raw)
                except ValueError:
                    continue  # 書きかけの最後の行など
                if not isinstance(o, dict) or o.get("type") not in _TURN_TYPES:
                    continue
                if o.get("isSidechain") is True:
                    continue
                records.append(o)
            if read >= size or read >= max_bytes:
                return records
            if any(_is_ok_assistant(r) for r in records):
                return records


def _is_api_error(r: dict) -> bool:
    return r.get("type") == "assistant" and r.get("isApiErrorMessage") is True


def _is_ok_assistant(r: dict) -> bool:
    if r.get("type") != "assistant" or _is_api_error(r):
        return False
    m = r.get("message")
    return isinstance(m, dict) and isinstance(m.get("model"), str) and m.get("model") != "<synthetic>"


def _is_rate_limit(r: dict) -> bool:
    return (r.get("error") in _RATE_LIMIT_ERRORS
            or r.get("apiError") in _RATE_LIMIT_API_ERRORS
            or r.get("apiErrorType") in _RATE_LIMIT_API_TYPES)


def _resets_at(r: dict) -> float | None:
    cands = []
    p = r.get("apiErrorParams")
    if isinstance(p, dict) and isinstance(p.get("rate_limit_info"), dict):
        cands.append(p["rate_limit_info"].get("resetsAt"))
    q = r.get("quotaLimits")
    if isinstance(q, dict):
        cands.append(q.get("resetsAt"))
    for c in cands:
        if isinstance(c, (int, float)) and c > 0:
            return float(c)
    return None


def _last_model(records: list[dict]) -> str | None:
    for r in reversed(records):
        if _is_ok_assistant(r):
            return r["message"]["model"]
    return None


# ---------------------------------------------------------------- 判定

def classify(role: str, entry: RegistryEntry | None, records: list[dict] | None,
             now: float, alive: bool | None, duplicates: int = 0) -> Result:
    """規則（上から順に適用。docs/verification/session-state.md に同じ表）。

    1 登録が無い                        → 不明
    2 プロセスが無い                    → 不明（終了したセッション）
    3 会話の記録が読めない・空          → 不明
    4 最後の assistant が利用枠の誤り   → 利用枠で停止（ただし登録が busy で、その更新が誤りより後なら 動作中）
    5 最後の assistant がほかの API の誤り → 失敗（同上の例外）
    6 登録が busy                       → 動作中
    7 登録が idle で、最後の記録が正常に終わった assistant → 待機
    8 それ以外（idle なのに最後が user の記録、未知の status など） → 不明
    """
    res = Result(role=role, state=UNKNOWN, reason="", duplicates=duplicates)
    if entry is None:
        res.reason = "セッションの登録が無い"
        return res
    res.session_id, res.pid, res.registry_status = entry.session_id, entry.pid, entry.status
    res.evidence.append(f"登録 {entry.source}: status={entry.status}")
    if alive is False:
        res.reason = "登録のプロセスが無い"
        return res
    if records is None:
        res.reason = "会話の記録が見つからない・読めない"
        return res
    if not records:
        res.reason = "会話の記録に user・assistant が無い"
        return res
    res.last_model = _last_model(records)

    last_asst_idx = max((i for i, r in enumerate(records) if r.get("type") == "assistant"), default=None)
    busy_after = lambda t: (entry.status == "busy" and entry.status_updated_at is not None  # noqa: E731
                            and t is not None and entry.status_updated_at > t)

    if last_asst_idx is not None and _is_api_error(records[last_asst_idx]):
        err = records[last_asst_idx]
        err_t = parse_ts(err.get("timestamp"))
        if busy_after(err_t):
            res.state, res.reason = RUNNING, "誤りの後に、登録が busy に更新されている（再開済み）"
            return res
        if _is_rate_limit(err):
            # 最後の正常の応答より後の、連続した利用枠の誤りの最初を停止の時刻とする
            first_t = err_t
            for r in reversed(records[:last_asst_idx]):
                if _is_ok_assistant(r):
                    break
                if _is_api_error(r) and _is_rate_limit(r):
                    first_t = parse_ts(r.get("timestamp")) or first_t
            res.state = RATE_LIMITED
            res.stopped_at = first_t
            res.resets_at = _resets_at(err)
            res.reset_passed = None if res.resets_at is None else now >= res.resets_at
            if res.resets_at is None:
                res.reason = "利用枠の誤りが最後（解除の時刻は記録に無い）"
            elif res.reset_passed:
                res.reason = "利用枠の誤りが最後で、解除の時刻を過ぎても再開していない"
            else:
                res.reason = "利用枠の誤りが最後で、解除の時刻の前"
            res.evidence.append(f"記録 {err.get('timestamp')}: error={err.get('error')} "
                                f"apiError={err.get('apiError')} status={err.get('apiErrorStatus')}")
            return res
        res.state = FAILED
        res.stopped_at = err_t
        res.reason = f"API の誤りが最後（{err.get('error') or err.get('apiErrorType') or '種類不明'}）"
        res.evidence.append(f"記録 {err.get('timestamp')}: error={err.get('error')} "
                            f"apiErrorStatus={err.get('apiErrorStatus')}")
        return res

    if entry.status == "busy":
        res.state, res.reason = RUNNING, "登録が busy"
        return res
    last = records[-1]
    if entry.status == "idle" and _is_ok_assistant(last):
        res.state, res.reason = IDLE, "登録が idle で、最後の応答が正常"
        res.evidence.append(f"記録 {last.get('timestamp')}: stop_reason={last['message'].get('stop_reason')}")
        return res
    if entry.status == "idle":
        res.reason = f"登録が idle なのに、最後の記録が {last.get('type')}（応答の無い入力の可能性）"
    else:
        res.reason = f"未知の登録の status（{entry.status}）"
    return res


# ---------------------------------------------------------------- 役割との対応

DEFAULT_NAME_PATTERN = r"^\[(?P<role>[A-Za-z])"


def assign_roles(entries: Iterable[RegistryEntry], name_pattern: str = DEFAULT_NAME_PATTERN,
                 explicit: dict[str, dict[str, str]] | None = None
                 ) -> dict[str, list[RegistryEntry]]:
    """役割 → 登録の一覧。explicit は {役割: {"session_name": …} か {"session_id": …}}。"""
    out: dict[str, list[RegistryEntry]] = {}
    if explicit:
        for role, sel in explicit.items():
            out[role] = [e for e in entries
                         if (sel.get("session_id") and e.session_id == sel["session_id"])
                         or (sel.get("session_name") and e.name == sel["session_name"])]
        return out
    rx = re.compile(name_pattern)
    for e in entries:
        m = rx.search(e.name or "")
        if m:
            out.setdefault(m.group("role").lower(), []).append(e)
    return out


def detect(claude_home: str, now: float, roles: list[str] | None = None,
           name_pattern: str = DEFAULT_NAME_PATTERN,
           explicit: dict[str, dict[str, str]] | None = None) -> tuple[list[Result], list[str]]:
    entries, errors = load_registry(claude_home)
    by_role = assign_roles(entries, name_pattern, explicit)
    wanted = roles if roles is not None else sorted(by_role)
    results = []
    for role in wanted:
        cands = by_role.get(role, [])
        # 同じ役割に複数の生きている登録がある = 二重の稼働のおそれ（R-ORC-9）
        live = [e for e in cands if pid_alive(e.pid) is not False]
        pool = live or cands
        entry = max(pool, key=lambda e: e.status_updated_at or 0.0) if pool else None
        dup = max(0, len(live) - 1)
        records = None
        if entry is not None:
            tp = transcript_path(claude_home, entry)
            if tp:
                try:
                    records = tail_turn_records(tp)
                except OSError:
                    records = None
        res = classify(role, entry, records, now, pid_alive(entry.pid) if entry else None, dup)
        if dup:
            res.evidence.append(f"同じ役割の生きている登録が {dup + 1} 件")
        results.append(res)
    return results, errors
