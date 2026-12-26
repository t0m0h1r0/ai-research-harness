#!/usr/bin/env python3
"""新しい体制の親の場所（`.arh-team` の印が在る場所。team.py が作る）の会話だけで働く PreToolUse の hook（#294 の【10】・8093127252 の G の②④）。
登録は、その場所の `.claude/settings.json`（ほかの場所で起こした会話には掛からない）。命令の引数で場所を渡すので、会話がほかの
場所へ cd しても外れない。どの道具の前にも照らし、違えば拒む：
  1. 親の場所の CLAUDE.md が、体制の正本の版（profiles の CLAUDE.md）と違う・無い。
  2. 動いているモデルの版が、project.toml の固定と違う。モデルは、入力の `model`（新しい版の Claude Code）か、会話の記録の最後の応答で
     読む。opus・sonnet・fable の系の物は [subagents].models の版だけ。役の場所（session-<ID>）では、主はその役の model だけ。
     まだ応答の記録が無い時は、次の道具の前に照らす。ほかの系（検索の取り次ぎなど、固定の無い物）には何もしない。
  3. 副が副を起こす。副を、モデルの名の引数で起こす（名では版が決まらない。副の定義 opus・sonnet・fable を使う）。
project.toml が読めない時も拒む（照らせないまま流さない）。直すのは人：`team.py fix`（拒む文に出る）。
限り：この hook の登録を消せば働かない（team.py check で見える）。会話の記録は少し遅れて書かれるので、替わった直後の 1 回は通り得る。
"""

from __future__ import annotations

import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import roles as _roles  # noqa: E402

TAIL = 1 << 20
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
    return last_model(path) if path else ""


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
        role = "" if p.get("agent_id") else _roles.role_in(cwd, place)
        why = why_model(model_of(p), team, role if role in tuple(team.current) else "")
        if why:
            return deny(f"{why}。仕事を続けず、この事だけをユーザーに 1 行で知らせる（モデルを選び直すのは人）。")
    except Exception as e:                                       # noqa: BLE001
        return deny(f"体制の正本（project.toml）を照らせない（{type(e).__name__}）。{fix}")
    if p.get("tool_name") in ("Agent", "Task"):
        if p.get("agent_id"):
            return deny("副は副を起こさない。要る仕事を、主に返す。")
        if (p.get("tool_input") or {}).get("model"):
            return deny("モデルの名の引数では版が決まらない。引数を外し、副の定義（subagent_type に opus・sonnet・fable）で起こす。")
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
