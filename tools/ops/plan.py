#!/usr/bin/env python3
"""始められる票を、依存と資源を見て順に並べる（#305、親 #303 の 3 節）。**読むだけ**：書かない・起こさない・AI を使わない。

    python3 -I tools/ops/plan.py [--ledger '<台帳の show の命令>'] [--usage <usage_now.py の出力>] [--fable <残り%>@<日付>] [--role v] [--json]
    python3 -I tools/ops/plan.py --state <記録.json>              # 前の時点の記録で流し直す

入力：開いている票（両方のリポジトリ。欄は task.md の字）、project.toml の `[subagents]`・`[plan]`、動いている副（会話の記録の名と印）、
計算の台帳の show、この計算機の空き、利用枠。**読めない物は「不明」とし、普段の上限で動く。**
並べ方（点数の足し算にしない）：
  1 外す：依存が終わっていない／凍結（backlog）／ほかの札で始められない／終わりの条件が無い／資源が足りない。
  2 順：安全と問題の票 → 優先度 → 後ろで待つ票の数 → 未確認の依存が少ない → 短い。
  3 埋める：上の票が待っている資源を使わない票だけを、空きに入れる。
  4 確かめの依頼（needs:）が [plan].checks 件以上なら、確かめを増やす票（重・中で、検証の役の物でない）を始めない。本線の欠け
    （題に「欠け」）は除く。
依存の欄：`無し` か番号。`#12（未確認）` は、終わっていなくても外さず、順だけを下げる。札が blocked でも、開いた依存が無ければ「始められる」と出す。
"""

from __future__ import annotations

import argparse
import datetime as _dt
import glob
import json
import os
import re
import shlex
import subprocess
import sys
import time
import tomllib
import unicodedata
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import problems  # noqa: E402
import roles as _roles  # noqa: E402

REPOS = problems.REPOS
FAMILIES = ("fable", "opus", "sonnet")
FIELD = re.compile(r"\*\*([^*\n]{1,12}?)(?:（[^）]*）)?\*\*\s*[：:]")
CHECKING = ("重", "中")
WEEK, FIVE = 7 * 24.0, 5.0


# ---------------------------------------------------------------- 票の読み

def fields(body: str) -> dict[str, str]:
    """`**名**：値` の欄（1 行に 2 つ以上でもよい）。"""
    s = re.sub(r"<!--.*?-->", "", body or "", flags=re.S).replace("\r", "")
    at = list(FIELD.finditer(s))
    return {m.group(1).strip(): s[m.end():(at[i + 1].start() if i + 1 < len(at) else len(s))].split("\n## ")[0].strip()
            for i, m in reversed(list(enumerate(at)))}


def number(text: str, unit: str) -> float | None:
    m = re.search(rf"([0-9]+(?:\.[0-9]+)?)\s*{unit}", text)
    return float(m.group(1)) if m else None


def hours(text: str) -> float | None:
    if "半日" in text:
        return 12.0
    for unit, k in ((r"日(?!\d)", 24.0), (r"時間", 1.0), (r"分", 1 / 60)):
        v = number(re.sub(r"[0-9.]+\s*コア時間", "", text), unit)
        if v is not None:
            return v * k
    return None


def ticket(repo: str, it: dict, team: _roles.Team) -> dict:
    f, labels = fields(it.get("body") or ""), [x["name"] if isinstance(x, dict) else x for x in it.get("labels") or []]
    dep, limit = f.get("依存"), f.get("上限") or ""
    deps = []
    if dep is not None and not dep.startswith("無し"):
        for m in re.finditer(r"(?:(ccd-two-phase|ai-research-harness|研究|基盤)\s*)?#([1-9][0-9]*)(（[^）]*未確認[^）]*）)?", dep):
            deps.append((f"{dict(研究=REPOS[0], 基盤=REPOS[1]).get(m.group(1), m.group(1) or repo)}#{m.group(2)}", bool(m.group(3))))
    model = next((x for x in re.findall(r"fable|opus|sonnet", (f.get("モデルと理由") or f.get("モデル") or "").lower())), None)
    owners = [n.split(":", 1)[1] for n in labels if n.startswith("owner:")]
    who = owners[0] if len(owners) == 1 else ""
    if who in tuple(team.past):                                 # 移す間：前の役の票は、引き継いだ役の列に出す
        who = team.heirs(who)[1:2]
    return dict(id=f"{repo}#{it['number']}", title=(it.get("title") or "")[:60], labels=labels, owner=who,
                deps=deps, dep_known=dep is not None and (dep.startswith("無し") or bool(deps)), end=bool(f.get("終わりの条件")),
                weight=(f.get("重さ") or "")[:4], model=model, core=number(limit, "コア時間"), gb=number(limit, "GB"), hours=hours(limit),
                gap="欠け" in (it.get("title") or "") or "本線の欠け" in (it.get("body") or ""),
                problem=problems.LABEL in labels, safety="安全" in (it.get("title") or ""), pr="pull_request" in it,
                trusted=it.get("author_association") in problems.TRUSTED)


