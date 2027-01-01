"""役割の一覧を、体制の正本（profiles/<名>/project.toml）から読む。運用の道具は、役割の文字をここから取る（#294 の【11】）。

- `[roles.<ID>]`：今の役。`title`（投稿の 1 行目の頭【title】と同じ字）・`former`（前の役）・`duties`（受け持ち）。
- `[former]`・`[former.roles.<ID>]`：前の役。`accept = true` の間だけ、前の役の起動・待ち・判定も受ける。過去の記録は、いつも読む。
- 受け持ち：direct（決めと割り当て）・user（ユーザーとの窓口）・merge（マージと承認）・tools（基盤の道具）・compute（計算）・
  theory（理論）・review_math（数学の検証）・review_quality（測りと道具の検証）。

役割を足す・減らす時に直すのは、project.toml と役の札だけ。読めない時は止まる（既定の文字に戻らない）。
"""

from __future__ import annotations

import os
import tomllib

HERE = os.path.dirname(os.path.abspath(__file__))
PROFILE = os.path.join(os.path.dirname(os.path.dirname(HERE)), "profiles", "basilisk-cupy", "project.toml")
MARK = ".arh-team"                       # 新しい体制の親の場所の印（team.py が作る）
DUTIES = ("direct", "user", "merge", "tools", "compute", "theory", "review_math", "review_quality")


class Team:
    """文字の並びは、どれも 1 文字の ID をつないだ文字列（今の役が先、前の役が後）。"""

    def __init__(self, data: dict, place: str = ""):
        self.place, self.verdicts = place, data.get("verdicts") or {}
        self.models = (data.get("subagents") or {}).get("models") or {}                    # 系（opus など）→ 固定の版
        self.caps = {k: v for k, v in (data.get("subagents") or {}).items() if isinstance(v, int) and k != "total"}  # 系 → 同時の副の数（全役の合計）
        self.total = (data.get("subagents") or {}).get("total")                           # 系をまたぐ同時の上限（無ければ None）
        self.efforts = (data.get("subagents") or {}).get("efforts") or {}                  # 系 → 副の深さ（書いた系だけ。無ければ決めない）
        now, old = data.get("roles") or {}, data.get("former") or {}
        past = old.get("roles") or {}
        if not now or any(len(r) != 1 or not r.islower() for r in [*now, *past]) or set(now) & set(past):
            raise ValueError("project.toml の役割が読めない（ID は小文字 1 字、今の役と前の役は重ならない）")
        self.rows = {**now, **past}
        self.current = "".join(now)
        self.past = "".join(past)
        self.active = self.current + (self.past if old.get("accept") is True else "")    # 起動・待ち・判定を受ける
        self.known = self.current + self.past                                              # 記録を読む

    def title(self, r: str) -> str:
        return str(self.rows[r].get("title") or r.upper())

    def heads(self, ids: str) -> tuple[str, ...]:
        """投稿の 1 行目の頭（str.startswith に渡す）。"""
        return tuple("【" + r.upper() for r in ids)

    def duty(self, name: str, among: str | None = None) -> str:
        """その受け持ちの役（既定は、受ける役の中で。今の役が先）。居なければ止まる。"""
        if name not in DUTIES:
            raise ValueError(f"受け持ちの名が無い：{name}")
        out = "".join(r for r in (self.active if among is None else among) if name in (self.rows[r].get("duties") or []))
        if not out:
            raise ValueError(f"受け持ち {name} の役が project.toml に無い")
        return out

    def lead(self, name: str) -> str:
        """その受け持ちの、知らせる先の 1 役（今の役）。"""
        return self.duty(name, self.current)[0]

    def heirs(self, r: str) -> str:
        """r と、r を前の役に持つ今の役（前の役への頼みに、引き継いだ役が答えてよい）。"""
        return r + "".join(n for n in self.current if r in (self.rows[n].get("former") or []) and n != r)

    def main_efforts(self) -> dict[str, str]:
        """主のモデルの版 → 始めの深さ（場所の設定に書く）。同じモデルの役で深さが違う版は入れない。設定の深さは、深さの無い副にも
        効くので、副の深さが全部の系で決まっている（[subagents].efforts）時だけ返す。"""
        if not self.models or set(self.models) - set(self.efforts):
            return {}
        seen: dict[str, set] = {}
        for r in self.current:
            seen.setdefault(str(self.rows[r].get("model")), set()).add(str(self.rows[r].get("effort")))
        return {m: next(iter(e)) for m, e in seen.items() if len(e) == 1}

    def words(self, ids: str | None = None) -> str:
        return "・".join(self.active if ids is None else ids)

    def reading(self, r: str) -> str:
        """始めの文の、読む物：役の札（roles/<ID>.md）が在れば体制の文書、無ければ今までの規約の表。"""
        card = os.path.join(self.place, "roles", r.upper() + ".md")
        if os.path.isfile(card):
            return f"研究のリポジトリの docs/now.md と、体制の決まり {os.path.join(self.place, 'rules.md')} と、自分の役の札 {card} を"
        return "研究のリポジトリの docs/operations.md の 2 節の先頭の表の自分の行を"

    def start_order(self) -> str:
        """会話を開く順：ユーザーとの窓口、マージ、ほか（今の役だけ）。"""
        first = self.lead("user") + self.lead("merge")
        return "".join(dict.fromkeys(first + self.current))


def load(path: str | None = None, env: bool = True) -> Team:
    """env=False は、判定・承認を数える道具（環境の変数で、見る役を差し替えさせない）。"""
    with open(path or (os.environ.get("ARH_PROFILE") if env else None) or PROFILE, "rb") as f:
        return Team(tomllib.load(f), os.path.dirname(f.name))


def read(path: str) -> bytes | None:
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def place_of(cwd: str) -> str | None:
    """cwd から上へたどって、印の在る親の場所。無ければ None。"""
    d = os.path.abspath(cwd or ".")
    while True:
        if os.path.isfile(os.path.join(d, MARK)):
            return d
        if os.path.dirname(d) == d:
            return None
        d = os.path.dirname(d)


def role_in(cwd: str, place: str) -> str:
    """親の場所の中の session-<ID> の ID。その外なら ""。"""
    top = os.path.relpath(os.path.abspath(cwd), place).split(os.sep)[0]
    return top[-1] if len(top) == len("session-x") and top.startswith("session-") else ""


def work_home() -> str:
    """道具の --work の既定：新しい親の場所の中で流せばそこ、ほかでは今までの場所。"""
    try:
        here = place_of(os.getcwd())
    except OSError:
        here = None
    return here or os.path.join(os.path.expanduser("~"), "work")
