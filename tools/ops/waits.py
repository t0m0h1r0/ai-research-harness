#!/usr/bin/env python3
"""v0.3.0（ai-research-harness #1、B 7480854347）：待ちの理由の記録と、止まりの検出。

    python3 -I tools/ops/waits.py set <役割> <種類> [<repo#番号> | file:<場所> ...] [--by c,e] [--note <短い文>]
    python3 -I tools/ops/waits.py clear <役割>
    python3 -I tools/ops/waits.py check [--json | --lines] [--record]
    python3 -I tools/ops/waits.py stats [--hours 72]
    python3 -I tools/ops/waits.py set <役割> <種類> <相手…> --add [--sha <64 字>]   （待ちを足す。v0.6.2）
    python3 -I tools/ops/waits.py clear <役割> --on <相手>                        （1 つの相手だけを外す）
    python3 -I tools/ops/waits.py table <役割>                                    （全ての待ちの今の状態の表）

    python3 -I tools/ops/waits.py set <役割> <種類> <相手 1 つ> --after <依頼のコメントの ID> [--decider <役割|user>]   （#272）

#272 の P0（B 7880017471・F 7880018544）：
- `--after`：相手の Issue・PR の依頼のコメントの ID。答え（判定・承認・頼みの答え・割り当て）は、待ちの始まりの時刻でなく、その ID より
  後のコメントで読む（結果が待ちの記録より前に出ても見落とさない）。依頼のコメントが相手に無ければ「読めない」。種類は
  verdict・approval・ask・assign、相手は 1 つだけ。PR の判定は今まで通り今の head を名指す物で読む。
- `--decider`：結果を受けて判断する役割（役割の 1 文字か user）。省けば待ちを置いた役割（記録には書かない）。`check --lines` の済んだ行は判断者に宛てる。
- `check` は全ての待ち（`--add` の物も：行の `more`）を読む。最初の待ちの行・`stats`・`--record` の済んだ時刻は今まで通り最初の待ちだけ。
- 相互待ち・循環待ち：全ての役割の「待っている」待ちから、待つ役割 → 答える役割（verdict・ask は --by、approval・assign・merge は F）の
  辺を作り、閉路を出す（全ての辺が同じ相手なら「同じ相手」、違えば「別の相手：疑い」）。済んだ待ち・user・job・empty は辺にしない。
  読めない待ちが在れば「確かめは不完全」の行を足す（閉路が無いとは言わない）。
- `check --lines --record`：前の `--record` の回に出した行と同じ鍵（役割・待ちの始まり・相手・状態）の行は出さない（状態が替わった物・
  新しい待ちは出す）。鍵は `<作業>/.arh-waits/lines-seen.json`。`--record` なしの読みは今まで通り全てを出す。
- P0-4（判断の段と期限）：済んだ待ちに段を付ける。段は、判断がまだ・判断済み（判断者の役割の頭のコメントが、済んだ時刻より後に相手に在る。
  既読の印・ほかの役割の中継は判断でない）・ユーザーの判断待ち（`--decider user`：期限で知らせない）・機械で読めない（計算の終わりなど）・
  判断は読めない（取得の失敗：「判断がまだ」と言わない）。
  - `check --deadline-hours`（既定 2＝F の (−1b)(iv)）：済んでから（待ちを置く前に済んでいた時は待ちの始まりから）期限を超えて判断が
    まだなら判断者に 1 回。判断済み・機械で読めない物は、期限を超えて待ちの記録が残れば待ちを置いた役割に 1 回（完了済みを待ち続けている物）。
  - `set --due-hours N`：待っている間の期限。超えたら、まだ答えていない役割に 1 回。省けば期限なし（正常な長い計算・長い判定は知らせない）。

記録（set・clear）：役割が待ちで回を終える時に、`<作業>/.arh-waits/<x>.json`（場所 0700、ファイル 0600）に、誰が・何を・種類・
いつからの 1 件を書く（前の物は置き換える。履歴は同じ場所の <x>.log に 1 行ずつ足す）。回を始めたら clear。ラベルや更新の時刻から
推し量らない（K3 の失敗の型に戻らない）。記録はこのホストの中だけ（GitHub に書かない）。
種類：verdict（C・E の判定）・approval（F の承認）・merge（マージ）・job（計算の終わり：file:<終わりの印の場所>）・
user（ユーザー）・empty（キューが空）。
確かめ（check、読むだけ）：役割ごとに、記録の相手を GitHub（gh api、読むだけ）と終わりの印に照らし、次のどれかを出す。
  済んでいる（動かす）     … 相手が全て済んだ：verdict＝--by の担当（既定 c,e。取り直しで片方だけを待つ時は --by c など）の全てが、
                            待ち始めた後に判定のコメントを書いた（OK でも要修正でも、
                            待っていた役割が動く番）／approval＝待ち始めた後に【F の「承認」のコメント／merge＝マージ済み／
                            job＝終わりの印が在る／empty＝その役割のキューが空でなくなった／どの種類も、相手が閉じた・マージ済み
  待っている              … まだ済んでいない相手が在る（済んだ相手・まだの相手を並べる）
  機械では読めない         … user（人の答え）
  読めない                … 相手を GitHub で読めなかった（終了の値 1）
  記録なし・キューあり     … 待ちの記録が無いのに、その役割の owner・needs が在る（動いているか、記録漏れ）
  記録なし・キューが空     … キューが空（B・F が先の仕事を足す）
F の定期の確認の中で読む（常駐の物を足さない）。--record（v0.4 の実測）：「済んでいる（動かす）」を初めて見た時刻を、その役割の
履歴（<x>.log）に 1 回だけ足す（このホストの中のファイルだけ。GitHub には書かない）。
stats（v0.4、読むだけ）：履歴から、直近 --hours の、役割ごとの待ちの件数・待った時間（set → clear）と、区間ごとの時間
（済んだ → 初めて見た〔t1→t2〕・初めて見た → 記録を消した〔t2→t4〕・知らせ → 記録を消した〔t3→t4〕。測れなかった件数も）、
今も開いている待ちを出す。「記録を消した」は仕事へ戻った時刻ではない（t5 は未計測）。--lines（v0.3.0 の受け渡し）：「済んでいる（動かす）」の役割と、記録なし・
キューが空の役割について、F が送る 1 行（「GitHub のキューを確認：<相手>（…）」）を 1 行ずつ出す（送るのは F。自動で起こさない）。終了の値：0（読めない相手が在れば 1）。
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import subprocess
import sys
from typing import Any, Callable

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import roles as _roles  # noqa: E402
from role import ROLES, TEAM, queue_rows  # noqa: E402
from verdict import HEX, TRUSTED, first_line, word  # noqa: E402

JUDGES = "".join(dict.fromkeys(TEAM.duty("review_math") + TEAM.duty("review_quality")))          # 判定を待てる役（移す間は前の役も）
JUDGES_NOW = "".join(dict.fromkeys(TEAM.lead("review_math") + TEAM.lead("review_quality")))       # 省いた時に待つ役
BOTH = "".join(sorted(JUDGES_NOW))
MERGER, _M = TEAM.duty("merge"), "/".join(TEAM.duty("merge").upper())                             # 承認・割り当て・マージの役と、その字
_J = "・".join(JUDGES_NOW.upper())
import work as workmod  # noqa: E402  （#272：作業の単位の行の読み。main の変数 work〔作業の場所〕と分ける）

KINDS = {"verdict": f"{_J} の判定", "approval": f"{_M} の承認", "merge": "マージ", "job": "計算の終わり", "user": "ユーザー",
         "empty": "キューが空", "ask": "ほかの役割への頼み", "assign": "割り当て"}
SHA256 = re.compile(r"(?<![0-9a-fA-F])[0-9a-f]{64}(?![0-9a-fA-F])")
INTERIM_RE = re.compile(r"流す前の線")                    # 頼みの答えに数えない中間の投稿（#273 E の所見 2、B の指示）
APPROVE_RE = re.compile(r"承認します|リリースの承認。")
NOT_APPROVE_RE = re.compile(r"承認しません|承認できません|承認待ち|承認を待")
OWNER = "t0m0h1r0"
# 研究のリポジトリの名の変更（ユーザーの指示その 131、basilisk-cupy#145 B 7682484560 の段 0）：移行の間は、旧い名と新しい名の
# 両方を相手の形として受ける。どちらも同じリポジトリ（同じ番号）なので、GitHub を読む時は今の名 READ_AS で読む（段 2：新しい名）
READ_AS = {"basilisk-cupy": "ccd-two-phase", "ccd-two-phase": "ccd-two-phase", "ai-research-harness": "ai-research-harness"}
TARGET = re.compile(r"(basilisk-cupy|ccd-two-phase|ai-research-harness)#([0-9]+)")
DIR = ".arh-waits"
DECIDERS = set(ROLES) | {"user"}                                # 判断者（#272 B 7880017471）：役割の 1 文字か、ユーザー
AFTER_KINDS = ("verdict", "approval", "ask", "assign")         # 依頼のコメントの後を読む種類（#272 の P0-1）
# 待つ役割 → 答える役割（#272 の P0-3：相互待ちの辺）。user・job・empty は役割を待たない
ANSWERS = dict.fromkeys(("approval", "assign", "merge"), TEAM.lead("merge"))


class Stop(Exception):
    pass


def place(work: str) -> str:
    d = os.path.join(work, DIR)
    if os.path.islink(d):
        raise Stop("記録の場所がリンク")
    os.makedirs(d, mode=0o700, exist_ok=True)
    return d


def write(path: str, text: str, append: bool = False) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | (os.O_APPEND if append else os.O_TRUNC)
    try:
        fd = os.open(path, flags, 0o600)
    except OSError as e:
        raise Stop(f"{os.path.basename(path)} に書けない（リンクか、{type(e).__name__}）") from None
    with os.fdopen(fd, "a" if append else "w", encoding="utf-8") as f:
        f.write(text)


def read(work: str, role: str) -> dict[str, Any] | None:
    p = os.path.join(work, DIR, f"{role}.json")
    try:
        fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return None
    except OSError:                                             # リンクなど：読まずに壊れていると扱う
        return {"broken": True}
    with os.fdopen(fd, encoding="utf-8") as f:
        try:
            d = json.load(f)
        except ValueError:
            return {"broken": True}
    return d if isinstance(d, dict) and well_formed(d) else {"broken": True}


def read_more(work: str, role: str) -> list[dict[str, Any]]:
    """足した待ち（set --add）。読めない・形の違う物は捨てずに、壊れた印の 1 つにする。"""
    p = os.path.join(work, DIR, f"{role}.more.json")
    try:
        fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return []
    except OSError:
        return [{"broken": True}]
    with os.fdopen(fd, encoding="utf-8") as f:
        try:
            d = json.load(f)
        except ValueError:
            return [{"broken": True}]
    return [w if isinstance(w, dict) and well_formed(w) else {"broken": True} for w in d] if isinstance(d, list) else [{"broken": True}]


def table(work: str, run: Callable[..., Any], now: _dt.datetime, role: str) -> list[str]:
    """その役割の全ての待ちの、今の状態の短い表（その 96 の 2・3：会話の更新・統合のコマンド・K3 が同じ物を読む）。
    GitHub をその場で読む。読めない・機械で読めない待ちは「分からない」（済んだ事にしない）。"""
    lines = [f"== 役割 {role.upper()} の待ち（{now.strftime('%Y-%m-%dT%H:%M:%SZ')} に GitHub をその場で読んだ）",
             "| 相手 | 種類 | 状態 | 理由 | 待ち始め |", "| --- | --- | --- | --- | --- |"]
    first = read(work, role)
    ws = ([] if first is None else [first]) + read_more(work, role)
    if not ws:
        lines.append("| ― | ― | 待ちの記録が無い | ― | ― |")
        return lines
    for w in ws:
        if w.get("broken"):
            lines.append("| ― | ― | 分からない | 記録が壊れている | ― |")
            continue
        targets = w.get("on") or ["（自分のキュー）"]
        for t in targets:
            if w["kind"] == "empty":
                st, why = "分からない", "キューの読みは check で（表は相手の在る待ちだけ）"
            else:
                try:
                    d, why = target_done(run, w["kind"], t, w.get("since", ""), w.get("by", BOTH), None, w.get("sha", ""), role,
                                         w.get("after"))
                    st = "済み" if d is True else "まだ" if d is False else "分からない"
                except Exception as e:                           # noqa: BLE001
                    st, why = "分からない", f"読めない（{type(e).__name__}）"
            lines.append(f"| {t} | {KINDS.get(w['kind'], w['kind'])} | {st} | {why} | {w.get('since', '')} |")
    return lines


def well_formed(d: dict[str, Any]) -> bool:
    """E の #182：型の壊れた記録（手の編集など）で check 全体を落とさない。"""
    return (d.get("kind") in KINDS and isinstance(d.get("since"), str) and isinstance(d.get("on", []), list)
            and all(isinstance(t, str) for t in d.get("on", [])) and isinstance(d.get("note", ""), str)
            and isinstance(d.get("by", BOTH), str) and bool(d.get("by", BOTH)) and not set(d.get("by", BOTH)) - set(TEAM.known)
            and (not set(d.get("by", BOTH)) - set(JUDGES) or d.get("kind") == "ask")
            and isinstance(d.get("sha", ""), str)
            and (d.get("after") is None or (type(d.get("after")) is int and d["after"] > 0 and len(d.get("on", [])) == 1))
            and (d.get("decider") is None or d.get("decider") in DECIDERS)
            and (d.get("due_hours") is None or (type(d.get("due_hours")) in (int, float) and 0 < d["due_hours"] <= 720)))


