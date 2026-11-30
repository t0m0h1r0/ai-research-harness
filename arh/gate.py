"""変化が無いときの巡回の省き（#81、#65 の T4 の施策 1）。読み取りだけ（GitHub は読むだけ、書くのは手元の状態のファイルだけ）。

定期の確認（F の毎時の確認など）の前に流し、前回の確認から**確認の要る変化**があるかを、LLM を使わずに決める。
変化が無ければ、その回の確認を省いてよい（何もしない）。

**原則：分からないときは起こす。** キューの判定（`arh.queue`。役割を起動する側なので「分からないときは起こさない」）と
逆で、ここで怖いのは変化の見落とし（確認を省いたせいで、判断が遅れる）。省けるのは、変化が無いと確かめられたときだけ。

  check：今の状態（スナップショット）を作り、確認済みの状態（ack）と比べる。違えば wake。今の状態を「保留」に書く。
  ack  ：確認が終わった後に、確認を始めた check の出力の pending_id を付けて流す。**その check のときの保留**を
         確認済みにする（ack の時点の状態ではない：確認の途中にほかの担当が変えた物を、確かめずに確認済みにしない）。
         番号が違う（途中に別の check が流れた）・保留が無い（読めなかった回・誤りで終わった回）なら誤り。
         check は最初に前の保留を消すので、確認が失敗して ack しなければ、次の check でもまた起こす。

スナップショット（リポジトリごと。本文・題名・コメントは読まない）
  items   開いている Issue・PR の番号・種類・全てのラベル（担当・状態・判定の札 needs:* の付け替えを拾う）
  watched 担当が自分（owner:<role>）か、status:doing・status:decision の項目の更新の時刻（コメントの相談を拾う）
  heads   開いている PR の先頭のコミット（push を拾う）
  stale   status:doing・review・decision・ready のまま、更新が --stale より古い項目の番号（時間だけで止まった物を拾う）
  sessions（任意）セッションの名前と状態の区分の表を渡したとき、止まっている区分（--stopped）の名前の集合
起こす理由（どれか。全て出す）：first-run（確認済みが無い）、state-invalid（状態のファイルが壊れている）、
  unread（読めないリポジトリがある）、heartbeat（前の確認から --heartbeat を過ぎた）、changed:<部分>（違いがある）。
"""

from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import tempfile
import time
from typing import Any, Callable

VERSION = 1
WATCH_STATUS = {"status:doing", "status:decision"}
STALE_STATUS = {"status:doing", "status:review", "status:decision", "status:ready"}
DEFAULT_STOPPED = ("failed", "blocked")
PARTS = ("items", "watched", "heads", "stale", "sessions")

_ISSUES_JQ = ".[] | {number, labels: [.labels[].name], updated_at, pr: (.pull_request != null)}"
_PULLS_JQ = ".[] | {number, sha: .head.sha}"
_SLUG = re.compile(r"^[\w.-]+/[\w.-]+$")


class GateError(Exception):
    pass


def duration(text: str) -> float:
    m = re.fullmatch(r"(\d+)(s|min|h|d)", text)
    if not m:
        raise GateError(f"期間の形でない: {text!r}")
    return int(m.group(1)) * {"s": 1, "min": 60, "h": 3600, "d": 86400}[m.group(2)]


def _ts(s: str) -> float | None:
    import datetime as dt
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except (ValueError, AttributeError):
        return None


def _gh_lines(run: Callable[..., Any], path: str, jq: str, timeout: int) -> list[dict] | None:
    try:
        p = run(["gh", "api", "--paginate", path, "--jq", jq], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if p.returncode != 0:
        return None
    out = []
    for line in (p.stdout or "").splitlines():
        if not line.strip():
            continue
        try:
            o = json.loads(line)
        except ValueError:
            return None
        if not isinstance(o, dict):
            return None
        out.append(o)
    return out


def read_repo(slug: str, role: str, now: float, stale_s: float,
              run: Callable[..., Any] | None = None, timeout: int = 60) -> dict | None:
    """1 つのリポジトリの部分のスナップショット。読めない・形が違えば None（呼ぶ側は起こす）。"""
    run = run or subprocess.run                                    # 呼ぶ時に解く（試験の網が効くように）
    issues = _gh_lines(run, f"repos/{slug}/issues?state=open&per_page=100", _ISSUES_JQ, timeout)
    pulls = _gh_lines(run, f"repos/{slug}/pulls?state=open&per_page=100", _PULLS_JQ, timeout)
    if issues is None or pulls is None:
        return None
    items, watched, stale, heads = {}, {}, [], {}
    try:
        for o in issues:
            n, labels, upd = int(o["number"]), sorted(str(x) for x in o["labels"]), str(o["updated_at"])
            items[str(n)] = ["pr" if o["pr"] else "issue"] + labels
            if f"owner:{role}" in labels or WATCH_STATUS & set(labels):
                watched[str(n)] = upd
            t = _ts(upd)
            if STALE_STATUS & set(labels) and (t is None or now - t > stale_s):
                stale.append(n)                                    # 時刻が読めない物も、止まった側に数える
        for o in pulls:
            sha = str(o["sha"])
            if not re.fullmatch(r"[0-9a-f]{40}", sha):
                return None
            heads[str(int(o["number"]))] = sha
    except (KeyError, TypeError, ValueError):
        return None
    return {"items": items, "watched": watched, "heads": heads, "stale": sorted(stale)}


def load_sessions(path: str, stopped: tuple[str, ...]) -> list[str]:
    """セッションの名前 → 状態の区分の JSON（手元の物。ID を入れない）から、止まっている名前の集合。"""
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    if not isinstance(d, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in d.items()):
        raise GateError("セッションの表は {名前: 状態の区分} の JSON")
    return sorted(k for k, v in d.items() if v in stopped)


def snapshot(repos: list[str], role: str, now: float, stale_s: float, sessions: list[str] | None,
             run: Callable[..., Any] | None = None) -> tuple[dict, list[str]]:
    """(スナップショット, 読めなかったリポジトリ)。"""
    snap: dict[str, Any] = {"repos": {}, "sessions": sessions}
    unread = []
    for slug in repos:
        r = read_repo(slug, role, now, stale_s, run)
        if r is None:
            unread.append(slug)
        else:
            snap["repos"][slug] = r
    return snap, unread


def diff(old: dict, new: dict) -> dict[str, list[str]]:
    """部分ごとに違う項目（"<repo>#<番号>" か、sessions は名前）。違いの無い部分は出さない。"""
    out: dict[str, list[str]] = {}
    repos = sorted(set(old.get("repos", {})) | set(new.get("repos", {})))
    for part in PARTS[:4]:
        ch = []
        for slug in repos:
            a = (old.get("repos", {}).get(slug) or {}).get(part)
            b = (new.get("repos", {}).get(slug) or {}).get(part)
            if a is None or b is None:
                if a != b:
                    ch.append(f"{slug}（リポジトリの増減）")
                continue
            if part == "stale":
                ch += [f"{slug}#{n}" for n in sorted(set(b) - set(a))]   # 新しく止まった物だけ（戻った物は他の部分で拾う）
            else:
                ch += [f"{slug}#{k}" for k in sorted(set(a) | set(b), key=lambda x: int(x)) if a.get(k) != b.get(k)]
        if ch:
            out[part] = ch
    a, b = old.get("sessions"), new.get("sessions")
    if b is not None and (a is None or set(b) - set(a)):
        out["sessions"] = sorted(set(b) - set(a or []))         # 新しく止まった名前（表を渡さなくなった回は比べない）
    return out


def _load_state(path: str) -> dict | None:
    """無ければ {}、壊れていれば None。"""
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict) or d.get("version") != VERSION:
        return None
    for k in ("acked", "pending"):
        v = d.get(k)
        if v is not None and not (isinstance(v, dict) and isinstance(v.get("at"), (int, float))
                                  and isinstance(v.get("snap"), dict)):
            return None
    return d