# ---------------------------------------------------------------- 利用枠

def usage_state(u: dict | None, cfg: dict, caps: dict, now: float) -> dict:
    """利用枠の読み：cap（系 → 同時の上限）・only（本線と確かめだけか）・why（並び）。u の割合は 0〜100、時刻は秒。"""
    out = dict(cap=dict(caps), only=False, why=[])
    week, five = (u or {}).get("seven_day") or {}, (u or {}).get("five_hour") or {}
    used, reset = week.get("used"), week.get("resets_at")
    if used is None or reset is None or reset <= now:
        out["why"].append("週の利用枠：不明（普段の上限で動く）")
    else:
        left_h = (reset - now) / 3600
        passed = 100 * (1 - left_h / WEEK)
        spare = 100 - used - (used / passed * (100 - passed) if passed > 0 else 0)
        out["why"].append(f"週の利用枠：使用 {used:.0f} %、経過 {passed:.0f} %、リセットまで {left_h:.1f} 時間（今の速さなら、リセットの時の余りは {max(spare, 0):.0f} %）")
        if used >= cfg["stop"]:
            out["cap"] = dict.fromkeys(caps, 0)
            out["why"].append(f"使用が {cfg['stop']} % 以上：新しい副を起こさず、途中を保存する")
        elif left_h <= cfg["reset_hours"] and spare >= cfg["reset_left"]:
            out["cap"]["opus"] = max(caps.get("opus", 0), cfg["reset_opus"])
            out["why"].append(f"リセットの前に {cfg['reset_left']} % 以上余る見込み：始めてよい票だけを前倒し（Opus の副は {out['cap']['opus']} 体まで）")
        elif used - passed >= cfg["ahead"]:
            out["only"] = True
            out["why"].append(f"使用が経過より {cfg['ahead']} ポイント以上高い：本線と確かめだけ")
        elif passed - used >= cfg["behind"]:
            out["why"].append(f"使用が経過より {cfg['behind']} ポイント以上低い：枠の上限まで並べる")
    if five.get("used") is None or (five.get("resets_at") or 0) <= now:
        out["why"].append("5 時間の利用枠：不明")
    elif five["used"] >= cfg["five_hour"]:
        out["cap"] = dict.fromkeys(caps, 0)
        out["why"].append(f"5 時間の利用枠が {five['used']:.0f} %：新しい副は、その枠のリセットの後")
    f = (u or {}).get("fable")
    if not f:
        out["why"].append("Fable の残り：不明")
    else:
        out["why"].append(f"Fable の残り：{f['left']:.0f} %（{f['at']} にユーザーが伝えた数。その後は推定）")
        out["fable_gap_only"] = f["left"] <= cfg["fable_low"]
    return out


# ---------------------------------------------------------------- 並べる

