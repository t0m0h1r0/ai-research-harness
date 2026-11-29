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

# ---- 出力に写す値の検査（E の Major 3）：既知の形に合う値だけを出し、外れたら「未知の値」にする
UNKNOWN_VALUE = "未知の値"
_TOKEN = re.compile(r"^[a-z][a-z0-9_]{0,39}$")          # error・apiError・apiErrorType・stop_reason の形
_VERSION = re.compile(r"^\d{1,3}\.\d{1,3}\.\d{1,4}$")
_MODEL = re.compile(r"^claude-[a-z0-9]+(-[a-z0-9]+){0,6}$")
_REG_STATUS = {"busy", "idle"}


def safe_token(v: Any) -> str:
    return v if isinstance(v, str) and _TOKEN.match(v) else UNKNOWN_VALUE


def safe_status_code(v: Any) -> str:
    return str(v) if isinstance(v, int) and not isinstance(v, bool) and 100 <= v <= 599 else UNKNOWN_VALUE


def safe_version(v: Any) -> str:
    return v if isinstance(v, str) and _VERSION.match(v) else UNKNOWN_VALUE


def safe_reg_status(v: Any) -> str:
    return v if v in _REG_STATUS else UNKNOWN_VALUE


def safe_model(v: Any) -> str | None:
    if v is None:
        return None
    return v if isinstance(v, str) and _MODEL.match(v) else UNKNOWN_VALUE


def safe_ts(v: Any) -> str:
    """記録の時刻を、読んで書き直した形でだけ出す（自由な文字列を写さない）。"""
    return _iso(parse_ts(v)) or UNKNOWN_VALUE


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
    proc_start: str | None = None  # /proc/<pid>/stat の 22 番目（開始の時刻）。pid の再利用の判別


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
    attention: bool = False
    last_active: float | None = None  # 登録の statusUpdatedAt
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
            "last_model": safe_model(self.last_model),
            "registry_status": None if self.registry_status is None else safe_reg_status(self.registry_status),
            "last_active": _iso(self.last_active),
            "duplicates": self.duplicates,
            "evidence": self.evidence,
        }
        if include_ids:
            d["session_id"] = self.session_id
            d["pid"] = self.pid
        return d

    @property
    def needs_attention(self) -> bool:
        """人か復帰の仕組みが対応すべき状態か（判定は classify と detect が attention に入れる）。"""
        return self.attention or self.duplicates > 0


# ---------------------------------------------------------------- 時刻

