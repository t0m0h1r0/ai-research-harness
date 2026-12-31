#!/usr/bin/env python3
"""ラベルを project.toml から作る道具と、開いている票のラベルの点検（#294 の B 8094982912、ユーザーの指示の 1・3・5）。

    python3 -I tools/ops/labels.py make [--profile <project.toml>]            # 要るラベルと、まだ無い物を並べる（書かない）
    python3 -I tools/ops/labels.py make --apply [--profile …]                  # 無い物だけを作る
    python3 -I tools/ops/labels.py check [--moved <移した役の字>] [--profile …]  # 開いている Issue・PR の点検（読むだけ。在れば終了 1）

make：`[roles.*]` の今の役ごとに `owner:<ID>`・`needs:<ID>`、ほかに EXTRA。対象は `[repositories.*]` の全部。**在るラベルは、
名・色・説明のどれも替えない・消さない**（説明が違えば知らせるだけ）。作った後に読み直して、在る事を確かめる。
check：担当（owner:）が無い／2 つ以上在る／どの役でもない字の owner:・needs:／前の役の owner:・needs: が残る。--moved は、役を 1 つずつ
移す間に使う：前の役のラベルは、引き継いだ役が全部移した物だけを数える。省けば全部。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tomllib
from typing import Any, Callable

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import roles as _roles  # noqa: E402

EXTRA = {"wait:fable": ("8b5cf6", "Fable 待ちの票"),
         "fix": ("d93f0b", "直し待ち（要修正の判定の後）。status:ready のまま足す")}
KIND = re.compile(r"(owner|needs):(.*)")


class Stop(Exception):
    pass


def gh(run: Callable[..., Any], *args: str) -> Any:
    try:
        p = run(["gh", "api", *args], capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Stop(f"gh を呼べない（{type(e).__name__}）") from None
    if p.returncode != 0:
        raise Stop(f"gh api の失敗（{args[-1] if args[0] != '-X' else args[2]}、終了 {p.returncode}）")
    try:
        return json.loads(p.stdout or "null")
    except ValueError:
        raise Stop("gh の答えが読めない") from None


def wanted(team: _roles.Team) -> dict[str, tuple[str, str]]:
    """要るラベル：名 → (色, 説明)。"""
    out = {}
    for r in team.current:
        out[f"owner:{r}"] = ("1d76db", f"担当：{team.title(r)}")
        out[f"needs:{r}"] = ("f9d0c4", f"確かめ・判断の依頼：{team.title(r)}")
    return {**out, **EXTRA}


def make(team: _roles.Team, repos: list[str], apply: bool, run, out) -> int:
    left = 0
    for repo in repos:
        def have() -> dict[str, dict]:
            return {x["name"]: x for x in gh(run, "--paginate", f"repos/{repo}/labels?per_page=100")}
        now, want = have(), wanted(team)
        for name, (color, text) in want.items():
            if name in now:
                same = (now[name].get("description") or "") == text
                print(f"{repo}\t{name}\t在る" + ("" if same else f"（説明が違う：{now[name].get('description')}。替えない）"), file=out)
            elif apply:
                gh(run, "-X", "POST", f"repos/{repo}/labels", "-f", f"name={name}", "-f", f"color={color}", "-f", f"description={text}")
                print(f"{repo}\t{name}\t作った", file=out)
            else:
                print(f"{repo}\t{name}\t無い（作る：{text}）", file=out)
        left += len(set(want) - set(have() if apply else now))
    print(f"== 要るラベルで、まだ無い物：{left}", file=out)
    return 1 if apply and left else 0


def faults(team: _roles.Team, names: list[str], moved: str) -> list[str]:
    owners = [n for n in names if n.startswith("owner:")]
    out = ["担当が無い"] if not owners else [f"担当が {len(owners)} つ（{'・'.join(owners)}）"] if len(owners) > 1 else []
    for n in names:
        m = KIND.fullmatch(n)
        if not m or m.group(2) in tuple(team.current):
            continue
        if m.group(2) not in tuple(team.past):
            out.append(f"どの役でもないラベル（{n}）")
        elif not set(team.heirs(m.group(2))[1:]) - set(moved):
            out.append(f"前の役のラベル（{n}）")
    return out


def check(team: _roles.Team, repos: list[str], moved: str, run, out) -> int:
    bad = total = 0
    for repo in repos:
        items = gh(run, "--paginate", f"repos/{repo}/issues?state=open&per_page=100")
        total += len(items)
        for it in sorted(items, key=lambda x: x["number"]):
            why = faults(team, [x["name"] for x in it.get("labels") or []], moved)
            if why:
                bad += 1
                print(f"{repo}#{it['number']}{'（PR）' if 'pull_request' in it else ''}\t{'；'.join(why)}", file=out)
    print(f"== 開いている {total} 件のうち、直す物 {bad}（移した役：{'・'.join(moved.upper()) or '無し'}）", file=out)
    return 1 if bad else 0


def main(argv: list[str] | None = None, run: Callable[..., Any] = subprocess.run, out=sys.stdout) -> int:
    ap = argparse.ArgumentParser(prog="labels.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("make", "check"):
        s = sub.add_parser(name)
        s.add_argument("--profile", default=_roles.PROFILE)
        if name == "make":
            s.add_argument("--apply", action="store_true")
        else:
            s.add_argument("--moved", help="もう移した役の字（例 kv）。省けば全部")
    a = ap.parse_args(argv)
    try:
        team = _roles.load(a.profile, env=False)
        with open(a.profile, "rb") as f:
            urls = [r["url"] for r in tomllib.load(f)["repositories"].values()]
        repos = [re.sub(r"^https://github\.com/|(\.git)?$", "", u) for u in urls]
        if a.cmd == "make":
            return make(team, repos, a.apply, run, out)
        moved = team.current if a.moved is None else a.moved.replace(",", "").lower()
        if set(moved) - set(team.current):
            raise Stop(f"--moved は {team.words(team.current)} の字")
        return check(team, repos, moved, run, out)
    except (Stop, OSError, ValueError, KeyError) as e:
        print(f"=== LABELS STOP：{e if isinstance(e, Stop) else type(e).__name__ + '：' + str(e)} ===", file=out)
        return 2


if __name__ == "__main__":
    sys.exit(main())