def plan(state: dict, team: _roles.Team, cfg: dict) -> dict:
    now = state["now"]
    ts = [ticket(r, it, team) for r, items in state["items"].items() for it in items]
    open_ = {t["id"]: t for t in ts}
    use = usage_state(state.get("usage"), cfg, {k: team.caps.get(k, 0) for k in FAMILIES}, now)
    run: dict[str, int] = {k: 0 for k in FAMILIES}
    for x in state.get("helpers") or []:
        run[x["model"]] = run.get(x["model"], 0) + 1
    free = {k: use["cap"].get(k, 0) - run.get(k, 0) for k in FAMILIES}
    led = state.get("ledger")
    core = led["line"] - led["used"] - sum(max(0.0, r[0] - r[1]) for r in led["reserved"].values()) if led else None
    gb = led["limit_GB"] - max(led["GB"], sum(r[2] for r in led["reserved"].values())) if led and led.get("limit_GB") else None
    ratio = float(cfg.get("estimate_ratio", 1.0))
    heavy = sum(1 for r in led["reserved"].values() if r[0] >= cfg["heavy_core"]) if led else 0        # 重い計算：見積もりがこの値以上の予約
    waiting = lambda i: sum(1 for t in ts if t["trusted"] and any(d == i for d, _ in t["deps"]))        # noqa: E731
    checks = [t["id"] for t in ts if any(n.startswith("needs:") for n in t["labels"])]           # 確かめの依頼の札が在る物
    held, can, judges = [], [], tuple(team.duty("review_math", team.current))
    for t in ts:
        L, notes = set(t["labels"]), []
        wait = [d for d, soft in t["deps"] if d in open_ and not soft]
        if "type:epic" in L or t["pr"]:
            continue
        why = None
        if "status:doing" in L:
            why = "進行中"
        elif "status:review" in L or "status:decision" in L:
            why = "判定か決めを待っている"
        elif "needs-user" in L:
            why = "ユーザーの答えを待っている"
        elif "status:backlog" in L:
            why = "凍結か後回し（backlog）"
        elif not t["dep_known"]:
            why = "依存の欄が無いか、読めない（「無し」か番号を書く）"
        elif wait:
            why = "依存が終わっていない：" + "・".join(wait)
        elif not t["end"]:
            why = "終わりの条件が無い"
        elif use["only"] and not (t["gap"] or t["problem"] or "priority:p0" in L or t["owner"] in judges):
            why = "利用枠の使いが速い：本線と確かめだけ"
        elif len(checks) >= cfg["checks"] and t["weight"].startswith(CHECKING) and not t["gap"] and t["owner"] not in judges:
            why = f"確かめ待ちが {len(checks)} 件（{cfg['checks']} 件以上）：確かめを増やす票を始めない"
        elif "wait:fable" in L and not (state.get("usage") or {}).get("fable"):
            why = "Fable 待ちで、残りが不明（ユーザーの数を --fable で渡す）"
        elif t["model"] == "fable" and use.get("fable_gap_only") and not t["gap"]:
            why = "Fable の残りが少ない：証明の欠けだけ"
        if "status:blocked" in L and why is None:
            notes.append("札は blocked だが、開いた依存は無い")
        if "wait:fable" in L and t["model"] != "fable":
            t["model"] = "fable"
        (held.append((t, why)) if why else can.append((t, notes)))
    rank = {f"priority:p{i}": i for i in range(3)}
    # 書き手を確かめられない票は後ろ：先に資源の枠を取って、信じる票を押し出さない
    can.sort(key=lambda x: (not x[0]["trusted"], not (x[0]["problem"] or x[0]["safety"]), min([rank[n] for n in x[0]["labels"] if n in rank] or [3]),
                            -waiting(x[0]["id"]), sum(1 for d, soft in x[0]["deps"] if soft and d in open_), x[0]["hours"] or 1e9, x[0]["id"]))
    start, short = [], set()
    for t, notes in can:
        fam, lack = t["model"] or "opus", []
        if not t["model"]:
            notes.append("モデルが書いていない（Opus と数えた）")
        if free[fam] <= 0:
            lack.append(f"{fam.capitalize()} の副の空き")
        big = bool(t["core"]) and t["core"] >= cfg["heavy_core"]
        if t["core"] and led and led.get("paused"):
            lack.append(f"計算の台帳が止まっている（{led['paused']} から）")
        if big and heavy >= cfg["heavy_runs"]:
            lack.append(f"重い計算の本数（{cfg['heavy_runs']} 本まで）")
        if t["core"] and core is not None and t["core"] * ratio > core:
            lack.append("今日のコア時間")
        if t["gb"] and gb is not None and t["gb"] > gb:
            lack.append("メモリの枠")
        uses = {f"{fam.capitalize()} の副の空き"} | ({"今日のコア時間"} if t["core"] else set()) | ({f"重い計算の本数（{cfg['heavy_runs']} 本まで）"} if big else set()) | ({"メモリの枠"} if t["gb"] else set())
        if lack:
            held.append((t, "資源が足りない：" + "・".join(lack)))
            short |= set(lack)
        elif uses & short:
            held.append((t, "上の票が待っている資源を使う：" + "・".join(sorted(uses & short))))
        else:
            free[fam] -= 1
            heavy += big
            core = core - t["core"] * ratio if core is not None and t["core"] else core
            gb = gb - t["gb"] if gb is not None and t["gb"] else gb
            start.append((t, notes))
    note = idle(state, use, free, core, gb, start)
    if led:
        note.append(f"重い計算（見積もり {cfg['heavy_core']:g} コア時間以上）：{heavy} 本（上限 {cfg['heavy_runs']} 本。始める票の分を含む）")
    return dict(start=start, held=held, idle=note, checks=checks)