def gh(run: Callable[..., Any], path: str) -> Any:
    p = run(["gh", "api", "--paginate", path] if "comments" in path else ["gh", "api", path],
            capture_output=True, text=True, timeout=30)
    if p.returncode != 0:
        raise Stop(f"gh の終了 {p.returncode}")
    return json.loads(p.stdout)


def target_done(run: Callable[..., Any], kind: str, t: str, since: str, by: str = BOTH,
                ats: list | None = None, sha: str = "", role: str = "", after: int | None = None,
                pend: list | None = None) -> tuple[bool | None, str]:
    """1 つの相手が済んだか（True・False・None＝機械では読めない）と、その理由。済んでいれば、実際に済んだ時刻（マージ・閉じた・
    判定・承認のコメント・終わりの印の更新の時刻。読めなければ None）を ats に足す（E の #195 の Major 2：F が見た時刻でなく）。"""
    def done(why: str, at: Any) -> tuple[bool, str]:
        if ats is not None:
            ats.append(at if isinstance(at, str) else None)
        return True, why
    if t.startswith("file:"):
        if not os.path.exists(t[5:]):
            return False, "終わりの印がまだ無い"
        at = _dt.datetime.fromtimestamp(os.path.getmtime(t[5:]), _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        if at < since:                                          # その 74 の B：待ち始めより古い終わりの印は、今の計算の物と読まない
            return False, f"終わりの印が待ち始めより古い（{at}）"
        return done("終わりの印が在る", at)
    m = TARGET.fullmatch(t)
    if not m:
        raise Stop(f"相手の形が読めない（{t}）")
    repo, n = f"{OWNER}/{READ_AS[m.group(1)]}", m.group(2)
    it = gh(run, f"repos/{repo}/issues/{n}")
    head = ""
    if "pull_request" in it:
        pr = gh(run, f"repos/{repo}/pulls/{n}")
        if pr.get("merged"):
            return done("マージ済み", pr.get("merged_at"))
        head = ((pr.get("head") or {}).get("sha") or "").lower()
    if it.get("state") == "closed":
        return done("閉じた", it.get("closed_at"))
    if kind == "merge":
        return False, "まだ開いている"
    if kind == "user":
        return None, "人の答え（機械では読めない）"
    raw = gh(run, f"repos/{repo}/issues/{n}/comments?per_page=100")
    every = [c for c in raw if c.get("author_association") in TRUSTED]
    if after is not None:
        # #272 の P0-1：依頼のコメント（after）の後の答えを読む（待ちの始まりの時刻でなく）。結果が待ちの記録より前に出ても
        # 見落とさない。依頼のコメントが相手に無ければ、済みにも「まだ」にもせず読めない（打ち間違いを黙って通さない）
        if not any(c.get("id") == after for c in raw):
            raise Stop(f"依頼のコメント {after} が {t} に無い")
        cs = [c for c in every if type(c.get("id")) is int and c["id"] > after]
    else:
        cs = [c for c in every if c.get("created_at", "") >= since]

    def first_at(w: str, pool: list[dict], extra=lambda c: True) -> str | None:
        hits = sorted(c.get("created_at", "") for c in pool if (c.get("body") or "").lstrip().startswith(TEAM.heads(TEAM.heirs(w.lower())))
                      and word(c.get("body") or "") is not None and extra(c))
        return hits[0] if hits else None
    if kind == "verdict":
        want = [w for w in JUDGES.upper() if w.lower() in by]
        if head:
            # その 74 の B：PR の判定は、1 行目が今の head を名指す物だけを数える（待ち始める前の物も：書く前に済んでいた時）
            def names_head(c: dict) -> bool:
                return any(head.startswith(x) for x in HEX.findall(first_line(c.get("body") or "").lower()))
            firsts = {w: first_at(w, every, names_head) for w in want}
        else:
            firsts = {w: first_at(w, cs) for w in want}
        got = [w for w in want if firsts[w]]
        if pend is not None and len(got) < len(want):           # #273 E の V4：まだ答えていない担当だけが、相互待ちの辺の先
            pend.append("".join(w.lower() for w in want if w not in got))
        if len(got) == len(want):
            return done(f"{'・'.join(want)} の今の head（{head[:7]}）への判定が来た" if head else f"{'・'.join(want)} の判定が来た",
                        max(firsts.values()))
        return False, (f"今の head（{head[:7]}）への判定の来た担当：{'・'.join(got) or 'なし'}／待つ担当：{'・'.join(want)}" if head
                       else f"判定の来た担当：{'・'.join(got) or 'なし'}／待つ担当：{'・'.join(want)}（待ち始めた後）")
    if kind == "approval":
        # その 96 の 2（#1 G 7529331561、F の決め）：1 行目に「承認」の在る F のコメントのうち、編集されていない物で、
        # 対象の今の head（PR）か、待ちに書いた SHA-256 の全桁を名指す物だけを数える。後に 1 行目が「取り消」の F のコメントが
        # 在れば済みにしない。承認の後に head が変わった時は、古い head を名指す承認を数えない（既知の誤り）。
        fs = [c for c in cs if (c.get("body") or "").lstrip().startswith(TEAM.heads(MERGER))]
        # 承認の形は F の書き方だけ（「承認します」・「リリースの承認。」）。取り消し・否定・待ちの文は承認でない（#248 E の 1・2）
        retract = [c for c in fs if "取り消" in first_line(c.get("body") or "")]
        apps = [c for c in fs if c not in retract and APPROVE_RE.search(first_line(c.get("body") or ""))
                and not NOT_APPROVE_RE.search(first_line(c.get("body") or ""))
                and not (c.get("updated_at") and c.get("updated_at") != c.get("created_at"))]
        if not apps:
            return False, f"{_M} の承認がまだ"

        def names(c: dict) -> bool:
            body = (c.get("body") or "").lower()
            if sha:
                return sha in SHA256.findall(body)
            if head:
                return any(head.startswith(x) for x in HEX.findall(first_line(body)) if len(x) >= 7)
            return True                                          # Issue の承認（head も SHA-256 も無い）：今までの読み
        good = [c for c in apps if names(c)]
        if not good:
            return False, ("承認の後に head が変わった（承認は前の head を名指す）" if head and not sha
                           else "承認が、待ちの SHA-256 を名指さない")
        last = max(good, key=lambda c: c.get("created_at", ""))
        if any(c.get("created_at", "") >= last.get("created_at", "") for c in retract):
            return False, f"承認の後に、{_M} の取り消しが在る"
        return done(f"{_M} の承認が来た" + ("（head を名指す）" if head and not sha else "（SHA-256 を名指す）" if sha else ""),
                    min(c.get("created_at", "") for c in good))         # 実際に済んだ時刻は最初の承認
    if kind == "ask":
        # 頼んだ相手の役割（by）の書き手の、待ち始めの後のコメント。書き手は 1 行目の役割の頭（【X）で読む：全ての役割が
        # 同じ GitHub の利用者で書くので、頭の文字だけが見分け（限り：その 96 の F の足し）。
        # #273 E の所見 2：--after の時は、1 行目が依頼の ID を名指す答えだけを数える（中間の投稿・別の頼みへの投稿で済みにしない）。
        # 済んだ時刻は、各役割の最初の答えの遅い方（最後の投稿の時刻でない）。
        who = [w.upper() for w in by]
        req = re.compile(rf"(?<![0-9]){after}(?![0-9])") if after is not None else None

        def first_answer(w: str) -> str | None:
            hits = sorted(c.get("created_at", "") for c in cs if (c.get("body") or "").lstrip().startswith(TEAM.heads(TEAM.heirs(w.lower())))
                          and (req is None or req.search(first_line(c.get("body") or "")))
                          and not INTERIM_RE.search(first_line(c.get("body") or "")))
            return hits[0] if hits else None
        firsts_a = {w: first_answer(w) for w in who}
        got = [w for w in who if firsts_a[w]]
        if pend is not None and len(got) < len(who):
            pend.append("".join(w.lower() for w in who if w not in got))
        if len(got) == len(who):
            return done(f"{'・'.join(who)} の答えが来た（1 行目の役割の頭で読む" + ("・1 行目が依頼の ID を名指す物だけ）" if req else "）"),
                        max(firsts_a.values()))
        return False, f"答えの来た役割：{'・'.join(got) or 'なし'}／待つ役割：{'・'.join(who)}"
    if kind == "assign":
        # F のコメントの 1 行目が、待つ役割（その役割の 1 文字）と「割り当て・割り振」を名指せば済み。限りは ask と同じ。
        r_ = (role or "").upper()
        hits = sorted(c.get("created_at", "") for c in cs if (c.get("body") or "").lstrip().startswith(TEAM.heads(MERGER))
                      and re.search(r"割り当て|割り振", first_line(c.get("body") or ""))
                      and re.search(rf"(?<![A-Za-z0-9]){r_}(?![A-Za-z0-9])", first_line(c.get("body") or "")))   # G2・D1 は名指しでない
        return done(f"{_M} の割り当て（1 行目が {r_} を名指す）", hits[0]) if r_ and hits else (False, "割り当てがまだ")
    return False, "まだ"


def history(work: str, role: str) -> list[dict[str, Any]]:
    p = os.path.join(work, DIR, f"{role}.log")
    try:
        fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return []
    out = []
    with os.fdopen(fd, encoding="utf-8") as f:
        for ln in f:
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            if isinstance(d, dict):
                out.append(d)
    return out


def record_done(work: str, rows: list[dict[str, Any]], stamp: str) -> None:
    """「済んでいる」を初めて見た時刻を、今の待ち（since）ごとに 1 回だけ履歴に足す。"""
    for r in rows:
        if r.get("state") != "済んでいる（動かす）" or not r.get("since"):
            continue
        if any(h.get("done_seen_for") == r["since"] for h in history(work, r["role"])):
            continue
        write(os.path.join(place(work), f"{r['role']}.log"),
              json.dumps({"role": r["role"], "done_seen": stamp, "done_seen_for": r["since"], "done_at": r.get("done_at")},
                         ensure_ascii=False) + "\n",
              append=True)


def _t(x: Any) -> _dt.datetime | None:
    try:
        t = _dt.datetime.fromisoformat(str(x).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=_dt.timezone.utc)   # E の #195 の軽微：時差の無い時刻は UTC と読む


def self_meter(env: dict, home: str) -> dict[str, Any] | None:
    """set を流した会話の記録から、数だけの 1 組（v0.4.1 の順 2：#1 G 7525063371・F 7525085453・B 7525370438）。
    会話の識別・場所・中身は持たない。読めない時は None（記録に「self」を書かない＝未計測。0 で埋めない）。"""
    try:
        import meter                                             # 同じ場所の道具（meter が waits を読むので、ここで読む）
        path = meter.transcript(home, env.get("CLAUDE_CODE_SESSION_ID"))
        if not path:
            return None
        m = meter.read_transcript(path)
    except Exception:                                            # noqa: BLE001  計測は待ちの記録を止めない
        return None
    n, tot = m["responses"], m["tot"]
    if not n or not m["first"]:
        return None
    ctx = tot["input_tokens"] + tot["cache_read_input_tokens"] + tot["cache_creation_input_tokens"]
    return {"start": m["first"].strftime("%Y-%m-%dT%H:%M:%SZ"), "responses": n, "ctx_avg": round(ctx / n),
            "cache_read": tot["cache_read_input_tokens"], "output": tot["output_tokens"], "compactions": m["compactions"]}


def self_rows(work: str, lo: _dt.datetime) -> list[str]:
    """各役割の、窓の中の set に添えた自分の計測。最後の 1 組と、同じ会話（始めの時刻が同じ）の中の窓の間の増え。"""
    lines = ["== 各役割の自分の計測（waits.py set を流した会話の記録から。数だけ。set を流した時の値）",
             "| 役割 | 計測つきの set | 応答の数 | 1 回の応答あたりの文脈（平均、トークン） | キャッシュの読みの累積 | 圧縮の回数 | "
             "窓の中の増え（応答・キャッシュの読み） |", "| --- | --- | --- | --- | --- | --- | --- |"]
    for r in ROLES:
        snaps = [h["self"] for h in history(work, r) if "kind" in h and isinstance(h.get("self"), dict)
                 and (_t(h.get("since")) or lo) >= lo and all(isinstance(h["self"].get(k), int) for k in
                                                              ("responses", "ctx_avg", "cache_read", "compactions"))]
        if not snaps:
            lines.append(f"| {r} | 0 | 未計測 | 未計測 | 未計測 | 未計測 | 未計測 |")
            continue
        last, grow_n, grow_c = snaps[-1], 0, 0
        for st in dict.fromkeys(x.get("start") for x in snaps):
            g = [x for x in snaps if x.get("start") == st]
            grow_n += g[-1]["responses"] - g[0]["responses"]
            grow_c += g[-1]["cache_read"] - g[0]["cache_read"]
        lines.append(f"| {r} | {len(snaps)} | {last['responses']:,} | {last['ctx_avg']:,} | {last['cache_read']:,} | "
                     f"{last['compactions']} | {grow_n:,}・{grow_c:,} |")
    lines.append("- 数は、その役割が set を流した会話の物（同じ OS の利用者でも、ほかの会話は読まない）。set を流さなかった役割・"
                 "会話の記録が読めなかった回は「未計測」。増えは、同じ会話の中の最初と最後の set の差（会話が替われば分けて足す）。")
    return lines


def stats(work: str, now: _dt.datetime, hours: float) -> list[str]:
    """履歴から、直近 hours の役割ごとの数（読むだけ）。時間は時間の単位、小数 1 桁。B 7488418223 の 5 つの時刻：
    t1 相手が実際に済んだ（--record の done_at）・t2 waits.py が初めて見た（done_seen）・t3 F が知らせた（notified）・
    t4 記録を消した（clear）・t5 仕事へ戻った（このホストからは読めない：未計測）。区間ごとに、測れた件だけの平均と件数、
    測れなかった件数（未計測）を並べる。取れない時刻を、ほかの時刻や 0 で埋めない。"""
    lo = now - _dt.timedelta(hours=hours)
    lines = [f"== 待ちの実測（直近 {hours:g} 時間、このホストの履歴から。各区間は「測れた件数・平均（時間）・未計測の件数」）",
             "| 役割 | 待ちの件数 | 待った時間の計 | 済んだ → 初めて見た（t1→t2） | 初めて見た → 記録を消した（t2→t4） | "
             "知らせ → 記録を消した（t3→t4） | 今も開いている | 終わり方（clear・上書き・開いている） |",
             "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    sums = {"waits": 0, "clear": 0, "over": 0, "open": 0, "12": 0, "24": 0, "34": 0}
    for r in ROLES:
        cur, waits, total = None, 0, 0.0
        lags: dict[str, list[float]] = {"12": [], "24": [], "34": []}
        miss = {"12": 0, "24": 0, "34": 0}
        ends = {"clear": 0, "over": 0}

        def close(c: dict[str, Any], t4: _dt.datetime | None) -> None:
            """待ちを 1 つ閉じる（clear か、次の set の上書き）。窓の中の待ちは、どの区間でも「測れた」か「未計測」の
            どちらか 1 つに必ず入る（#1 E 7524568879 の Minor 1：上書きで終わった待ちが、どちらにも入らなかった）。
            上書きで終わった待ちに t4（記録を消した時刻）は無い：t2→t4・t3→t4 は未計測。次の set の時刻で埋めない。"""
            if c["since"] < lo:
                return
            ends["clear" if t4 else "over"] += 1
            for k, a_, b_ in (("12", c["t1"], c["t2"]), ("24", c["t2"], t4), ("34", c["t3"], t4)):
                if a_ and b_:
                    lags[k].append((b_ - a_).total_seconds() / 3600)
                else:
                    miss[k] += 1
        for h in history(work, r):
            if "kind" in h and _t(h.get("since")):
                if cur:
                    if cur["since"] >= lo:                        # C の #195 の軽微：clear の前に set が重なった時、前の待ちは次の set まで
                        total += (_t(h["since"]) - cur["since"]).total_seconds() / 3600
                    close(cur, None)
                cur = {"since": _t(h["since"]), "since_s": h["since"], "t1": None, "t2": None, "t3": None}
                if cur["since"] >= lo:
                    waits += 1
            elif "done_seen" in h and cur and h.get("done_seen_for") == cur["since_s"]:
                cur["t1"], cur["t2"] = _t(h.get("done_at")), _t(h["done_seen"])
            elif "notified" in h and cur:
                cur["t3"] = _t(h["notified"])
            elif "clear" in h and cur and _t(h["clear"]):
                t4 = _t(h["clear"])
                if cur["since"] >= lo:
                    total += (t4 - cur["since"]).total_seconds() / 3600
                close(cur, t4)
                cur = None

        def cell(k: str) -> str:
            xs = lags[k]
            return f"{len(xs)}・{sum(xs) / len(xs):.1f}・未計測 {miss[k]}" if xs else f"0・―・未計測 {miss[k]}"
        open_ = f"{(now - cur['since']).total_seconds() / 3600:.1f} 時間" if cur else "―"
        open_in = 1 if cur and cur["since"] >= lo else 0
        lines.append(f"| {r} | {waits} | {total:.1f} | {cell('12')} | {cell('24')} | {cell('34')} | {open_} | "
                     f"{ends['clear']}・{ends['over']}・{open_in} |")
        for k, v in (("waits", waits), ("clear", ends["clear"]), ("over", ends["over"]), ("open", open_in),
                     ("12", len(lags["12"])), ("24", len(lags["24"])), ("34", len(lags["34"]))):
            sums[k] += v
    n = sums["waits"]
    pct = lambda k: f"{sums[k]}/{n}（{100 * sums[k] / n:.0f}%）" if n else "0/0"
    lines.append(f"- 窓の中の全ての待ち {n} 件：clear で終わった {sums['clear']}・上書きで終わった {sums['over']}"
                 f"（clear の前に次の set が来た。t2→t4・t3→t4 は未計測に数える）・今も開いている {sums['open']}。"
                 f"測れた割合：t1→t2 {pct('12')}・t2→t4 {pct('24')}・t3→t4 {pct('34')}。"
                 "各区間で、測れた件数 ＋ 未計測 ＋ 今も開いている ＝ 待ちの件数")
    lines.append("- 「記録を消した」（t4）は担当が待ちの記録を消した時刻で、研究の仕事へ戻ったか（t5）は見ていない（未計測）。"
                 "t1→t2 は check --record を流す間隔に依る（F の定期の確認の間隔が上限）。")
    lines.append("- 「待った時間の計」は、上書きで終わった待ちを次の set までの長さで含む。Meter（meter.py --role）の"
                 "「待ちの時間」は clear で終わった待ちだけで、同じ数にならない（定義の違い。#1 E 7524568879 の Minor 2）。")
    lines += self_rows(work, lo)
    return lines


def judge(run: Callable[..., Any], rec: dict[str, Any], q: int | None,
          role: str) -> tuple[str, list[str], str | None, bool, list[tuple[str, str]]]:
    """1 つの待ちの状態（check の語）・相手ごとの理由・実際に済んだ時刻・読めない物が在ったか・相互待ちの辺
    （まだ済まない相手ごとの〔相手, まだ答えていない役割〕。#273 E の V4：答え済みの担当へは辺を作らない）。"""
    edges: list[tuple[str, str]] = []
    since = rec.get("since", "")
    if rec["kind"] == "empty":
        done = [(q not in (None, 0), "キューに物が来た" if q else "キューは空のまま")]
        ats: list = []
    else:
        done, ats = [], []
        for t in rec.get("on", []):
            pend: list[str] = []
            try:
                done.append(target_done(run, rec["kind"], t, since, rec.get("by", BOTH), ats, rec.get("sha", ""), role,
                                        rec.get("after"), pend))
            except Exception as e:                              # noqa: BLE001
                done.append(("err", f"読めない（{type(e).__name__}）"))
                continue
            if done[-1][0] is False:
                edges.append((t, pend[-1] if pend else answerers(rec)))
    targets = [f"{t}：{why}" for t, (_, why) in zip(rec.get("on", []) or ["キュー"], done)]
    done_at = None
    if rec["kind"] != "empty" and done and all(d is True for d, _ in done) and len(ats) == len(done) and all(ats):
        done_at = max(ats)                                      # 実際に済んだ時刻（相手の全てが済み、全ての時刻が読めた時の遅い方）
    err = any(d == "err" for d, _ in done)
    if rec["kind"] == "user" and not err:                       # C の #182：相手が無くても人の答え
        state = "機械では読めない" if not any(d is True for d, _ in done) else "済んでいる（動かす）"
    elif err:
        state = "読めない（GitHub か相手の形）"
    elif done and all(d is True for d, _ in done):
        state = "済んでいる（動かす）"
    elif any(d is None for d, _ in done):
        state = "機械では読めない" if not any(d is False for d, _ in done) else "待っている"
    else:
        state = "待っている"
    return state, targets, done_at, err, edges


def answerers(rec: dict[str, Any]) -> str:
    """待ちの相手の役割（#272 の P0-3 の辺）。verdict・ask は by、承認・割り当て・マージは F、ほかは役割を待たない。"""
    k = rec.get("kind")
    if k in ("verdict", "ask"):
        return rec.get("by", BOTH)
    return ANSWERS.get(k, "")


def cycles(waits: list[tuple[str, list[tuple[str, str]], str]]) -> list[tuple[list[str], list[str]]]:
    """まだ済まない待ちの辺（待つ役割 → 答える役割）の閉路。返すのは（役割の順、辺ごとの相手）の並び。役割の名だけでなく、
    辺は済んでいない待ち（仕事）ごとに作る：片方が済んでいれば（その役割が動く番）閉路にしない。"""
    edges: dict[str, dict[str, list[str]]] = {}
    for role, eg, _state in waits:
        for t, who in eg:                                       # 辺は judge が、まだ済まない相手（False）からだけ作る                                       # まだ済まない相手ごとの、まだ答えていない役割
            for s in who:
                if s != role:
                    edges.setdefault(role, {}).setdefault(s, []).append(t)
    found: list[tuple[list[str], list[str]]] = []

    def walk(path: list[str]) -> None:
        for nxt in sorted(edges.get(path[-1], {})):
            if nxt == path[0]:
                cyc = path + [nxt]
                found.append((cyc, ["・".join(dict.fromkeys(edges[x][y])) for x, y in zip(cyc, cyc[1:])]))
            elif nxt > path[0] and nxt not in path:             # 閉路は、名の最も小さい役割から 1 回だけ数える
                walk(path + [nxt])
    for r in sorted(edges):
        walk([r])
    return found


def cycle_text(cyc: list[str], ons: list[str]) -> tuple[str, str]:
    same = len(set(ons)) == 1
    return ("同じ相手" if same else "別の相手：疑い"), "→".join(cyc) + "（" + ("・".join(dict.fromkeys(ons))) + "）"


def _hours(now: _dt.datetime, t: str | None) -> float | None:
    try:
        return (now - _dt.datetime.fromisoformat(str(t).replace("Z", "+00:00"))).total_seconds() / 3600
    except ValueError:
        return None


def decided_at(run: Callable[..., Any], on: list[str], decider: str, done_at: str) -> str | None:
    """判断者の判断の時刻：相手の Issue・PR に、済んだ時刻より後に判断者の役割の頭（【X）で書かれた最初のコメント（#272 の P0-4）。
    既読の印・ほかの役割の中継は判断でない。書き手は今まで通り 1 行目の役割の頭で読む（全ての役割が同じ GitHub の利用者）。"""
    hits = []
    for t in on:
        m = TARGET.fullmatch(t)
        if not m:
            continue
        repo, n = f"{OWNER}/{READ_AS[m.group(1)]}", m.group(2)
        for c in gh(run, f"repos/{repo}/issues/{n}/comments?per_page=100"):
            if (c.get("author_association") in TRUSTED and (c.get("body") or "").lstrip().startswith("【" + decider.upper())
                    and c.get("created_at", "") > done_at):
                hits.append(c["created_at"])
    return min(hits) if hits else None


def phase_of(run: Callable[..., Any], rec: dict[str, Any], role: str, state: str, done_at: str | None,
             eg: list[tuple[str, str]], now: _dt.datetime, deadline: float) -> dict[str, Any]:
    """#272 の P0-4：済んだ待ちの判断の段（判断がまだ・判断済み・ユーザーの判断待ち・機械で読めない）と、期限の超え。
    期限は、済んだ待ち：済んだ時刻（判断済みは判断の時刻）から deadline 時間。待っている待ち：set の --due-hours（無ければ超えない）。"""
    dec = rec.get("decider") or role
    if state == "済んでいる（動かす）":
        if dec == "user":
            return {"phase": "ユーザーの判断待ち", "overdue": False}
        if not done_at:
            return {"phase": "済んだ時刻が読めない", "overdue": False}
        start = max(done_at, rec.get("since", ""))             # 待ちを置く前に済んでいた時は、待ちの始まりから数える
        if any(TARGET.fullmatch(t) for t in rec.get("on", [])):
            try:
                at = decided_at(run, rec.get("on", []), dec, done_at)
            except Exception:                                   # noqa: BLE001  （判断がまだ、とは言わない）
                return {"phase": "判断は読めない", "overdue": False, "unread": True}
            if at:
                h = _hours(now, at)
                return {"phase": "判断済み", "overdue": h is not None and h > deadline, "phase_hours": h}
            h = _hours(now, start)
            return {"phase": "判断がまだ", "overdue": h is not None and h > deadline, "phase_hours": h}
        h = _hours(now, start)
        return {"phase": "済んだ（判断は機械で読めない）", "overdue": h is not None and h > deadline, "phase_hours": h}
    if state == "待っている" and rec.get("due_hours"):
        h = _hours(now, rec.get("since", ""))
        if h is not None and h > rec["due_hours"]:
            return {"phase": "期限超え", "overdue": True, "phase_hours": h,
                    "pending": "".join(dict.fromkeys("".join(w for _, w in eg)))}
    return {"phase": state, "overdue": False}


def check(work: str, run: Callable[..., Any], now: _dt.datetime,
          meta: dict[str, Any] | None = None, deadline: float = 2.0) -> tuple[list[dict[str, Any]], bool]:
    try:
        rows, bad = queue_rows(run, timeout=30)
        if bad:                                                 # 片方でも読めなければ、数は出さない（少なく見せない）
            rows = None
    except Exception as e:                                      # noqa: BLE001
        rows, bad = None, [f"キュー（{type(e).__name__}）"]
    out, unread = [], bool(bad)
    every_wait: list[tuple[str, list[tuple[str, str]], str]] = []      # 全ての役割の全ての待ち（#272 の P0-2・P0-3）
    unreadable: set[str] = set()
    for r in ROLES:
        rec = read(work, r)
        q = None if rows is None else len(rows[r]["owner"]) + len(rows[r]["needs"])
        row: dict[str, Any] = {"role": r, "queue": q}
        if rec is None:
            row["state"] = "記録なし・キューが空" if q == 0 else "記録なし・キューあり" if q else "記録なし（キューを読めない）"
        elif rec.get("broken"):
            row["state"], unread = "記録が壊れている", True
            unreadable.add(r)
        else:
            since = rec.get("since", "")
            try:
                age = (now - _dt.datetime.fromisoformat(since.replace("Z", "+00:00"))).total_seconds() / 3600
            except ValueError:
                age = None
            row.update(kind=rec["kind"], on=rec.get("on", []), since=since, hours=None if age is None else round(age, 1),
                       note=rec.get("note"), decider=rec.get("decider") or r, due_hours=rec.get("due_hours"))
            if isinstance(rec.get("notified"), str):             # その 74 の B：F が知らせた後も記録が消えない
                try:
                    row["notified_hours"] = round((now - _dt.datetime.fromisoformat(
                        rec["notified"].replace("Z", "+00:00"))).total_seconds() / 3600, 1)
                except ValueError:
                    pass
            row["state"], row["targets"], done_at, err, eg = judge(run, rec, q, r)
            if done_at:
                row["done_at"] = done_at
            ph = phase_of(run, rec, r, row["state"], done_at, eg, now, deadline)
            if ph.pop("unread", False):
                err = True
            row.update(ph)
            if err:
                unread = True
                unreadable.add(r)
            every_wait.append((r, eg, row["state"]))
            more = []
            for w in read_more(work, r):                        # #272 の P0-2：足した待ちも読む（最初の待ちの行は今まで通り）
                if w.get("broken"):
                    more.append({"state": "記録が壊れている"})
                    unread = True
                    unreadable.add(r)
                    continue
                st, tg, dat, err, eg = judge(run, w, q, r)
                m = {"kind": w["kind"], "on": w.get("on", []), "since": w.get("since", ""), "state": st, "targets": tg,
                     "decider": w.get("decider") or r}
                if dat:
                    m["done_at"] = dat
                ph = phase_of(run, w, r, st, dat, eg, now, deadline)
                if ph.pop("unread", False):
                    err = True
                m.update(ph, due_hours=w.get("due_hours"))
                if err:
                    unread = True
                    unreadable.add(r)
                more.append(m)
                every_wait.append((r, eg, st))
            if more:
                row["more"] = more
        out.append(row)
    # 読めた「待っている」の待ちだけで見つけた閉路は、読めない待ちが何であっても閉路のまま（辺は消えない）。読めない待ちが在る時は
    # 「閉路が無い」とは言えないので、不完全の行を足す（0 件として扱わない：#272 の P0）
    cyc = cycles(every_wait)
    for c_, ons in cyc:
        kind_, text = cycle_text(c_, ons)
        for row in out:
            if row["role"] in c_:
                row.setdefault("cycle", []).append(text)
    if meta is not None:                                        # --lines・表が読む（json の形〔役割ごとの行の並び〕は替えない）
        meta["cycles"] = [cycle_text(c_, ons) + ("・".join(sorted(set(c_))),) for c_, ons in cyc]
        meta["cycle_unreadable"] = sorted(unreadable)
    return out, unread


def main(argv: list[str] | None = None, run: Callable[..., Any] = subprocess.run, out=sys.stdout,
         now: Callable[[], _dt.datetime] = lambda: _dt.datetime.now(_dt.timezone.utc), env: dict | None = None,
         home: str | None = None) -> int:
    ap = argparse.ArgumentParser(prog="waits.py")
    ap.add_argument("--work", default=_roles.work_home())
    sub = ap.add_subparsers(dest="cmd", required=True)
    s1 = sub.add_parser("set")
    s1.add_argument("role")
    s1.add_argument("kind")
    s1.add_argument("on", nargs="*")
    s1.add_argument("--note", default="")
    s1.add_argument("--by", default=",".join(BOTH), help=f"verdict で待つ担当（{TEAM.words(JUDGES)}。, でつなぐ）。ask は頼んだ役割（{TEAM.words()}）")
    s1.add_argument("--add", action="store_true", help="今の待ちを残して足す（1 つの役割が複数の待ちを持つ。その 96 の 2）")
    s1.add_argument("--sha", default="", help="approval：承認が名指すはずの SHA-256 の全桁（利用者に渡す文など）")
    s1.add_argument("--after", default="", help="依頼のコメントの ID（相手の Issue の物）：その後の答えを読む（#272 の P0-1）")
    s1.add_argument("--due-hours", default="", help="待っている間の期限（時間。0 より大きく 720 まで）：超えたら答える役割に 1 回（#272 の P0-4）")
    s1.add_argument("--decider", default="", help=f"結果を受けて判断する役割（{TEAM.words()} か user）。省けば待ちを置いた役割（#272）")
    s2 = sub.add_parser("clear")
    s2.add_argument("role")
    s2.add_argument("--on", help="この相手の待ちだけを消す（無ければ全ての待ち）")
    s6 = sub.add_parser("table", help="その役割の全ての待ちの、今の状態の短い表（GitHub をその場で読む）")
    s6.add_argument("role")
    s4 = sub.add_parser("notified", help="F が知らせた時刻を、その役割の記録に足す（check が知らせてからの時間を出す）")
    s4.add_argument("role")
    s3 = sub.add_parser("check")
    g3 = s3.add_mutually_exclusive_group()
    g3.add_argument("--json", action="store_true")
    g3.add_argument("--lines", action="store_true", help="F が送る 1 行（済んでいる・キューが空）")
    s3.add_argument("--deadline-hours", default="2", help="済んだ待ちの判断・記録の消しの期限（時間。既定 2＝F の (−1b)(iv)）")
    s3.add_argument("--record", action="store_true", help="済んでいるを初めて見た時刻を履歴に足す（v0.4 の実測）")
    s7 = sub.add_parser("next", help="役割の次の作業（GitHub の [作業] の行から。#272）")
    s7.add_argument("role")
    s7.add_argument("--from", dest="from_", action="append", default=[], help="足して読む Issue（<repo>#番号。何度でも）")
    g7 = s7.add_mutually_exclusive_group()
    g7.add_argument("--count", action="store_true", help="READY の数だけ（読めなければ「読めない」と終了の値 1）")
    g7.add_argument("--json", action="store_true")
    for name, hlp in (("take", "役割の READY の作業を取る（RUNNING を書いて読み直す。#272 の順 2）"),
                      ("done", "役割の作業を済みにする（DONE を書いて読み直す。#272 の順 2）")):
        s8 = sub.add_parser(name, help=hlp)
        s8.add_argument("role")
        s8.add_argument("id", nargs=None if name == "done" else "?", help="作業の id（take は省けば先頭の READY）")
        s8.add_argument("--from", dest="from_", action="append", default=[], help="足して読む Issue（<repo>#番号）")
        s8.add_argument("--leak-local", help="漏えいの検査のローカルの禁止の値の設定（既定は leakcheck の既定の場所）")
    s5 = sub.add_parser("stats")
    s5.add_argument("--hours", type=float, default=72.0)
    a = ap.parse_args(argv)
    work = os.path.abspath(a.work)
    try:
        if a.cmd in ("set", "clear", "notified", "table", "next", "take", "done") and (len(a.role) != 1 or a.role not in ROLES):
            raise Stop(f"役割は {TEAM.words()} の 1 文字")
        stamp = now().strftime("%Y-%m-%dT%H:%M:%SZ")
        if a.cmd == "set":
            if a.kind not in KINDS:
                raise Stop("種類は " + "・".join(KINDS))
            for t in a.on:
                if not (TARGET.fullmatch(t) or (t.startswith("file:") and a.kind == "job"
                                                 and not any(ord(ch) < 32 or ord(ch) == 127 for ch in t))):   # E の #183
                    raise Stop(f"相手は <basilisk-cupy|ccd-two-phase|ai-research-harness>#番号（job は file:<場所>）：{t}")
            if a.kind not in ("empty", "user") and not a.on:
                raise Stop(f"{a.kind} は相手が要る")
            if len(a.note) > 200:
                raise Stop("--note は 200 字まで")
            by = "".join(sorted(set(a.by.replace(",", "").lower())))
            if a.kind == "ask":
                if not by or set(by) - set(ROLES):
                    raise Stop(f"ask の --by は頼んだ役割（{TEAM.words()}）")
            elif not by or set(by) - set(JUDGES):
                raise Stop(f"--by は {TEAM.words(JUDGES)}（2 つなら , でつなぐ）")
            if a.sha and (a.kind != "approval" or not re.fullmatch(r"[0-9a-f]{64}", a.sha)):
                raise Stop("--sha は approval の時だけ、SHA-256 の全桁（64 字の小文字）")
            after = None
            if a.after:
                if not re.fullmatch(r"[1-9][0-9]{0,18}", a.after):
                    raise Stop("--after は依頼のコメントの ID（数）")
                if a.kind not in AFTER_KINDS or len(a.on) != 1 or not TARGET.fullmatch(a.on[0]):
                    raise Stop("--after は " + "・".join(AFTER_KINDS) + " の、相手の Issue・PR が 1 つの時だけ")
                after = int(a.after)
            due = None
            if a.due_hours:
                try:
                    due = float(a.due_hours)
                except ValueError:
                    raise Stop("--due-hours は時間の数") from None
                if not 0 < due <= 720:
                    raise Stop("--due-hours は 0 より大きく 720 まで")
            if a.decider and a.decider not in DECIDERS:
                raise Stop(f"--decider は {TEAM.words()} の 1 文字か user")
            rec = {"role": a.role, "kind": a.kind, "on": a.on, "since": stamp, "note": a.note}
            if a.decider:                                       # 省いた時は記録しない（読む側が待ちを置いた役割とする）
                rec["decider"] = a.decider
            if after is not None:
                rec["after"] = after
            if due is not None:
                rec["due_hours"] = due
            if a.kind in ("verdict", "ask"):
                rec["by"] = by
            if a.sha:
                rec["sha"] = a.sha
            me = self_meter(os.environ if env is None else env, home or os.path.expanduser("~"))
            if me:
                rec["self"] = me
            d = place(work)
            first = read(work, a.role)
            if a.add and first is not None and not first.get("broken"):
                more = read_more(work, a.role) + [rec]              # 最初の待ちは残す（check・stats は最初の待ちを読む）
                write(os.path.join(d, f"{a.role}.more.json"), json.dumps(more, ensure_ascii=False) + "\n")
            else:
                write(os.path.join(d, f"{a.role}.json"), json.dumps(rec, ensure_ascii=False) + "\n")
                if not a.add and os.path.lexists(os.path.join(d, f"{a.role}.more.json")):
                    os.remove(os.path.join(d, f"{a.role}.more.json"))   # 足さない set は、全ての待ちを替える（今までの意味）
            write(os.path.join(d, f"{a.role}.log"), json.dumps(rec, ensure_ascii=False) + "\n", append=True)
            print(f"== 待ちを{'足した' if a.add else '記録した'}：{a.role}・{KINDS[a.kind]}{'（' + '・'.join(by.upper()) + '）' if a.kind == 'verdict' else ''}・"
                  f"{' '.join(a.on) or '―'}（{stamp} から）" +
                  (f"。自分の計測：応答 {me['responses']:,}・1 回の応答あたりの文脈 {me['ctx_avg']:,}" if me else
                   "。自分の計測：未計測（この会話の記録が読めない）"), file=out)
            return 0
        if a.cmd == "notified":
            rec = read(work, a.role)
            if rec is None or rec.get("broken"):
                raise Stop(f"役割 {a.role} の待ちの記録が無いか壊れている（知らせた時刻を足せない）")
            rec["notified"] = stamp
            d = place(work)
            write(os.path.join(d, f"{a.role}.json"), json.dumps(rec, ensure_ascii=False) + "\n")
            write(os.path.join(d, f"{a.role}.log"),
                  json.dumps({"role": a.role, "notified": stamp}, ensure_ascii=False) + "\n", append=True)
            print(f"== 知らせた時刻を記録した：{a.role}（{stamp}）", file=out)
            return 0
        if a.cmd == "clear":
            d = place(work)
            p, pm = os.path.join(d, f"{a.role}.json"), os.path.join(d, f"{a.role}.more.json")
            if a.on:                                             # 1 つの相手だけを外す（同じ待ちのほかの相手は残す。#248 E の 3）
                first = read(work, a.role)
                ws = ([] if first is None or first.get("broken") else [first]) + [w for w in read_more(work, a.role)
                                                                                   if not w.get("broken")]
                if not any(a.on in w.get("on", []) for w in ws):
                    raise Stop(f"役割 {a.role} の待ちに、相手 {a.on} が無い（何も消していない）")
                for w in ws:
                    w["on"] = [t for t in w.get("on", []) if t != a.on]
                ws = [w for w in ws if w.get("on") or w.get("kind") in ("empty", "user")]
                if ws:                                           # 残りの最初の物を、最初の待ちに
                    write(p, json.dumps(ws[0], ensure_ascii=False) + "\n")
                elif os.path.lexists(p):
                    os.remove(p)
                write(pm, json.dumps(ws[1:], ensure_ascii=False) + "\n")
                write(os.path.join(d, f"{a.role}.log"), json.dumps({"role": a.role, "clear_on": a.on, "at": stamp},
                                                                    ensure_ascii=False) + "\n", append=True)
                print(f"== 待ちの相手を 1 つ外した：{a.role}・{a.on}（{stamp}）", file=out)
                return 0
            for x in (p, pm):
                if os.path.lexists(x):
                    os.remove(x)
            write(os.path.join(d, f"{a.role}.log"),
                  json.dumps({"role": a.role, "clear": stamp}, ensure_ascii=False) + "\n", append=True)
            print(f"== 待ちを消した：{a.role}（{stamp}）", file=out)
            return 0
        if a.cmd == "table":
            for line in table(work, run, now(), a.role):
                print(line, file=out)
            return 0
        if a.cmd == "next":
            ws = ([] if (r0 := read(work, a.role)) is None else [r0]) + read_more(work, a.role)
            extra = list(a.from_) + [t for w in ws for t in w.get("on", []) if TARGET.fullmatch(t)]
            try:
                if any(w.get("broken") for w in ws):
                    # E 7881540066 の所見 3：壊れた記録の相手を黙って飛ばすと、件数が偽になる
                    raise workmod.Unreadable(f"役割 {a.role} の待ちの記録が壊れている（読む所が定まらない）")
                p_ = workmod.plan(run, a.role, extra)
            except workmod.Unreadable as e:
                print("読めない" if a.count else f"=== 作業を読めない（{e}）：件数は出さない（作業が無い、とは読まない） ===", file=out)
                return 1
            if a.count:
                print(len(p_["ready"]), file=out)
            elif a.json:
                print(json.dumps({k: v for k, v in p_.items() if k != "mine"}, ensure_ascii=False, indent=1), file=out)
            else:
                for line in workmod.text(p_):
                    print(line, file=out)
            return 0
        if a.cmd in ("take", "done"):
            try:
                fn = workmod.take if a.cmd == "take" else workmod.done
                r = fn(run, a.role, a.id, list(a.from_), a.leak_local)
            except workmod.Unreadable as e:
                print(f"=== 読めない・書けない（{e}）：取ったとも済んだとも読まない（next で読み直す） ===", file=out)
                return 1
            except workmod.Refused as e:
                print(f"=== 書かない：{e} ===", file=out)
                return 2
            if a.cmd == "take" and not r["held"]:
                print(f"=== 先に取られた：{r['id']}（先の取得 {r['holder']}。自分の行 {r['comment']} は無効の行）。"
                      f"次の READY：{r['next'] or 'なし'} ===", file=out)
                return 2
            if a.cmd == "done" and not r["done"]:
                print(f"=== DONE を書いた（{r['comment']}）が、読み直して DONE と読めない：next で確かめる ===", file=out)
                return 2
            print(f"== {'取った' if a.cmd == 'take' else '済み'}：{r['id']}（コメント {r['comment']}）"
                  + (f"。次の READY：{r['next']}" if a.cmd == "done" else ""), file=out)
            return 0
        if a.cmd == "stats":
            for line in stats(work, now(), a.hours):
                print(line, file=out)
            return 0
        try:
            deadline = float(a.deadline_hours)
        except ValueError:
            raise Stop("--deadline-hours は時間の数") from None
        if not 0 < deadline <= 720:
            raise Stop("--deadline-hours は 0 より大きく 720 まで")
        meta: dict[str, Any] = {}
        rows, unread = check(work, run, now(), meta, deadline)
        if a.record:
            record_done(work, rows, stamp)
        if a.lines:
            emit = []                                            # （同じ行かを見る鍵, 行）
            for r in rows:
                waits_ = ([r] if "kind" in r else []) + [dict(m, role=r["role"], extra=True) for m in r.get("more", [])
                                                         if "kind" in m]
                for w in waits_:
                    on = "・".join(w.get("on") or []) or "自分のキュー"
                    rr, dec = w["role"], w.get("decider") or w["role"]
                    if dec == "user":                            # #273 E の所見 4：行の頭は役割の 1 文字。ユーザーの判断は B が上げる
                        dec = TEAM.lead("user")
                        user_note = f"判断者はユーザー（{dec.upper()} が上げる）"
                    else:
                        user_note = ""
                    ph, over, hh = w.get("phase", w["state"]), w.get("overdue", False), w.get("phase_hours") or 0.0
                    key = f"{rr}|{w.get('since', '')}|{on}|{ph}|{'期限超え' if over else ''}"
                    if ph == "期限超え":                          # 待っている待ちの期限の超え：まだ答えていない役割に 1 回
                        for p_ in w.get("pending") or "":
                            emit.append((key + "|" + p_, f"{p_}\tGitHub のキューを確認：{on}（{rr} の待ち〔{KINDS[w['kind']]}〕が"
                                                          f"期限 {w['due_hours']:g} 時間を超えた：{hh:.1f} 時間）"))
                        continue
                    if w["state"] != "済んでいる（動かす）" or (ph == "判断済み" and not over):
                        continue
                    # #273 E の V9：役割に待ちが 2 つ以上在る時は、済んだ待ちの相手だけを外す命令にする（ほかの待ちを消させない）
                    several = bool(r.get("more"))
                    clear = ("・".join(f"waits.py clear {rr} --on {t}" for t in w["on"]) if several and w.get("on")
                             else f"waits.py clear {rr}")
                    if over and ph == "判断がまだ":                 # #272 の P0-4：結果が在るのに判断者の判断がまだ
                        text = (f"{dec}\tGitHub のキューを確認：{on}（結果が来てから {hh:.1f} 時間、判断者 {dec} の判断がまだ。"
                                f"判断したら {clear}）" if dec == rr else
                                f"{dec}\tGitHub のキューを確認：{on}（{rr} の待っていた結果が来てから {hh:.1f} 時間、判断者 {dec} の"
                                f"判断がまだ。{rr} は判断の後に {clear}）")
                    elif over:                                    # 完了済みを待ち続けている（判断済み・機械で読めない）
                        text = (f"{rr}\tGitHub のキューを確認：{on}（{'判断済み' if ph == '判断済み' else '済んで'}から {hh:.1f} 時間、"
                                f"待ちの記録が残る。{clear}）")
                    elif dec == rr:
                        text = f"{dec}\tGitHub のキューを確認：{on}（待っていた{KINDS[w['kind']]}が済んだ。{clear} の後に続きを）"
                    else:
                        text = (f"{dec}\tGitHub のキューを確認：{on}（{rr} の待っていた{KINDS[w['kind']]}が済んだ。"
                                f"{user_note or '判断者は ' + dec}。{rr} は判断の後に {clear}）")
                    emit.append((key, text))
                if r["state"] == "記録なし・キューが空":
                    emit.append((f"{r['role']}|empty-queue",
                                 f"{r['role']}\t（キューが空：{TEAM.lead('user').upper()} が先の仕事を足す）"))
            for kind_, text, who in meta.get("cycles", []):
                emit.append((f"cycle|{text}", f"*\t相互待ち（{kind_}）：{text}。判断者 {who} に知らせる"))
            if meta.get("cycle_unreadable"):
                emit.append((f"cycle-unreadable|{'・'.join(meta['cycle_unreadable'])}",
                             f"*\t相互待ちの確かめは不完全（読めない待ち：{'・'.join(meta['cycle_unreadable'])}）"))
            # #272 の P0-5 の最小（F 7880018544 の 2）：--record の時は、前の --record の回に出した行と同じ物を出さない
            seen_p = os.path.join(place(work), "lines-seen.json") if a.record else ""
            seen: set[str] = set()
            if seen_p:
                try:
                    fd = os.open(seen_p, os.O_RDONLY | os.O_NOFOLLOW)
                    with os.fdopen(fd, encoding="utf-8") as f:
                        v = json.load(f)
                    seen = set(v) if isinstance(v, list) and all(isinstance(x, str) for x in v) else set()
                except (OSError, ValueError):
                    seen = set()                                  # 読めない時は全てを出す（黙らない側）
            for key, text in emit:
                if key not in seen:
                    print(text, file=out)
            if seen_p:
                write(seen_p, json.dumps(sorted(k for k, _ in emit), ensure_ascii=False) + "\n")
        elif a.json:
            print(json.dumps(rows, ensure_ascii=False, indent=1), file=out)
        else:
            print("| 役割 | 状態 | 種類 | 相手 | 待ち（時間） | キュー |", file=out)
            print("| --- | --- | --- | --- | --- | --- |", file=out)
            for r in rows:
                note = f"（F が知らせてから {r['notified_hours']} 時間）" if "notified_hours" in r else ""
                print(f"| {r['role']} | {r['state']}{note} | {KINDS.get(r.get('kind'), '―')} | "
                      f"{'；'.join(r.get('targets', [])) or '―'} | {r.get('hours', '―')} | "
                      f"{'読めない' if r['queue'] is None else r['queue']} |", file=out)
                for m in r.get("more", []):
                    print(f"| {r['role']}（足した待ち） | {m['state']} | {KINDS.get(m.get('kind'), '―')} | "
                          f"{'；'.join(m.get('targets', [])) or '―'} | ― | ― |", file=out)
            for kind_, text, _who in meta.get("cycles", []):
                print(f"- 相互待ち（{kind_}）：{text}", file=out)
            if meta.get("cycle_unreadable"):
                print(f"- 相互待ちの確かめは不完全（読めない待ち：{'・'.join(meta['cycle_unreadable'])}）", file=out)
        return 1 if unread else 0
    except Stop as e:
        print(f"=== WAITS STOP：{e} ===", file=out)
        return 1


if __name__ == "__main__":
    sys.exit(main())
