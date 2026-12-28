#!/usr/bin/env python3
"""新しい体制の親の場所（`.arh-team` の印が在る場所。team.py が作る）の会話だけで働く PreToolUse の hook（#294 の【10】・8093127252 の G の②④）。
登録は、その場所の `.claude/settings.json`（ほかの場所で起こした会話には掛からない）。命令の引数で場所を渡すので、会話がほかの
場所へ cd しても外れない。どの道具の前にも照らし、違えば拒む：
  1. 親の場所の CLAUDE.md が、体制の正本の版（profiles の CLAUDE.md）と違う・無い。
  2. 動いているモデルの版が、project.toml の固定と違う。モデルは、入力の `model`（新しい版の Claude Code）か、会話の記録の最後の応答で
     読む。opus・sonnet・fable の系の物は [subagents].models の版だけ。役の場所（session-<ID>）では、主はその役の model だけ。
     #332：会話の題の頭（【V …】）の役でも、場所に依らず主の model と深さを照らす。題の役と場所の役が違う時は、両方を照らす
     （片方でも違えば拒む。今まで拒んだ形を通さないため）。題が読めなければ、場所の役だけ。
     始めの 1 回は、応答の記録が書かれるのを少し（2 秒まで）待つ。それでも無ければ、次の道具の前に照らす。ほかの系（検索の取り次ぎなど、固定の無い物）には何もしない。
  3. 主の深さが、project.toml の役の effort と違う（入力の `effort.level` で読む）。副の深さが、
     [subagents].efforts と違う（決まっている系だけ）。
  4. 副が副を起こす。副を、モデルの名か深さの引数で起こす（名では版が決まらず、深さは定義より引数が勝つ。副の定義 opus・sonnet・fable を使う）。
project.toml が読めない時も拒む（照らせないまま流さない）。直すのは人：`team.py fix`（拒む文に出る）。
限り：この hook の登録を消せば働かない（team.py check で見える）。会話の途中でモデルが替わった直後の 1 回は、記録が前の版のままで
通り得る。親の場所でなく、その下の場所で起こした会話には、設定が読まれず掛からない。
"""

from __future__ import annotations

import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import roles as _roles  # noqa: E402
import session_start  # noqa: E402

TAIL = 1 << 20
TITLE_CHUNK, TITLE_MAX = 1 << 20, 16 << 20          # 記録の末から題を探す、1 回の読みと上限（バイト）
WAIT = 20                      # 0.1 秒ずつ
FAMILY = re.compile(r"claude-(opus|sonnet|fable)-")


def last_model(path: str) -> str:
    """会話の記録の、最後の応答のモデル。読めない・まだ無い時は ""。"""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - TAIL))
            lines = f.read().split(b"\n")
    except OSError:
        return ""
    for ln in reversed(lines):
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        m = d.get("message") if isinstance(d, dict) and d.get("type") == "assistant" else None
        if isinstance(m, dict) and str(m.get("model") or "").startswith("claude-"):
            return m["model"]
    return ""


def model_of(p: dict) -> str:
    if isinstance(p.get("model"), str) and p["model"]:
        return p["model"]
    path = str(p.get("transcript_path") or "")
    if p.get("agent_id"):
        path = os.path.join(path[:-len(".jsonl")] if path.endswith(".jsonl") else path, "subagents", f"agent-{p['agent_id']}.jsonl")
    for _ in range(WAIT if path else 0):                          # 始めの 1 回：応答の記録が書かれるのを少しだけ待つ
        got = last_model(path)
        if got:
            return got
        time.sleep(0.1)
    return ""


def transcript_title(path: str) -> str:
    """会話の記録の、最後の題（型が custom-title・agent-name の行）。読めない・無い時は ""。本文の中の同じ字は読まない。"""
    try:
        with open(path, "rb") as f:
            end = pos = f.seek(0, os.SEEK_END)
            rest = b""
            while pos > 0 and end - pos < TITLE_MAX:
                n = min(TITLE_CHUNK, pos)
                pos -= n
                f.seek(pos)
                lines = (f.read(n) + rest).split(b"\n")
                rest = lines.pop(0) if pos > 0 else b""          # 先頭の切れた行は、次の読みにつなぐ
                for ln in reversed(lines):
                    if b'"custom-title"' not in ln and b'"agent-name"' not in ln:
                        continue
                    try:
                        d = json.loads(ln)
                    except ValueError:
                        continue
                    if isinstance(d, dict) and d.get("type") in ("custom-title", "agent-name"):
                        return str(d.get("customTitle") or d.get("agentName") or "")
    except (OSError, ValueError):
        pass
    return ""


