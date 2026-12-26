#!/usr/bin/env python3
"""#272（B 7881385358・7881428376、G 7881423538 の 2・3 節）：作業の単位の行を GitHub のコメントから読み、役割の次の作業を出す。

正本は GitHub の Issue のコメントの行（手元の台帳は作らない）。命令は `waits.py next <役割>`（このモジュールは読みの本体）。

行の形（コメントの中の 1 行。行の 1 字目から始まる行だけ。字下げの行・``` と ~~~ の囲みの中の行は例として読まない）：
    定め：  [作業] <担当の役割の字> <主|次|予備> <状態> <G/K の行（空白を含まない）> requires=<id,…> 完了=<短い条件> 止め=<短い条件>
    替え：  [作業] id=<id> <状態> [by=<役割>] [requires=<承認のコメントの ID>]
- id は `<repo>#<Issue>/<コメントの ID>.<そのコメントの中の定めの行の番号（1 から）>`。
- 状態：READY・RUNNING・COMPUTING・WAITING・REVIEW・BLOCKED・FROZEN・DONE・REJECTED（B の 2 節）。最後の有効な行が今の状態。
- 書き手は、コメントの 1 行目の役割の頭（【X】・【X 何か】：役割の 1 字の直後が空白か】）で読む（全ての役割が同じ GitHub の
  利用者：今の限りと同じ）。【Frozen】のような語は役割の頭と読まない。書き手の限りは
  author_association が OWNER・MEMBER・COLLABORATOR の物だけ。
- 有効な書き手：定め・替えは B・F・その作業の担当。FROZEN・REJECTED（定めでも替えでも）は B・F だけ。凍結の解除（FROZEN から
  ほかの状態）は B・F が、`requires=` にユーザーの承認のコメントの ID を名指した時だけ（B 7881428376 の条件 1）。その ID は、
  二つのリポジトリのどちらかに在り、書き手の限りの中で、その替えより前に書かれ、役割の頭が無い（人の書いた）コメントで
  なければならない（E 7881540066 の所見 1）。承認の文の中身と、本当にユーザーの物かは、機械では読めない（同じ利用者）：限り。
  解いた時の承認の ID は、作業の unfrozen_by に残す。
- READY は、`requires` の全ての作業が DONE の時だけ。読めない依存（読んだ所に無い id）は DONE と見ない（「依存待ち」）。
- 読めない所が 1 つでも在れば、件数を出さない（「作業が無い」と読まない：#272 の P0 と同じ）。
- 取得（#272 の順 2、G 7881423538 の 3 節）：`waits.py take` が `[作業] id=… RUNNING by=<役割>` を書き、読み直す。RUNNING の作業への
  RUNNING の替えは無効の行（先に書いた方が取る。GitHub の時刻とコメントの ID の順）。後から書いた側は、自分の行が無効と読めるので
  取らず、次の READY を出す（行は消さない：規則で無効になる）。済みは `waits.py done` が `[作業] id=… DONE by=<役割>` を書く。
  書く前に漏えいの検査を通し、ローカルの禁止の値の設定が無ければ書かない。
"""

from __future__ import annotations

import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import roles as _roles  # noqa: E402

TEAM = _roles.load()
BOSS = tuple(dict.fromkeys(TEAM.duty("direct", TEAM.known) + TEAM.duty("merge", TEAM.known)))   # 誰の作業の行も書ける役（過去の記録も読む）
STATES = ("READY", "RUNNING", "COMPUTING", "WAITING", "REVIEW", "BLOCKED", "FROZEN", "DONE", "REJECTED")
PRIO = {"主": 0, "次": 1, "予備": 2}
ONLY_BF = ("FROZEN", "REJECTED")
TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}
OWNER = "t0m0h1r0"
READ_AS = {"basilisk-cupy": "ccd-two-phase", "ccd-two-phase": "ccd-two-phase", "ai-research-harness": "ai-research-harness"}
TARGET = re.compile(r"(basilisk-cupy|ccd-two-phase|ai-research-harness)#([0-9]+)")
LINE = re.compile(r"^\[作業\][ \t]+(.+?)[ \t]*$")
HEAD = re.compile(r"\s*【([A-Z])(?=[\s】])")
FENCE = re.compile(r"^ {0,3}(```|~~~)")
_ST = "|".join(STATES)
DEF = re.compile(rf"^([{TEAM.known}])\s+(主|次|予備)\s+({_ST})\s+(\S+)(.*)$")
CHG = re.compile(rf"^id=(\S+)\s+({_ST})(.*)$")
_BOSS = "・".join(BOSS).upper()
MAX_PARALLEL = 8                     # 読む所のコメントを並んで読む数の上限（GitHub の二次の上限に当てない）
WID = re.compile(r"^(ccd-two-phase|ai-research-harness)#([0-9]+)/([0-9]+)\.([0-9]+)$")