def idle(state: dict, use: dict, free: dict, core, gb, start) -> list[str]:
    """空いている資源と、その訳。"""
    out = list(use["why"])
    out.append("副の空き：" + "・".join(f"{k.capitalize()} {max(v, 0)}（上限 {use['cap'].get(k, 0)}）" for k, v in free.items()))
    if any(v > 0 for v in free.values()):
        out.append("副が空いている訳：" + ("始められる票が無い" if not start else "始められる票を全部入れても余る"))
    led, m = state.get("ledger"), state.get("machine")
    if led:
        if led.get("paused"):
            out.append(f"**計算の台帳は {led['paused']} から止まっている**（1 日の枠に届いた。次の日〔UTC〕に続きから）")
        out.append(f"計算の枠：今日 {led['used']:.0f} / {led['limit']:.0f} コア時間、メモリ {led['GB']:.0f} / {led.get('limit_GB') or 0:.0f} GB。"
                   f"新しく入れられるのは {max(core, 0):.0f} コア時間・{max(gb or 0, 0):.0f} GB")
    else:
        out.append("計算の枠：不明")
    if m:
        cores, mem = m["cores"] - m["busy"], m["mem"] - m["used"]
        out.append(f"計算機：{m['cores']} コア中 {m['busy']:.0f}、メモリ {m['mem']:.0f} GB 中 {m['used']:.0f} GB を使用")
        if led and cores >= m["cores"] / 2 and (core < 1 or (gb is not None and gb < mem / 4)):
            out.append(f"**計算を止めているのは、機械でなく枠の上限**：機械は {cores:.0f} コア・{mem:.0f} GB 空いているが、枠で入れられるのは "
                       f"{max(core, 0):.0f} コア時間・{max(gb or 0, 0):.0f} GB。上限はユーザーが決める（P 統括から 1 行）")
    else:
        out.append("計算機の空き：不明")
    return out


# ---------------------------------------------------------------- 読む

def helpers(home: str, now: float) -> list[dict]:
    """動いている副：終わりの印が無く、記録が 30 分以内に動いた物。名は出さず、系だけ。"""
    out = []
    for p in glob.glob(os.path.join(glob.escape(home), ".claude", "projects", "*", "*", "subagents", "*.meta.json")):
        try:
            if now - os.path.getmtime(p[:-len(".meta.json")] + ".jsonl") > 1800:
                continue
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            continue
        fam = next((k for k in FAMILIES if k in str(d.get("model") or "")), None)
        if fam and not d.get("finished"):
            out.append({"model": fam})
    return out


def machine() -> dict | None:
    try:
        with open("/proc/meminfo") as f:
            m = {ln.split(":")[0]: int(ln.split()[1]) / 2**20 for ln in f if ln.startswith("Mem")}
        return dict(cores=os.cpu_count(), busy=os.getloadavg()[0], mem=m["MemTotal"], used=m["MemTotal"] - m["MemAvailable"])
    except (OSError, KeyError, ValueError):
        return None


def collect(a: argparse.Namespace) -> dict:
    now = time.time()
    s: dict[str, Any] = dict(now=now, items={r: problems.gh(f"repos/{problems.OWNER}/{r}/issues?state=open&per_page=100") for r in REPOS},
                             helpers=helpers(os.path.expanduser("~"), now), machine=machine(), usage={}, ledger=None)
    if a.ledger:
        try:
            p = subprocess.run(shlex.split(a.ledger), capture_output=True, text=True, timeout=60)
            s["ledger"] = json.loads(p.stdout) if p.returncode == 0 else None
        except (OSError, ValueError, subprocess.TimeoutExpired):
            s["ledger"] = None
    if a.usage:
        try:
            with open(a.usage, encoding="utf-8") as f:
                s["usage"] = json.load(f)
        except (OSError, ValueError):
            pass
    if a.fable:
        left, _, at = a.fable.partition("@")
        s["usage"]["fable"] = dict(left=float(left), at=at or "日付なし")
    return s


