"""Codex の接ぎ手（読むだけの所）。関数の並びと返す形は claude.py と同じ。

確かめた所：https://learn.chatgpt.com/docs/app-server と /docs/developer-commands?surface=cli（2027-01-02 に開いた。その日の変更の
記録の一番新しい版は 0.180.0）。文書で字を確かめていない物は、推し量らずに Missing を投げる。会話の `cwd` と、一覧の `limit`・
`nextCursor` は、文書の例に見なかった：前の 2 つは experiments/codex-lab/lab/control.py が使う形で、続きの字は、在れば必ずたどる。
会話は app-server に聞く：Source の call に (名, 引数) → 答え の関数を渡す。見えるのは、そのサーバが持つ会話だけ。
"""

from __future__ import annotations

import os
from typing import Any, Iterator, NoReturn

from . import Missing, Source, Unknown, processes

NAME, TITLE = "codex", "Codex"
STATES = {"inProgress": "open", "completed": "done", "interrupted": "stopped", "failed": "error"}


def _missing(function: str, why: str) -> NoReturn:
    raise Missing(NAME, function, why)


def _call(source: Source, method: str, params: dict) -> dict:
    if source.call is None:
        raise Unknown("app-server への口が渡されていない")
    try:
        got = source.call(method, params)
    except Exception as e:                            # noqa: BLE001  通信の誤りの型は、口を渡す側で違う
        raise Unknown(f"{method}（{type(e).__name__}）") from e
    if not isinstance(got, dict):
        raise Unknown(f"{method} の答えの形")
    return got


# ---------------------------------------------------------------- 処理・版・会話

def _command(argv: list[str]) -> list[str]:
    """製品の名より後ろの引数（node から起こした形も）。この製品でなければ空。先頭は製品の名。"""
    name = os.path.basename(argv[0])
    if name == NAME or name.startswith("codex-"):
        return argv
    if name == "node":
        at = next((i for i, a in enumerate(argv[1:3], 1) if os.path.basename(a) in ("codex", "codex.js")), 0)
        return argv[at:] if at else []
    return []


def kind(argv: list[str]) -> str:
    """"session"（会話）・"bridge"（remote-control）・"server"（app-server）。"""
    return {"remote-control": "bridge", "app-server": "server"}.get((_command(argv)[1:2] or [""])[0], "session")


def procs(proc: str = "/proc") -> list[dict[str, Any]]:
    """この製品の処理：pid・argv・cwd（読めなければ None）・kind・engine。"""
    return [dict(pid=pid, argv=argv, cwd=cwd, kind=kind(argv), engine=NAME) for pid, argv, cwd in processes(proc) if _command(argv)]


def version(source: Source) -> str:
    _missing("version", "版を出す引数の記載を、開いた文書に見なかった")


def sessions(source: Source, place: str) -> list[dict[str, Any]]:
    """サーバが今持っている会話：id・name・pid（会話ごとの番号は無いので None）・cwd・state（status の type の字）。
    place は使わない（ほかの場所の会話も返す）。形の分からない会話が在れば Unknown（seen にその前まで）。"""
    ids, cursor = [], None
    while True:
        got = _call(source, "thread/loaded/list", dict(limit=100, **({"cursor": cursor} if cursor else {})))
        if not isinstance(got.get("data"), list) or not all(isinstance(i, str) and i for i in got["data"]):
            raise Unknown("会話の一覧")
        ids += got["data"]
        after = got.get("nextCursor")
        if not after:
            break
        if after == cursor:
            raise Unknown("会話の一覧の続き")
        cursor = after
    out: list[dict[str, Any]] = []
    for i in ids:
        t = _call(source, "thread/read", dict(threadId=i)).get("thread")
        try:
            if t["id"] != i or not isinstance(t["cwd"], str) or not isinstance(t["status"]["type"], str):
                raise TypeError("thread")
            out.append(dict(id=i, name=t.get("name") or "", pid=None, cwd=os.path.realpath(t["cwd"]), state=t["status"]["type"]))
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            raise Unknown("会話の一覧の行", seen=out) from e
    return out


