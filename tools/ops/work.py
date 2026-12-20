#!/usr/bin/env python3
"""#272（B 7881385358・7881428376、G 7881423538 の 2・3 節）：作業の単位の行を GitHub のコメントから読み、役割の次の作業を出す。

正本は GitHub の Issue のコメントの行（手元の台帳は作らない）。命令は `waits.py next <役割>`（このモジュールは読みの本体）。

行の形（コメントの中の 1 行。``` の囲みの中の行は例として読まない）：
    定め：  [作業] <担当 a〜g> <主|次|予備> <状態> <G/K の行> requires=<id,…> 完了=<短い条件> 止め=<短い条件>
    替え：  [作業] id=<id> <状態> [by=<役割>] [requires=<承認のコメントの ID>]
- id は `<repo>#<Issue>/<コメントの ID>.<そのコメントの中の定めの行の番号（1 から）>`。
- 状態：READY・RUNNING・COMPUTING・WAITING・REVIEW・BLOCKED・FROZEN・DONE・REJECTED（B の 2 節）。最後の有効な行が今の状態。
- 書き手は、コメントの 1 行目の役割の頭（【X）で読む（全ての役割が同じ GitHub の利用者：今の限りと同じ）。書き手の限りは
  author_association が OWNER・MEMBER・COLLABORATOR の物だけ。
- 有効な書き手：定め・替えは B・F・その作業の担当。FROZEN・REJECTED（定めでも替えでも）は B・F だけ。凍結の解除（FROZEN から
  ほかの状態）は B・F が、`requires=` にユーザーの承認のコメントの ID（数）を名指した時だけ（B 7881428376 の条件 1）。
  承認のコメントが本当にユーザーの物かは読めない（同じ利用者）：限り。
- READY は、`requires` の全ての作業が DONE の時だけ。読めない依存（読んだ所に無い id）は DONE と見ない（「依存待ち」）。
- 読めない所が 1 つでも在れば、件数を出さない（「作業が無い」と読まない：#272 の P0 と同じ）。
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable

STATES = ("READY", "RUNNING", "COMPUTING", "WAITING", "REVIEW", "BLOCKED", "FROZEN", "DONE", "REJECTED")
PRIO = {"主": 0, "次": 1, "予備": 2}
ONLY_BF = ("FROZEN", "REJECTED")
TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}
OWNER = "t0m0h1r0"
READ_AS = {"basilisk-cupy": "ccd-two-phase", "ccd-two-phase": "ccd-two-phase", "ai-research-harness": "ai-research-harness"}
TARGET = re.compile(r"(basilisk-cupy|ccd-two-phase|ai-research-harness)#([0-9]+)")
LINE = re.compile(r"^[ \t]*\[作業\][ \t]+(.+?)[ \t]*$")
_ST = "|".join(STATES)
DEF = re.compile(rf"^([a-g])\s+(主|次|予備)\s+({_ST})\s+(\S+)(.*)$")
CHG = re.compile(rf"^id=(\S+)\s+({_ST})(.*)$")
WID = re.compile(r"^(ccd-two-phase|ai-research-harness)#([0-9]+)/([0-9]+)\.([0-9]+)$")


class Unreadable(Exception):
    pass


def writer(c: dict) -> str | None:
    """コメントの書き手の役割（1 行目の【X）。書き手の限りの外・頭が無い物は None。"""
    if c.get("author_association") not in TRUSTED:
        return None
    m = re.match(r"\s*【([A-G])", c.get("body") or "")
    return m.group(1).lower() if m else None


def lines_of(body: str) -> list[str]:
    """``` の囲みの外の、[作業] の行の中身。"""
    out, fence = [], False
    for ln in (body or "").splitlines():
        if ln.lstrip().startswith("```"):
            fence = not fence
            continue
        if fence:
            continue
        m = LINE.match(ln)
        if m:
            out.append(m.group(1))
    return out


def _field(rest: str, key: str, others: tuple[str, ...]) -> str:
    m = re.search(rf"(?:^|\s){key}=(.*?)(?=\s(?:{'|'.join(others)})=|$)", rest)
    return m.group(1).strip() if m else ""


def gh(run: Callable[..., Any], path: str) -> Any:
    try:
        p = run(["gh", "api", "--paginate", path], capture_output=True, text=True, timeout=60)
    except Exception as e:                                       # noqa: BLE001
        raise Unreadable(f"{path}（{type(e).__name__}）") from None
    if p.returncode != 0:
        raise Unreadable(f"{path}（gh の終了 {p.returncode}）")
    try:
        return json.loads(p.stdout)
    except ValueError:
        raise Unreadable(f"{path}（JSON でない）") from None


def sources(run: Callable[..., Any], role: str, extra: list[str]) -> list[str]:
    """読む所：その役割の owner・needs のラベルの開いている Issue・PR と、足した所（--from・待ちの記録の相手）。固定の一覧は持たない。"""
    out = []
    for repo in ("ccd-two-phase", "ai-research-harness"):
        for it in gh(run, f"repos/{OWNER}/{repo}/issues?state=open&per_page=100"):
            names = [x.get("name", "") for x in it.get("labels", [])]
            if f"owner:{role}" in names or f"needs:{role}" in names:
                out.append(f"{repo}#{it['number']}")
    for t in extra:
        m = TARGET.fullmatch(t)
        if not m:
            raise Unreadable(f"読む所の形が読めない（{t}）")
        out.append(f"{READ_AS[m.group(1)]}#{m.group(2)}")
    return list(dict.fromkeys(out))