def _write_state(path: str, d: dict) -> None:
    """一時の名前に書いて rename（途中で止まっても半端な物を残さない）。mkstemp の作る 0600 のまま置く。"""
    parent = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(prefix=".gate-", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def check(state_path: str, repos: list[str], role: str, stale_s: float, heartbeat_s: float,
          sessions: list[str] | None = None, now: float | None = None,
          run: Callable[..., Any] | None = None, sessions_path: str | None = None,
          stopped: tuple[str, ...] = DEFAULT_STOPPED) -> dict:
    """{"wake": bool, "reasons": [...], "changed": {部分: [項目]}, "pending_id": 番号 or None}。
    **最初に前の保留を消す**（読めない回・途中で誤りになった回の後に、確認していない古い保留を ack させない。
    C の判定 PR #82 の重要）。読めた回だけ、新しい保留を番号つきで書く（ack はその番号を求める）。"""
    now = time.time() if now is None else now
    if not repos or not all(_SLUG.match(r) for r in repos):
        raise GateError("リポジトリは owner/name の形で 1 つ以上")
    st = _load_state(state_path)
    if st and st.get("pending") is not None:
        _write_state(state_path, {"version": VERSION, "acked": st.get("acked"), "pending": None})
    if sessions_path is not None:                               # 前の保留を消した後に読む（表が読めなくても古い保留は残らない）
        sessions = load_sessions(sessions_path, stopped)
    snap, unread = snapshot(repos, role, now, stale_s, sessions, run)
    reasons: list[str] = []
    changed: dict[str, list[str]] = {}
    if st is None:
        reasons.append("state-invalid")
        st = {}
    acked = st.get("acked")
    if unread:
        reasons.append("unread")
    if acked is None:
        if "state-invalid" not in reasons:
            reasons.append("first-run")
    else:
        if now - acked["at"] > heartbeat_s:
            reasons.append("heartbeat")
        known = {k: v for k, v in snap["repos"].items()}
        old = {"repos": {k: v for k, v in acked["snap"].get("repos", {}).items() if k in known or k not in unread},
               "sessions": acked["snap"].get("sessions")}
        changed = diff(old, {"repos": known, "sessions": snap["sessions"]})
        reasons += [f"changed:{p}" for p in PARTS if p in changed]
    pid = None
    if not unread:                                              # 読めた全体だけを保留にする（ack で確認済みになる）
        pid = secrets.token_hex(8)
        _write_state(state_path, {"version": VERSION, "acked": acked, "pending": {"at": now, "snap": snap, "id": pid}})
    return {"wake": bool(reasons), "reasons": reasons, "changed": changed,
            "unread": unread, "pending": not unread, "pending_id": pid}


def ack(state_path: str, pending_id: str) -> dict:
    """check のときの保留を確認済みにする。**番号は、確認を始めた check の出力の pending_id**：確認の途中に別の
    check が流れて保留が置き換わっていれば、誤りにする（確認していない変化を確認済みにしない。C の軽微・E の Minor 1、
    PR #82）。保留が無ければ誤り。"""
    st = _load_state(state_path)
    if not st or st.get("pending") is None:
        raise GateError("保留が無い（check の後に流す。check がリポジトリを読めなかった回は ack できない）")
    if st["pending"].get("id") != pending_id:
        raise GateError("保留の番号が違う（確認の途中に別の check が流れた。確認済みにしない：もう一度 check から）")
    _write_state(state_path, {"version": VERSION, "acked": st["pending"], "pending": None})
    return {"acked_at": st["pending"]["at"]}