def own_session(env: Any) -> str:
    _missing("own_session", "会話の中で自分の識別を渡す環境の変数の記載を、開いた文書に見なかった")


# ---------------------------------------------------------------- 会話の記録の場所と行（docs/engine-commonize.md の 3 節：記録の形は安定でない）

def _no_records(function: str) -> NoReturn:
    _missing(function, "会話の記録のファイルは読まない（形が安定でない）。会話は app-server に聞く")


def records_dir(home: str, place: str) -> str:
    _no_records("records_dir")


def transcript(source: Source, session: str) -> str:
    _no_records("transcript")


def transcripts(source: Source) -> list[tuple[str, str, str | None]]:
    _no_records("transcripts")


def records(path: str, *, follow: bool = True) -> Iterator[dict]:
    _no_records("records")


def answer(d: dict) -> dict[str, Any] | None:
    _no_records("answer")


def tokens(d: dict) -> tuple[str, dict[str, int]] | None:
    _no_records("tokens")


# ---------------------------------------------------------------- 会話から読む物

def observed(source: Source, session: str) -> list[dict[str, Any]]:
    _missing("observed", "thread/read の答えに、実際に答えたモデルと深さの欄の記載を見なかった（設定の値で代えない）")


def same_model(want: str, got: str) -> bool:
    """決めた名と見た名が同じか（字のまま比べる）。"""
    if not (isinstance(want, str) and want and isinstance(got, str) and got):
        raise Unknown("モデルの名")
    return got == want


def _failure(error: Any) -> str:
    info = error.get("codexErrorInfo") if isinstance(error, dict) else None
    if isinstance(info, dict) and info:
        info = next(iter(info))
    return "rate_limit" if info == "usageLimitExceeded" else info if isinstance(info, str) and info else "unknown"


def turns(source: Source, session: str) -> list[dict[str, Any]]:
    """順番を、始まりの順に：id・state（open＝途中、done、stopped＝人が止めた、error）・error（種類。利用枠は "rate_limit"）。"""
    t = _call(source, "thread/read", dict(threadId=session, includeTurns=True)).get("thread")
    out: list[dict[str, Any]] = []
    try:
        if t["id"] != session or not isinstance(t["turns"], list):
            raise TypeError("thread")
        for x in t["turns"]:
            state = STATES[x["status"]]
            out.append(dict(id=x["id"], state=state, error=_failure(x.get("error")) if state == "error" else None))
    except (KeyError, TypeError, AttributeError) as e:
        raise Unknown("会話の順番", seen=out) from e
    return out


def helpers(source: Source, session: str | None = None, since: float | None = None) -> list[dict[str, Any]]:
    _missing("helpers", "副のモデルの欄の記載を見なかった（0 体とは数えない）")


def spent(source: Source, session: str, since: Any = None, until: Any = None, *, gap: int = 300, watch: int = 3) -> dict[str, Any]:
    _missing("spent", "消費の知らせ（thread/tokenUsage/updated）の中の欄の記載を見なかった")


# ---------------------------------------------------------------- 道具の前の hook（docs/engine-gate.md の ②。Claude の側は、まだ hooks/team_gate.py の中）

def hook_read(text: str) -> dict[str, Any]:
    _missing("hook_read", "hook の入力の欄・道具の名・副の見分けを、実物で確かめていない")


def hook_write(why: str) -> str:
    _missing("hook_write", "断りの出力の形を、実物で確かめていない")


# ---------------------------------------------------------------- 利用枠

def usage(source: Source, cwd: str, *, probe: bool = False, timeout: float = 120, env: dict | None = None) -> dict:
    _missing("usage", "account/rateLimits/read は在るが、返す欄の名を確かめていない（枠が余っている事にしない）")