class Unreadable(Exception):
    pass


class Refused(Exception):
    """書かない（READY でない・先に取られた・漏えいの検査）。"""


def writer(c: dict) -> str | None:
    """コメントの書き手の役割（1 行目の【X）。書き手の限りの外・頭が無い物は None。"""
    if c.get("author_association") not in TRUSTED:
        return None
    m = HEAD.match(c.get("body") or "")
    return m.group(1).lower() if m and m.group(1).lower() in TEAM.known else None


def lines_of(body: str) -> list[str]:
    """``` と ~~~ の囲みの外の、行の 1 字目から始まる [作業] の行の中身（字下げの行は Markdown のコード＝例）。"""
    out, fence = [], ""
    for ln in (body or "").splitlines():
        f = FENCE.match(ln)
        if f and (not fence or f.group(1) == fence):
            fence = "" if fence else f.group(1)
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


def approval(run: Callable[..., Any], cid: str, before: tuple) -> str:
    """凍結の解除の承認のコメント（E 7881540066 の所見 1）。良ければ ""、だめなら理由。取得の失敗は Unreadable。"""
    if not re.fullmatch(r"[1-9][0-9]*", cid or ""):
        return "requires= に承認のコメントの ID が無い"
    c = None
    for repo in ("ccd-two-phase", "ai-research-harness"):
        path = f"repos/{OWNER}/{repo}/issues/comments/{cid}"
        try:
            p = run(["gh", "api", path], capture_output=True, text=True, timeout=60)
        except Exception as e:                                   # noqa: BLE001
            raise Unreadable(f"{path}（{type(e).__name__}）") from None
        if p.returncode == 0:
            try:
                c = json.loads(p.stdout)
            except ValueError:
                raise Unreadable(f"{path}（JSON でない）") from None
            break
        if "HTTP 404" not in (p.stderr or ""):
            raise Unreadable(f"{path}（gh の終了 {p.returncode}）")
    if not isinstance(c, dict):
        return f"承認のコメント {cid} が無い"
    if c.get("author_association") not in TRUSTED:
        return f"承認のコメント {cid} が書き手の限りの外"
    if (c.get("created_at", ""), c.get("id", 0)) >= before:
        return f"承認のコメント {cid} が替えより前でない"
    if HEAD.match(c.get("body") or ""):
        return f"承認のコメント {cid} が役割の書いた物（人の書いた物でない）"
    return ""


def sources(run: Callable[..., Any], role: str, extra: list[str]) -> list[str]:
    """読む所：その役割の owner・needs のラベルの開いている Issue・PR と、足した所（--from・待ちの記録の相手）。固定の一覧は持たない。"""
    out = []
    repos = ("ccd-two-phase", "ai-research-harness")
    with ThreadPoolExecutor(max_workers=2) as ex:            # 並んで読む（始めの hook の時間の内に収める。#272 の順 4）
        lists = list(ex.map(lambda r: gh(run, f"repos/{OWNER}/{r}/issues?state=open&per_page=100"), repos))
    for repo, got in zip(repos, lists):
        for it in got:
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

    def comments(place: str) -> Any:
        repo, n = place.split("#")
        return gh(run, f"repos/{OWNER}/{repo}/issues/{n}/comments?per_page=100")
    with ThreadPoolExecutor(max_workers=max(1, min(MAX_PARALLEL, len(places)))) as ex:   # 並んで読み、読む所の順で当てる
        got = list(ex.map(comments, places))
    for place, cs in zip(places, got):
        for c in cs:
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
                    if w is None or (w not in (*BOSS, owner_)) or (st in ONLY_BF and w not in BOSS):
                        bad.append(f"{wid}：書き手が定められない（{(w or '不明').upper()}）")
                        continue
                    req = [x for x in _field(rest, "requires", ("完了", "止め")).split(",") if x]
                    items[wid] = {"id": wid, "owner": owner_, "priority": prio, "state": st, "goal": goal, "requires": req,
                                  "done_when": _field(rest, "完了", ("requires", "止め")),
                                  "stop_when": _field(rest, "止め", ("requires", "完了")),
                                  "at": (c.get("created_at", ""), c["id"], k), "by": w,
                                  "since": (c.get("created_at", ""), c["id"])}
                    continue
                m = CHG.match(ln)
                if m:
                    wid, st, rest = m.groups()
                    changes.append({"id": wid, "state": st, "w": w, "at": (c.get("created_at", ""), c["id"], len(changes)),
                                    "when": (c.get("created_at", ""), c["id"]),
                                    "requires": _field(rest, "requires", ("by",)), "where": f"{place}/{c['id']}"})
                    continue
                bad.append(f"{place}/{c['id']}：形が読めない行")
    return items, changes, bad