def collect(run: Callable[..., Any], places: list[str]) -> tuple[dict[str, dict], list[dict], list[str]]:
    """定め（id → 作業）・替えの並び・無効の行の理由。"""
    items: dict[str, dict] = {}
    changes: list[dict] = []
    bad: list[str] = []
    for place in places:
        repo, n = place.split("#")
        for c in gh(run, f"repos/{OWNER}/{repo}/issues/{n}/comments?per_page=100"):
            ls = lines_of(c.get("body") or "")
            if not ls:
                continue
            w = writer(c)
            k = 0
            for ln in ls:
                m = DEF.match(ln)
                if m:
                    k += 1
                    wid = f"{place}/{c['id']}.{k}"
                    owner_, prio, st, goal, rest = m.groups()
                    if w is None or (w not in ("b", "f", owner_)) or (st in ONLY_BF and w not in ("b", "f")):
                        bad.append(f"{wid}：書き手が定められない（{(w or '不明').upper()}）")
                        continue
                    req = [x for x in _field(rest, "requires", ("完了", "止め")).split(",") if x]
                    items[wid] = {"id": wid, "owner": owner_, "priority": prio, "state": st, "goal": goal, "requires": req,
                                  "done_when": _field(rest, "完了", ("requires", "止め")),
                                  "stop_when": _field(rest, "止め", ("requires", "完了")),
                                  "at": (c.get("created_at", ""), c["id"], k), "by": w}
                    continue
                m = CHG.match(ln)
                if m:
                    wid, st, rest = m.groups()
                    changes.append({"id": wid, "state": st, "w": w, "at": (c.get("created_at", ""), c["id"], len(changes)),
                                    "requires": _field(rest, "requires", ("by",)), "where": f"{place}/{c['id']}"})
                    continue
                bad.append(f"{place}/{c['id']}：形が読めない行")
    return items, changes, bad


def resolve(items: dict[str, dict], changes: list[dict], bad: list[str]) -> dict[str, dict]:
    """替えを時刻の順に当てる。無効な替えは理由を bad に足して飛ばす。"""
    for ch in sorted(changes, key=lambda x: x["at"]):
        it = items.get(ch["id"])
        if it is None:
            bad.append(f"{ch['where']}：定めの無い id（{ch['id']}）")
            continue
        w, st = ch["w"], ch["state"]
        if w is None or w not in ("b", "f", it["owner"]):
            bad.append(f"{ch['where']}：書き手が替えられない（{(w or '不明').upper()}）")
            continue
        if st in ONLY_BF and w not in ("b", "f"):
            bad.append(f"{ch['where']}：{st} は B・F の行だけ")
            continue
        if it["state"] == "FROZEN" and st != "FROZEN":
            if w not in ("b", "f") or not re.fullmatch(r"[0-9]+", ch["requires"] or ""):
                bad.append(f"{ch['where']}：凍結の解除は B・F が承認のコメントの ID を requires= に名指す時だけ")
                continue
        it["state"] = st
    return items


def plan(run: Callable[..., Any], role: str, extra: list[str]) -> dict[str, Any]:
    """役割の作業の読み。読めなければ Unreadable（件数を出さない）。"""
    places = sources(run, role, extra)
    items, changes, bad = collect(run, places)
    resolve(items, changes, bad)
    mine = [it for it in items.values() if it["owner"] == role]
    for it in mine:
        deps = [items.get(r) for r in it["requires"]]
        it["deps_open"] = [r for r, d in zip(it["requires"], deps) if d is None or d["state"] != "DONE"]
        it["ready"] = it["state"] == "READY" and not it["deps_open"]
    ready = sorted([it for it in mine if it["ready"]], key=lambda x: (PRIO[x["priority"]], x["at"]))
    counts = {s: sum(1 for it in mine if it["state"] == s) for s in STATES}
    counts["依存待ち"] = sum(1 for it in mine if it["state"] == "READY" and it["deps_open"])
    counts["READY"] -= counts["依存待ち"]
    return {"role": role, "places": places, "ready": ready, "counts": counts, "bad": bad}


def text(p: dict[str, Any]) -> list[str]:
    out = [f"== 役割 {p['role'].upper()} の作業（読んだ所：{'・'.join(p['places']) or 'なし'}）"]
    if p["ready"]:
        out += ["| 順 | id | 優先 | 目当て | 完了の条件 |", "| --- | --- | --- | --- | --- |"]
        for i, it in enumerate(p["ready"], 1):
            out.append(f"| {i} | {it['id']} | {it['priority']} | {it['goal']} | {it['done_when'] or '―'} |")
    else:
        out.append("- READY の作業は無い")
    c = p["counts"]
    out.append("- 内訳：" + "・".join(f"{k} {c[k]}" for k in ("READY", "依存待ち", "RUNNING", "COMPUTING", "WAITING", "REVIEW",
                                                                  "BLOCKED", "FROZEN")) + "（DONE・REJECTED は数えない）")
    if p["bad"]:
        out.append(f"- 無効の行 {len(p['bad'])}：" + "；".join(p["bad"][:5]) + ("；…" if len(p["bad"]) > 5 else ""))
    return out