def show(res: dict, team: _roles.Team, only: str, out) -> None:
    for r in only or team.current:
        print(f"## {team.title(r)}", file=out)
        mine = lambda xs: [x for x in xs if x[0]["owner"] == r]                       # noqa: E731
        for t, notes in mine(res["start"]):
            print(f"- 始める：{t['id']} {t['title']}" + (f"（{'・'.join(notes)}）" if notes else ""), file=out)
        if not mine(res["start"]):
            print("- 始められる票は無い", file=out)
        for t, why in mine(res["held"]):
            print(f"- 始めない：{t['id']} {t['title']}：{why}", file=out)
    lost = [x[0]["id"] for x in res["start"] + res["held"] if x[0]["owner"] not in tuple(team.current)]
    if lost and not only:
        print("## 担当が無いか、2 つ以上在る票（ラベルを直す）\n- " + "・".join(lost), file=out)
    print("## 空いている資源と理由\n" + "\n".join("- " + x for x in res["idle"] if x), file=out)


def plain(text: str, limit: int = 50) -> str:
    """会話の文脈に入れる 1 行：行の区切り・空白の並びは 1 つの空白に、制御と書式の字は消す。"""
    return "".join(c for c in " ".join((text or "").split()) if unicodedata.category(c)[0] != "C")[:limit]


def brief(state: dict, res: dict, team: _roles.Team, role: str) -> list[str]:
    """会話の始めに出す行（#306）：役に関わる「問題」を 3 行まで、始める票を 3 行まで。role が "" なら全役の分。
    関わる＝票の担当か、止める範囲が、その役の書いてよい場所（project.toml の write）に掛かる。
    題と範囲は、書き手が OWNER・MEMBER・COLLABORATOR の票の分だけ出す（公開のリポジトリで、誰の字でも会話に入るため）。"""
    found, hidden, unseen, trusted = [], set(), set(), set()
    write = [w.rstrip("/") for w in (team.rows[role].get("write") or [])] if role else []
    for repo, items in state["items"].items():
        for x in items:
            ok = x.get("author_association") in problems.TRUSTED
            if ok:
                trusted.add(f"{repo}#{x['number']}")
            names = {y["name"] if isinstance(y, dict) else y for y in x.get("labels") or []}
            if not names & {problems.LABEL, problems.LABEL + "：追跡"} or "pull_request" in x:
                continue
            try:
                rows = [v if isinstance(v, str) else f"#{v}" for _, v in problems.scope(x.get("body") or "", repo)]
                area = "・".join(rows[:2]) + (" ほか" if len(rows) > 2 else "") if rows else "無し"
            except problems.Unreadable:
                rows, area = ["読めない"], "読めない（どの PR も止まる）"
            near = not role or rows == ["読めない"] or ticket(repo, x, team)["owner"] == role or any(problems.covers(w, v) or problems.covers(v, w) for w in write for v in rows)
            if not near:
                continue
            if not ok:
                unseen.add(f"{repo}#{x['number']}")
                continue
            stops = problems.LABEL in names and bool(rows)
            kind = "追跡中" if problems.LABEL not in names else "止めている" if stops else "開いている"
            found.append((not stops, f"- 問題（{kind}）：{repo}#{x['number']} {plain(x.get('title'))}｜範囲 {plain(area, 120)}"))
    out = [line for _, line in sorted(found, key=lambda f: f[0])[:3]]          # 止めている票が先
    if len(found) > 3:
        out.append(f"- 問題はほかに {len(found) - 3} 件")
    if not found:                                    # 隠した物が在る時は「無い」と言わない（門は PR を止め得る）
        out.append(f"- 関わる「問題」の票は、書き手が確かめられない物が {len(unseen)} 件（題は出さない。門は PR を止め得る）" if unseen
                   else "- 関わる「問題」の票は無い")
    if role == "p":
        out += spare(state, res, team)          # 始めの表示は 10 行で切れる（session_start.board）：始める票より前に置く
    start = [x for x in res["start"] if not role or x[0]["owner"] == role]
    hidden |= unseen | {t["id"] for t, _ in start if t["id"] not in trusted}
    mine = [x for x in start if x[0]["id"] in trusted]
    out += [f"- 始める：{t['id']} {plain(t['title'])}" + (f"（{'・'.join(notes)}）" if notes else "") for t, notes in mine[:3]]
    out.append("- 台帳と利用枠は見ていない（始める前に plan.py）" if mine else "- 始められる票は無い（訳は plan.py）")
    if hidden:
        out.append(f"- 書き手が確かめられない票 {len(hidden)} 件は、ここに出さない")
    return out


