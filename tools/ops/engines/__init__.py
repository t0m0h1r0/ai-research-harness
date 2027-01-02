"""エンジンの接ぎ手を選ぶ所と、両側で使う型（docs/engine-commonize.md の 2 節）。製品の名と形は、ここに書かない。

一覧は profiles/basilisk-cupy/engines.toml の `engines`。先頭が、今の道具が既定で使う側。一覧に無い名・読めない一覧は止める。
片側に無い関数は Missing、読めなかった時は Unknown を投げる。どちらも OSError・ValueError の子にしない（読み飛ばしの except に落ちない）。
"""

from __future__ import annotations

import dataclasses
import datetime as _dt
import functools
import importlib
import os
import re
import tomllib
from typing import Any, Callable, Iterator

HERE = os.path.dirname(os.path.abspath(__file__))
PROFILE = os.path.join(HERE, "..", "..", "..", "profiles", "basilisk-cupy", "engines.toml")


class Trouble(Exception):
    """接ぎ手から答えが得られない。門と停止の確かめは「止める」と数える。"""


class Missing(Trouble):
    """その製品に無いか、在ると確かめていない。"""

    def __init__(self, engine: str, function: str, why: str):
        super().__init__(f"無い：{engine} の {function}。訳：{why}")


class Unknown(Trouble):
    """読めなかった。seen は、読めた所まで（何も読めていなければ None）。元の例外は __cause__。"""

    def __init__(self, why: str, seen: Any = None):
        super().__init__(f"読めない：{why}")
        self.seen = seen


@dataclasses.dataclass(frozen=True)
class Source:
    """読む相手。使わない欄は空のままでよい（要る欄が無ければ、関数が Unknown を投げる）。"""
    binary: str | None = None                         # 実行ファイル（無ければ製品の名）
    home: str | None = None                           # 人のホーム（全部の作業の場所の記録を見る）
    records: str | None = None                        # 1 つの作業の場所の、会話の記録の置き場（home より先に使う）
    run: Callable[..., Any] | None = None             # subprocess.run と同じ形
    call: Callable[[str, dict], Any] | None = None    # 常駐のサーバへの問い（名, 引数）→ 答え


@functools.lru_cache(maxsize=None)
def names() -> tuple[str, ...]:
    try:
        with open(PROFILE, "rb") as f:
            got = tomllib.load(f)["engines"]
    except (OSError, ValueError, KeyError) as e:
        raise Unknown(f"エンジンの一覧（{type(e).__name__}）") from e
    if (not isinstance(got, list) or not got or not all(isinstance(n, str) and re.fullmatch(r"[a-z]+", n) for n in got)
            or len(set(got)) != len(got) or not all(os.path.isfile(os.path.join(HERE, n + ".py")) for n in got)):
        raise Unknown("エンジンの一覧の形")
    return tuple(got)


def get(name: str):
    if name not in names():
        raise Unknown(f"一覧に無いエンジン（{name}）")
    return importlib.import_module(f"{__name__}.{name}")


def first():
    """今の道具が既定で使う側。"""
    return get(names()[0])


def processes(proc: str) -> Iterator[tuple[int, list[str], str | None]]:
    """(番号, 引数, 作業の場所)。場所が読めなければ None。読む間に消えた処理は飛ばす。一覧が読めなければ Unknown。"""
    try:
        pids = os.listdir(proc)
    except OSError as e:
        raise Unknown(f"処理の一覧（{type(e).__name__}）") from e
    for n in pids:
        if not n.isdigit():
            continue
        try:
            with open(os.path.join(proc, n, "cmdline"), "rb") as f:
                argv = [a.decode("utf-8", "replace") for a in f.read().split(b"\0") if a]
        except OSError:
            continue
        try:
            cwd = os.readlink(os.path.join(proc, n, "cwd"))
        except OSError:
            cwd = None
        if argv:
            yield int(n), argv, cwd


def moment(x: Any) -> _dt.datetime | None:
    """記録の時刻（ISO 8601）。時差が無ければ UTC。読めなければ None。"""
    try:
        t = _dt.datetime.fromisoformat(str(x).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=_dt.timezone.utc)