def talk_of(path: str, team: _roles.Team) -> str:
    """会話の記録の題の頭の、今の役の ID。読めなければ ""。"""
    r = session_start.title_role(transcript_title(path)) if path else ""
    return r if r in tuple(team.current) else ""


def why_model(got: str, team: _roles.Team, role: str) -> str:
    """固定と違えば理由。role は、主の役（分からない時・副の時は ""）。"""
    got = re.sub(r"\[[^\]]*\]$", "", got)                       # 末の [1m] などは版でない
    fam = FAMILY.match(got)
    if not fam:
        return ""
    want = team.models.get(fam.group(1), "")
    if got != want:
        return f"動いているモデルが {got}、固定は {want or 'この系は使わない'}"
    if role and got != team.rows[role].get("model"):
        return f"【{team.title(role)}】の主のモデルが {got}、固定は {team.rows[role].get('model')}"
    return ""


def why_effort(p: dict, model: str, team: _roles.Team, role: str) -> str:
    """深さが固定と違えば理由。主：project.toml の役の effort（役が分からない時は、そのモデルを使う役のどれか）。
    副：[subagents].efforts の、そのモデルの系の値（決まっている系だけ）。
    深さが入力に無い時（深さの無いモデルなど）は何もしない。"""
    got = (p.get("effort") or {}).get("level") if isinstance(p.get("effort"), dict) else None
    if p.get("agent_id"):
        fam = FAMILY.match(model)
        want = {team.efforts[fam.group(1)]} if fam and fam.group(1) in team.efforts else set()
    else:
        ids = role or "".join(r for r in team.current if team.rows[r].get("model") == re.sub(r"\[[^\]]*\]$", "", model))
        want = {str(team.rows[r].get("effort")) for r in ids}
    if not got or not want or got in want:
        return ""
    who = f"【{team.title(role)}】の" if role else ""
    return f"{who}{'副' if p.get('agent_id') else '主'}の深さが {got}、固定は {'か '.join(sorted(want))}"


def decide(p: object, place: str) -> dict | None:
    """place は、登録の命令が渡す親の場所（会話がほかの場所へ移っても、照らしは外れない）。"""
    p = p if isinstance(p, dict) else {}
    cwd = p["cwd"] if isinstance(p.get("cwd"), str) else place
    fix = f"仕事を続けず、この事だけをユーザーに 1 行で知らせる。直すのは人：python3 -I {os.path.dirname(HERE)}/team.py fix {place}"
    try:
        team = _roles.load(env=False)
        want = _roles.read(os.path.join(team.place, "CLAUDE.md"))
        if want is None or _roles.read(os.path.join(place, "CLAUDE.md")) != want:
            return deny(f"親の場所の CLAUDE.md が、体制の正本の版と違う（どちらかが無い時も）。{fix}")
        role, model = "" if p.get("agent_id") else _roles.role_in(cwd, place), model_of(p)
        role = role if role in tuple(team.current) else ""
        talk = "" if p.get("agent_id") else talk_of(str(p.get("transcript_path") or ""), team)
        why = ""
        if talk and talk != role:                                # 会話の役で照らす（先に見て、拒む文に会話の役を出す）
            why = why_model(model, team, talk) or why_effort(p, model, team, talk)
        why = why or why_model(model, team, role) or why_effort(p, model, team, role)       # 場所の役の照らしは、そのまま
        if why:
            return deny(f"{why}。仕事を続けず、この事だけをユーザーに 1 行で知らせる（モデルと深さを選び直すのは人）。")
    except Exception as e:                                       # noqa: BLE001
        return deny(f"体制の正本（project.toml）を照らせない（{type(e).__name__}）。{fix}")
    if p.get("tool_name") in ("Agent", "Task"):
        if p.get("agent_id"):
            return deny("副は副を起こさない。要る仕事を、主に返す。")
        if {"model", "effort"} & {k for k, v in (p.get("tool_input") or {}).items() if v}:
            return deny("モデルの名の引数では版が決まらず、深さの引数は固定を外す。引数を外し、副の定義（subagent_type に opus・sonnet・fable）で起こす。")
    return None


def deny(why: str) -> dict:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "止めた（体制の照らし）：" + why}}


def main() -> int:
    try:
        p = json.load(sys.stdin)
    except ValueError:
        p = None                                                 # 入力が読めなくても、決まりの写しとモデルの固定は照らす
    out = decide(p, os.path.abspath(sys.argv[1]))
    if out:
        print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