def resolve(items: dict[str, dict], changes: list[dict], bad: list[str],
            run: Callable[..., Any] | None = None) -> dict[str, dict]:
    """替えを時刻の順に当てる。無効な替えは理由を bad に足して飛ばす。凍結の解除の承認は run で GitHub から読む。"""
    for ch in sorted(changes, key=lambda x: x["at"]):
        it = items.get(ch["id"])
        if it is None:
            bad.append(f"{ch['where']}：定めの無い id（{ch['id']}）")
            continue
        w, st = ch["w"], ch["state"]
        if w is None or w not in (*BOSS, it["owner"]):
            bad.append(f"{ch['where']}：書き手が替えられない（{(w or '不明').upper()}）")
            continue
        if st in ONLY_BF and w not in BOSS:
            bad.append(f"{ch['where']}：{st} は {_BOSS} の行だけ")
            continue
        if st == "RUNNING" and it["state"] == "RUNNING":
            bad.append(f"{ch['where']}：既に RUNNING（先の取得 {it['since'][1]} が在る）")
            continue
        if it["state"] == "FROZEN" and st != "FROZEN":
            if w not in BOSS:
                bad.append(f"{ch['where']}：凍結の解除は {_BOSS} の行だけ")
                continue
            why = approval(run, ch["requires"], ch["when"]) if run is not None else "承認を読めない"
            if why:
                bad.append(f"{ch['where']}：凍結の解除が無効（{why}）")
                continue
            it["unfrozen_by"] = ch["requires"]
        it["state"] = st
        it["since"] = ch["when"]
    return items


def plan(run: Callable[..., Any], role: str, extra: list[str]) -> dict[str, Any]:
    """役割の作業の読み。読めなければ Unreadable（件数を出さない）。"""
    places = sources(run, role, extra)
    items, changes, bad = collect(run, places)
    resolve(items, changes, bad, run)
    mine = [it for it in items.values() if it["owner"] == role]
    for it in mine:
        it["since"] = list(it["since"])
    for it in mine:
        deps = [items.get(r) for r in it["requires"]]
        it["deps_open"] = [r for r, d in zip(it["requires"], deps) if d is None or d["state"] != "DONE"]
        it["ready"] = it["state"] == "READY" and not it["deps_open"]
    ready = sorted([it for it in mine if it["ready"]], key=lambda x: (PRIO[x["priority"]], x["at"]))
    counts = {s: sum(1 for it in mine if it["state"] == s) for s in STATES}
    counts["依存待ち"] = sum(1 for it in mine if it["state"] == "READY" and it["deps_open"])
    counts["READY"] -= counts["依存待ち"]
    return {"role": role, "places": places, "ready": ready, "counts": counts, "bad": bad,
            "mine": {it["id"]: it for it in mine}}


def place_of(wid: str) -> str:
    m = WID.fullmatch(wid or "")
    if not m:
        raise Refused(f"id の形が読めない（{wid}）")
    return f"{m.group(1)}#{m.group(2)}"


def _leak_ok(body: str, leak_local: str | None) -> None:
    import os
    import sys
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if root not in sys.path:
        sys.path.insert(0, root)
    from arh import leakcheck as LK
    if not os.path.exists(os.path.expanduser(leak_local or LK.DEFAULT_LOCAL)):
        raise Refused("漏えいの検査のローカルの設定が無い：書かない")
    try:
        rules = LK.load_rules() + [r for r in (LK.forbidden_rule(LK.load_forbidden(leak_local)), LK.hostname_rule()) if r]
    except LK.CheckError as e:
        raise Refused(f"漏えいの検査ができない（{e}）：書かない") from None
    if LK.scan_text(body, rules, "body"):
        raise Refused("漏えいの検査に当たった：書かない")