def spare(state: dict, res: dict, team: _roles.Team) -> list[str]:
    """P 統括の始めの表示の 2 行（harness#315）：票の上で手の空いた役と、担当の無い始められる票。役の字と番号だけ。
    手が空く＝その役の開いた票に status:doing が無く、始める票も無い（会話が動いているかは見ない）。"""
    rows = [(x, ticket(repo, x, team)) for repo, items in state["items"].items() for x in items]
    open_ = {t["id"] for _, t in rows}
    busy = {t["owner"] for _, t in rows if "status:doing" in t["labels"]} | {t["owner"] for t, _ in res["start"]}
    empty = [r for r in team.current if r != "p" and r not in busy]
    stay = {"type:epic", "status:doing", "status:review", "status:decision", "status:backlog", "needs-user"}
    free = [t["id"] for _, t in rows
            if t["trusted"] and not t["pr"] and not any(n.startswith("owner:") or n in stay for n in t["labels"])
            and t["dep_known"] and t["end"] and not any(d in open_ and not soft for d, soft in t["deps"])]
    more = f" ほか {len(free) - 3} 件" if len(free) > 3 else ""
    return [f"- 票の上で手の空いた役：{'・'.join(empty) or '無し'}（始める票も進行中の票も無い）",
            f"- 担当の無い始められる票：{'・'.join(free[:3]) or '無し'}{more}"]


def ready(state: dict, res: dict) -> list[dict]:
    """今すぐ始められる票（促しの hook が読む。#315）：始める票のうち、書き手が OWNER・MEMBER・COLLABORATOR で、
    確かめ待ち（needs:*）とユーザー待ち（needs-user）の札が無い物。出すのは役の字・番号・計算が要るかだけ。"""
    trusted = {f"{repo}#{x['number']}" for repo, items in state["items"].items() for x in items if x.get("author_association") in problems.TRUSTED}
    return [{"owner": t["owner"], "id": t["id"], "compute": bool(t["core"])} for t, _ in res["start"]
            if t["owner"] and t["id"] in trusted and not any(n == "needs-user" or n.startswith("needs:") for n in t["labels"])]


def main(argv: list[str] | None = None, out=sys.stdout) -> int:
    ap = argparse.ArgumentParser(prog="plan.py")
    ap.add_argument("--ledger", help="計算の台帳の show を出す命令（読むだけの物）")
    ap.add_argument("--usage", help="usage_now.py の出力のファイル")
    ap.add_argument("--fable", help="ユーザーが伝えた Fable の残り（例 35@2026-12-27）")
    ap.add_argument("--state", help="前の時点の記録（JSON）")
    ap.add_argument("--profile", default=_roles.PROFILE)
    ap.add_argument("--role", default="")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--ready", action="store_true", help="今すぐ始められる票の役と番号だけ（JSON）")
    ap.add_argument("--brief", action="store_true", help="会話の始めの短い行だけ（問題 3・始める票 3）")
    a = ap.parse_args(argv)
    try:
        team = _roles.load(a.profile, env=False)
        with open(a.profile, "rb") as f:
            cfg = tomllib.load(f)["plan"]
        if a.state:
            with open(a.state, encoding="utf-8") as f:
                state = json.load(f)
        else:
            state = collect(a)
        res = plan(state, team, cfg)
        if a.brief and a.role.lower() not in tuple(team.current):
            a.role = ""                                            # 始めの表示は、役の字が違えば全役の分
        if a.role and a.role.lower() not in tuple(team.current):
            raise ValueError(f"役の字は {team.words(team.current)}")
        if a.brief:
            print("\n".join(brief(state, res, team, a.role.lower())), file=out)
            return 0
    except (OSError, ValueError, KeyError, problems.Unreadable) as e:
        print(f"=== PLAN STOP：読めない（{type(e).__name__}：{e}）。始める票が無い、とは読まない ===", file=out)
        return 2
    if a.ready:
        print(json.dumps(ready(state, res)), file=out)
        return 0
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1), file=out)
    else:
        print(f"# 並べ方（{_dt.datetime.fromtimestamp(state['now'], _dt.timezone.utc):%Y-%m-%dT%H:%MZ}。読むだけ）", file=out)
        show(res, team, a.role.lower(), out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