def _iso(t: float | None) -> str | None:
    if t is None:
        return None
    try:
        return _dt.datetime.fromtimestamp(t, _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (OverflowError, ValueError, OSError):
        return None


# 秒の UNIX 時刻として受け入れる範囲（2001〜2286 年）。外れた値（ミリ秒など）は「無い」と扱う。
_EPOCH_MIN, _EPOCH_MAX = 1e9, 1e10


def _plausible_epoch(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and _EPOCH_MIN <= v <= _EPOCH_MAX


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
    sdir = os.path.join(claude_home, "sessions")
    if not os.path.isdir(sdir):
        return entries, ["セッションの登録の場所が無い（--claude-home を確かめる）"]
    for n, path in enumerate(sorted(glob.glob(os.path.join(sdir, "*.json"))), start=1):
        base = f"登録 {n} 番目"  # ファイルの名前（pid）は出さない（E の Major 2）
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError) as e:
            errors.append(f"{base}：読めない（{type(e).__name__}）")
            continue
        if not isinstance(d, dict):
            errors.append(f"{base}：想定外の形")
            continue
        su = d.get("statusUpdatedAt")
        entries.append(RegistryEntry(
            pid=d.get("pid") if isinstance(d.get("pid"), int) and not isinstance(d.get("pid"), bool) else None,
            session_id=d.get("sessionId") if isinstance(d.get("sessionId"), str) else None,
            name=d.get("name") if isinstance(d.get("name"), str) else None,
            cwd=d.get("cwd") if isinstance(d.get("cwd"), str) else None,
            status=d.get("status") if isinstance(d.get("status"), str) else None,
            status_updated_at=su / 1000.0 if isinstance(su, (int, float)) else None,
            version=d.get("version") if isinstance(d.get("version"), str) else None,
            source=base,
            proc_start=str(d["procStart"]) if isinstance(d.get("procStart"), (str, int)) else None,
        ))
    return entries, errors


def _proc_starttime(pid: int) -> str | None:
    try:
        with open(f"/proc/{pid}/stat", encoding="ascii", errors="replace") as f:
            return f.read().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return None


def pid_alive(pid: int | None, proc_start: str | None = None) -> bool | None:
    """プロセスが生きているか。proc_start があれば開始の時刻も照合し、pid の再利用を「無い」とする。"""
    if pid is None:
        return None
    try:
        os.kill(pid, 0)  # 信号 0 は送らない（存在の確認だけ）
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    except OSError:
        return None
    if proc_start is not None:
        st = _proc_starttime(pid)
        if st is not None and st != proc_start:
            return False  # 同じ pid の別のプロセス
    return True


def entry_alive(e: RegistryEntry) -> bool | None:
    return pid_alive(e.pid, e.proc_start)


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


def _resets_at(r: dict) -> tuple[float | None, bool]:
    """(解除の時刻 or None, 範囲外の値があったか)。"""
    cands = []
    p = r.get("apiErrorParams")
    if isinstance(p, dict) and isinstance(p.get("rate_limit_info"), dict):
        cands.append(p["rate_limit_info"].get("resetsAt"))
    q = r.get("quotaLimits")
    if isinstance(q, dict):
        cands.append(q.get("resetsAt"))
    bad = False
    for c in cands:
        if c is None:
            continue
        if _plausible_epoch(c):
            return float(c), bad
        bad = True
    return None, bad


def describe_last(records: list[dict]) -> str:
    """最後の状態の短い説明（プロセスが無い場合の理由に使う）。"""
    if not records:
        return "記録なし"
    last_asst = next((r for r in reversed(records) if r.get("type") == "assistant"), None)
    last = records[-1]
    if last_asst is not None and _is_api_error(last_asst):
        if _is_rate_limit(last_asst):
            t, _ = _resets_at(last_asst)
            return f"利用枠の誤り（解除の予定 {_iso(t) or '不明'}）"
        return f"API の誤り（{safe_token(last_asst.get('error'))}）"
    if last.get("type") == "user":
        return f"応答の途中（最後が user の記録 {safe_ts(last.get('timestamp'))}）"
    return f"正常の応答（{safe_ts(last.get('timestamp'))}）"


def _last_model(records: list[dict]) -> str | None:
    for r in reversed(records):
        if _is_ok_assistant(r):
            return r["message"]["model"]
    return None


# ---------------------------------------------------------------- 判定

DEFAULT_STALE = 2 * 3600.0


def classify(role: str, entry: RegistryEntry | None, records: list[dict] | None,
             now: float, alive: bool | None, duplicates: int = 0,
             stale: float = DEFAULT_STALE) -> Result:
    """規則（上から順に適用。docs/verification/session-state.md に同じ表）。

    1 登録が無い                        → 不明（要対応）
    2 プロセスが無い（pid の再利用を含む）→ 不明（要対応）。記録があれば最後の状態を理由に書く
    3 会話の記録が読めない・空          → 不明（要対応）
    4 最後の assistant が利用枠の誤り   → 利用枠で停止。解除の後、または解除の時刻が無く stale を超えたら要対応
                                          （例外：登録が busy で、その更新が誤りより後、かつ誤りの後の記録があるか
                                           更新から stale 以内 → 動作中）
    5 最後の assistant がほかの API の誤り → 失敗（要対応。4 と同じ例外）
    6 登録が busy                       → 動作中（最後の記録から stale を超えたら要対応）
    7 登録が idle で、最後の記録が正常に終わった assistant → 待機
    8 登録が idle で、最後が user の記録 → 不明（最後の記録から stale を超えたら要対応）
    9 未知の登録の status               → 不明（要対応）
    """
    res = Result(role=role, state=UNKNOWN, reason="", duplicates=duplicates)
    if entry is None:
        res.reason, res.attention = "セッションの登録が無い", True
        return res
    res.session_id, res.pid, res.registry_status = entry.session_id, entry.pid, entry.status
    res.last_active = entry.status_updated_at
    res.evidence.append(f"登録：status={safe_reg_status(entry.status)} version={safe_version(entry.version)}")
    if entry.pid is None or alive is None:
        res.reason, res.attention = "登録の pid が無いか、生存を確かめられない（形式の変化の可能性）", True
        return res
    if alive is False:
        res.attention = True
        res.reason = "登録のプロセスが無い（異常終了か終了）"
        if records:
            res.reason += f"。最後の記録：{describe_last(records)}"
            res.last_model = _last_model(records)
        return res
    if records is None:
        res.reason, res.attention = "会話の記録が見つからない・読めない", True
        return res
    if not records:
        res.reason, res.attention = "会話の記録に user・assistant が無い", True
        return res
    res.last_model = _last_model(records)
    last = records[-1]
    last_t = parse_ts(last.get("timestamp"))
    age = (now - last_t) if last_t is not None else None

    last_asst_idx = max((i for i, r in enumerate(records) if r.get("type") == "assistant"), default=None)
    if last_asst_idx is not None and _is_api_error(records[last_asst_idx]):
        err = records[last_asst_idx]
        err_t = parse_ts(err.get("timestamp"))
        su = entry.status_updated_at
        if (entry.status == "busy" and su is not None and err_t is not None and su > err_t
                and (last_asst_idx < len(records) - 1 or now - su <= stale)):
            res.state, res.reason = RUNNING, "誤りの後に、登録が busy に更新されている（再開済み）"
            # 規則 6 と同じ停滞の検査（C の軽微 1・E の Minor 3：busy のまま記録が進まない場合を見逃さない）
            if age is None:
                res.attention = True
                res.reason += "（最後の記録の時刻を読めない）"
            elif age > stale:
                res.attention = True
                res.reason += f"（最後の記録から {int(age // 60)} 分、更新が無い）"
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
            res.resets_at, bad = _resets_at(err)
            if bad:
                res.evidence.append("解除の時刻の値が範囲外（無いと扱う）")
            res.reset_passed = None if res.resets_at is None else now >= res.resets_at
            if res.resets_at is None:
                long = first_t is not None and now - first_t > stale
                res.attention = long
                res.reason = "利用枠の誤りが最後（解除の時刻は記録に無い" + ("、長く続いている）" if long else "）")
            elif res.reset_passed:
                res.attention = True
                res.reason = "利用枠の誤りが最後で、解除の時刻を過ぎても再開していない"
            else:
                res.reason = "利用枠の誤りが最後で、解除の時刻の前"
            res.evidence.append(f"記録 {safe_ts(err.get('timestamp'))}: error={safe_token(err.get('error'))} "
                                f"apiError={safe_token(err.get('apiError'))} "
                                f"status={safe_status_code(err.get('apiErrorStatus'))}")
            return res
        res.state, res.attention = FAILED, True
        res.stopped_at = err_t
        kind = safe_token(err.get("error")) if err.get("error") else safe_token(err.get("apiErrorType"))
        res.reason = f"API の誤りが最後（{kind}）"
        res.evidence.append(f"記録 {safe_ts(err.get('timestamp'))}: error={safe_token(err.get('error'))} "
                            f"apiErrorStatus={safe_status_code(err.get('apiErrorStatus'))}")
        return res

    if entry.status == "busy":
        res.state, res.reason = RUNNING, "登録が busy"
        if age is None:
            res.attention = True
            res.reason += "（最後の記録の時刻を読めない）"
        elif age > stale:
            res.attention = True
            res.reason += f"（最後の記録から {int(age // 60)} 分、更新が無い）"
        return res
    if entry.status == "idle" and _is_ok_assistant(last):
        res.state, res.reason = IDLE, "登録が idle で、最後の応答が正常"
        res.evidence.append(f"記録 {safe_ts(last.get('timestamp'))}: "
                            f"stop_reason={safe_token(last['message'].get('stop_reason'))}")
        return res
    if entry.status == "idle":
        res.reason = "登録が idle なのに、最後の記録が user（応答の無い入力の可能性）"
        res.attention = age is None or age > stale
        return res
    res.reason, res.attention = f"未知の登録の status（{safe_reg_status(entry.status)}）", True
    return res


# ---------------------------------------------------------------- 役割との対応

DEFAULT_NAME_PATTERN = r"^\[(?P<role>[A-Za-z])"


def _select(entries: Iterable[RegistryEntry], sel: dict[str, str]) -> list[RegistryEntry]:
    return [e for e in entries
            if (sel.get("session_id") and e.session_id == sel["session_id"])
            or (sel.get("session_name") and e.name == sel["session_name"])]


def assign_roles(entries: Iterable[RegistryEntry], name_pattern: str = DEFAULT_NAME_PATTERN,
                 explicit: dict[str, dict[str, str]] | None = None,
                 overrides: dict[str, dict[str, str]] | None = None
                 ) -> dict[str, list[RegistryEntry]]:
    """役割 → 登録の一覧。
    explicit：{役割: {"session_name": …} か {"session_id": …}}。その役割だけを対応づける（--map）。
    overrides：一部の役割だけの指定（プロファイルの session_name）。指定の無い役割は名前の型で対応づける。"""
    entries = list(entries)
    out: dict[str, list[RegistryEntry]] = {}
    if overrides:
        claimed = {id(e) for sel in overrides.values() for e in _select(entries, sel)}
        base = assign_roles([e for e in entries if id(e) not in claimed], name_pattern)
        for role, sel in overrides.items():
            base[role] = _select(entries, sel)
        return base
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
           explicit: dict[str, dict[str, str]] | None = None,
           stale: float = DEFAULT_STALE,
           overrides: dict[str, dict[str, str]] | None = None) -> tuple[list[Result], list[str]]:
    entries, errors = load_registry(claude_home)
    by_role = assign_roles(entries, name_pattern, explicit, overrides)
    wanted = roles if roles is not None else sorted(by_role)
    results = []
    for role in wanted:
        try:
            results.append(_detect_one(claude_home, now, role, by_role.get(role, []), stale))
        except Exception as e:  # 1 つの役割の想定外の値で、ほかの役割の結果を失わない
            results.append(Result(role=role, state=UNKNOWN, attention=True,
                                  reason=f"判定の中の想定外の誤り（{type(e).__name__}）"))
    return results, errors


def _detect_one(claude_home: str, now: float, role: str, cands: list[RegistryEntry],
                stale: float) -> Result:
    # 同じ役割に複数の生きている登録がある = 二重の稼働のおそれ（R-ORC-9）
    alive = {id(e): entry_alive(e) for e in cands}
    live = [e for e in cands if alive[id(e)] is not False]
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
    res = classify(role, entry, records, now, alive[id(entry)] if entry else None, dup, stale)
    if dup:
        res.evidence.append(f"同じ役割の生きている登録が {dup + 1} 件")
    return res