def post(run: Callable[..., Any], role: str, wid: str, st: str, leak_local: str | None) -> int:
    """作業の替えの 1 行をコメントに書き、そのコメントの ID を返す。"""
    repo, n = place_of(wid).split("#")
    verb = {"RUNNING": "取る（waits.py take）", "DONE": "済み（waits.py done）"}[st]
    body = f"【{role.upper()}】作業を{verb}\n[作業] id={wid} {st} by={role}"
    _leak_ok(body, leak_local)
    path = f"repos/{OWNER}/{repo}/issues/{n}/comments"
    try:
        p = run(["gh", "api", "-X", "POST", path, "-f", f"body={body}"], capture_output=True, text=True, timeout=60)
    except Exception as e:                                       # noqa: BLE001
        raise Unreadable(f"{path} に書けない（{type(e).__name__}）") from None
    if p.returncode != 0:
        raise Unreadable(f"{path} に書けない（gh の終了 {p.returncode}）")
    try:
        return int(json.loads(p.stdout)["id"])
    except (ValueError, KeyError, TypeError):
        raise Unreadable(f"{path}：書いたコメントの ID が読めない") from None


def take(run: Callable[..., Any], role: str, wid: str | None, extra: list[str], leak_local: str | None) -> dict[str, Any]:
    """役割の READY の作業（既定は先頭）を取る。先に取られていれば held=False と次の READY。"""
    extra = list(extra) + ([place_of(wid)] if wid else [])
    p = plan(run, role, extra)
    if wid is None:
        if not p["ready"]:
            raise Refused("READY の作業が無い")
        wid = p["ready"][0]["id"]
    elif wid not in {it["id"] for it in p["ready"]}:
        it = p["mine"].get(wid)
        raise Refused(f"{wid} は役割 {role.upper()} の READY の作業でない（{'無い' if it is None else it['state']}"
                      f"{'・依存待ち' if it and it.get('deps_open') else ''}）")
    cid = post(run, role, wid, "RUNNING", leak_local)
    p2 = plan(run, role, extra)
    it = p2["mine"].get(wid)
    held = bool(it) and it["state"] == "RUNNING" and it["since"][1] == cid
    return {"id": wid, "comment": cid, "held": held, "holder": it["since"][1] if it else None,
            "next": p2["ready"][0]["id"] if p2["ready"] else None}


def done(run: Callable[..., Any], role: str, wid: str, extra: list[str], leak_local: str | None) -> dict[str, Any]:
    """役割の作業を DONE にする（DONE・FROZEN・REJECTED の作業には書かない）。"""
    extra = list(extra) + [place_of(wid)]
    it = plan(run, role, extra)["mine"].get(wid)
    if it is None:
        raise Refused(f"{wid} は役割 {role.upper()} の作業でない（読んだ所に無い）")
    if it["state"] in ("DONE", "FROZEN", "REJECTED"):
        raise Refused(f"{wid} は {it['state']}：DONE を書かない")
    cid = post(run, role, wid, "DONE", leak_local)
    p2 = plan(run, role, extra)
    it2 = p2["mine"].get(wid)
    return {"id": wid, "comment": cid, "done": bool(it2) and it2["state"] == "DONE",
            "next": p2["ready"][0]["id"] if p2["ready"] else None}


def _cell(s: str) -> str:
    """表の欄の中の | を逃がす（E 7881540066 の所見 4）。"""
    return (s or "").replace("\\", "\\\\").replace("|", "\\|")


def text(p: dict[str, Any]) -> list[str]:
    out = [f"== 役割 {p['role'].upper()} の作業（読んだ所：{'・'.join(p['places']) or 'なし'}）"]
    if p["ready"]:
        out += ["| 順 | id | 優先 | 目当て | 完了の条件 |", "| --- | --- | --- | --- | --- |"]
        for i, it in enumerate(p["ready"], 1):
            out.append(f"| {i} | {it['id']} | {it['priority']} | {_cell(it['goal'])} | {_cell(it['done_when']) or '―'} |")
    else:
        out.append("- READY の作業は無い")
    c = p["counts"]
    out.append("- 内訳：" + "・".join(f"{k} {c[k]}" for k in ("READY", "依存待ち", "RUNNING", "COMPUTING", "WAITING", "REVIEW",
                                                                  "BLOCKED", "FROZEN")) + "（DONE・REJECTED は数えない）")
    if p["bad"]:
        out.append(f"- 無効の行 {len(p['bad'])}：" + "；".join(p["bad"][:5]) + ("；…" if len(p["bad"]) > 5 else ""))
    return out
