#!/usr/bin/env python3
"""新しい体制の親の場所を、体制の正本（profiles/basilisk-cupy/）から作る・照らす（#294）。中身は手で書かない。

    python3 -I tools/ops/team.py build <場所> --host-file <ホストの注意のファイル> [--clones] [--dry-run]
    python3 -I tools/ops/team.py check <場所>          # 写しが版と同じか（読むだけ。違えば終了 1）
    python3 -I tools/ops/team.py fix <場所>            # 違う写しだけを、版の物に戻す（人が流す）
    python3 -I tools/ops/team.py hook                  # 始めの hook の写し（/opt/arh-hooks）を、この道具の版に替える（人が流す）
    python3 -I tools/ops/team.py off <場所>            # 戻す：場所を <場所>.off-N に退け、始めの hook を前の物に戻す（人が流す）
    python3 -I tools/ops/team.py models <場所>         # 会話と副の、実際に動いたモデルの版と深さ（読むだけ。版が固定と違えば終了 1）。
                                                       # 主の会話は、最後の始めの表示の版も読む（写しと違えば「読み直しが要る」。#328）
    python3 -I tools/ops/team.py line <場所>           # 始めの表示の 1 行：動いている版と、pin・場所の写し・hook の写しのずれ（読むだけ。網なし）

置く物：`.arh-team`（印）・`CLAUDE.md`（版の写し）・`HOST.md`（ホストに固有の注意。公開しない。版に無い）・`.claude/settings.json`
（この場所の会話だけ：自動の記憶を切る・主のモデルごとの始めの深さ・照らしの hook。
深さは、深さの無い副にも効くので、副の深さが全部決まっている時だけ書く）・`.claude/agents/*.md`（副の定義。モデルは番号で固定）・
`session-<ID>/handover/`。--clones で、役ごとのクローンと push の前の門（restore.py と同じ作り）。
今までの作業の場所の中には作らない（上の階の古い CLAUDE.md も読み込まれるため）。既に在る物は上書きしない。
作る途中の名は <場所>.half で、クローンまで全部そろった時だけ <場所> になる。途中で止まれば、もう 1 度 build を流す。
"""

from __future__ import annotations

import argparse
import collections
import glob
import json
import os
import re
import shlex
import subprocess
import sys
from typing import Any, Callable

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "hooks"))
import roles as _roles  # noqa: E402
import team_gate  # noqa: E402

PROFILE_NAME = "basilisk-cupy"
AGENT = """---
name: {name}
description: 票 1 つ・問い 1 つの仕事をする副（{model} に固定）。渡す物は、票の番号と、読ませるファイルの版だけ。
model: {model}
disallowedTools: mcp__*, Skill
{effort}---
あなたは副。渡された票と、票が名指す物だけを読む。問い 1 つに答えたら終わる。
- 作業の親の場所の CLAUDE.md を守る。副を起こさない。Issue・PR に投稿しない。
- 結果は、渡された枝のファイルに書き、途中も早めに commit する。頭に `副：`・`枝：`・`先に見た物：` の 3 行（値は同じ行に）。続けて、読んだ版、結論、自分で確かめた所と読んだだけの所、台本と命令、言えない事。
- 2 回失敗したら、続けずに主へ返す。
"""


HOOK_COPIES = ("session_start.py", "no_wait.py")          # /opt/arh-hooks に置く物（restore.HOOKS と同じ）
VERSION_RE = re.compile(rb'^__version__\s*=\s*"([^"\n]+)"', re.M)
SEEN_RE = re.compile(r"【版】規則と道具 v[^（\n]*（([0-9a-f]{7,40})）")        # 始めの表示の 1 行（line が出す）


class Stop(Exception):
    pass


def files(team: _roles.Team, place: str) -> dict[str, bytes]:
    """版と場所から決まる写し（場所からの相対 → 中身）。"""
    rules = _roles.read(os.path.join(team.place, "CLAUDE.md"))
    if rules is None:
        raise Stop("版に CLAUDE.md が無い（体制の文書がまだ main に無い）")
    gate, start = os.path.join(HERE, "hooks", "team_gate.py"), os.path.join(HERE, "hooks", "session_start.py")
    nudge = os.path.join(HERE, "hooks", "nudge_check.py")           # 場所の .arh-nudge が無ければ、何もしない
    deep = {m: {"effortLevel": e} for m, e in team.main_efforts().items()}
    settings = {"autoMemoryEnabled": False, **({"modelSettings": deep} if deep else {}),
                "hooks": {"SessionStart": [{"matcher": "resume", "hooks": [                      # 利用者の設定の hook は「再開」で働かない
                    {"type": "command", "command": f"python3 -I {shlex.quote(start)}", "timeout": 10}]}],
                          "Stop": [{"hooks": [{"type": "command", "command": f"python3 -I {shlex.quote(nudge)}", "timeout": 25}]}],
                          "PreToolUse": [{"matcher": "*", "hooks": [
                    {"type": "command", "command": f"python3 -I {shlex.quote(gate)} {shlex.quote(place)}", "timeout": 10, "onFailure": "block"}]}]}}
    out = {_roles.MARK: (PROFILE_NAME + "\n").encode(), "CLAUDE.md": rules,
           ".claude/settings.json": (json.dumps(settings, ensure_ascii=False, indent=2) + "\n").encode()}
    for name, model in team.models.items():
        out[f".claude/agents/{name}.md"] = AGENT.format(name=name, model=model, effort=f"effort: {team.efforts[name]}\n" if name in team.efforts else "").encode()
    return out


def state(place: str, team: _roles.Team) -> list[tuple[str, str]]:
    """(写し, 同じ・違う・無い)。HOST.md は在る事だけ。版に無い副の定義は「余り」。"""
    want, out = files(team, place), []
    for rel, data in want.items():
        p = os.path.join(place, rel)
        got = None if os.path.islink(p) else _roles.read(p)
        out.append((rel, "無い" if got is None else "同じ" if got == data else "違う"))
    out.append(("HOST.md", "在る" if _roles.read(os.path.join(place, "HOST.md")) else "無い"))
    for p in sorted(glob.glob(os.path.join(glob.escape(place), ".claude", "agents", "*"))) + [os.path.join(place, ".claude", "settings.local.json")]:
        rel = os.path.relpath(p, place)
        if rel not in want and os.path.lexists(p):
            out.append((rel, "余り（版に無い）"))
    return out


def outside_agents(path: str) -> str:
    """控え（.before-番号）と書きかけ（.arh-new）の名の元。副の定義の分は .claude に置く（agents の中に残ると、版に無い物に数える。#330）。"""
    d = os.path.dirname(path)
    if os.path.basename(d) == "agents" and os.path.basename(os.path.dirname(d)) == ".claude":
        return os.path.join(os.path.dirname(d), os.path.basename(path))
    return path


def put(path: str, data: bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = outside_agents(path) + ".arh-new"
    with open(tmp, "xb") as f:
        f.write(data)
    os.replace(tmp, path)


def build(a: argparse.Namespace, team: _roles.Team, run: Callable[..., Any], out) -> int:
    place = a.place
    if os.path.lexists(place):
        raise Stop(f"{place} が既に在る（上書きしない。写しの直しは fix）")
    d = os.path.dirname(place)
    while d != os.path.dirname(d):
        if any(os.path.lexists(os.path.join(d, x)) for x in ("CLAUDE.md", _roles.MARK, ".git")):
            raise Stop(f"上の場所 {d} に、CLAUDE.md か印かリポジトリが在る（一緒に読み込まれる）。ほかの場所に作る")
        d = os.path.dirname(d)
    host = _roles.read(a.host_file)
    if not host or not host.strip():
        raise Stop("ホストの注意のファイル（--host-file）が読めないか、空")
    want = files(team, place)
    names = [*want, "HOST.md", *(f"session-{r}/handover/" for r in team.current)]
    if a.dry_run:
        print("\n".join(f"== 作る：{os.path.join(place, n)}" for n in names), file=out)
    half = place + ".half"                                       # 全部そろってから、名を替えて置く（途中で落ちた物を、できた物と読ませない）
    if not a.dry_run:
        if os.path.lexists(half):
            n = 1
            while os.path.lexists(f"{half}-{n}"):
                n += 1
            os.rename(half, f"{half}-{n}")
            print(f"== 前に途中で止まった物を退けた：{half}-{n}（消していない）", file=out)
        os.mkdir(half, 0o700)
        for rel, data in {**want, "HOST.md": host}.items():
            put(os.path.join(half, rel), data)
        for r in team.current:
            os.makedirs(os.path.join(half, f"session-{r}", "handover"), mode=0o700)
    if a.clones:
        import restore
        try:
            for ln in restore.workplaces(run, half, team.current, True, False, a.dry_run, a.opt):
                print("== " + ln.replace(half, place), file=out)
        except restore.Stop as e:
            raise Stop(str(e)) from None
    if not a.dry_run:
        os.rename(half, place)
        print(f"== 作った：{place}（写し {len(want)}、HOST.md、役の場所 {len(team.current)}{'、クローンつき' if a.clones else ''}）", file=out)
    return 0


def check(a: argparse.Namespace, team: _roles.Team, run, out) -> int:
    rows = state(a.place, team)
    print("\n".join(f"{s}\t{rel}" for rel, s in rows), file=out)
    bad = [rel for rel, s in rows if s not in ("同じ", "在る")]
    print(f"== {'版と同じ' if not bad else '違う：' + '・'.join(bad)}", file=out)
    return 1 if bad else 0


def fix(a: argparse.Namespace, team: _roles.Team, run, out) -> int:
    if _roles.place_of(a.place) != a.place and not os.path.isfile(os.path.join(a.place, "HOST.md")):
        raise Stop(f"{a.place} は、team.py が作った場所でない")
    want = files(team, a.place)
    for rel, s in state(a.place, team):
        if rel in want and s != "同じ":
            p = os.path.join(a.place, rel)
            if os.path.lexists(outside_agents(p) + ".arh-new"):        # 控えへ退ける前に止める（退けてから書けないと、写しが無くなる）
                raise Stop(f"前の回の書きかけが在る（人が見る）：{outside_agents(p)}.arh-new")
            if os.path.lexists(p):
                n, old = 1, outside_agents(p)
                while os.path.lexists(f"{old}.before-{n}"):
                    n += 1
                os.rename(p, f"{old}.before-{n}")
                print(f"== 前の物を残した：{old}.before-{n}", file=out)
            put(p, want[rel])
            print(f"== 版に戻した：{p}", file=out)
        elif rel not in want and s != "在る":
            print(f"== 手を付けていない（人が見る）：{rel}（{s}）", file=out)
    return check(a, team, run, out)


def hook(a: argparse.Namespace, team: _roles.Team, run, out) -> int:
    """始めの hook（利用者の設定に登録済み。全部の会話に効く）の写しを、この道具の版に替える。前の物は .before-team で 1 つ残す。"""
    dst, src = os.path.join(a.opt, "arh-hooks", "session_start.py"), _roles.read(os.path.join(HERE, "hooks", "session_start.py"))
    now = None if os.path.islink(dst) else _roles.read(dst)
    if now is None or not src:
        raise Stop(f"始めの hook の写し（{dst}）が読めない（何も替えていない）")
    if now == src:
        print("== 始めの hook は、既にこの版（何も替えていない）", file=out)
        return 0
    if os.path.lexists(dst + ".before-team"):
        raise Stop(f"{dst}.before-team が既に在り、今の写しがこの版でもない（人が見る。何も替えていない）")
    put(dst + ".before-team", now)
    put(dst, src)
    if _roles.read(dst) != src:
        raise Stop(f"{dst} が、書いた物と違う（前の物は .before-team）")
    print(f"== 始めの hook を替えた：{dst}（前の物は .before-team）", file=out)
    return 0


def off(a: argparse.Namespace, team: _roles.Team, run, out, proc: str = "/proc") -> int:
    """場所を退け（消さない）、始めの hook を前の物に戻す。その場所で動いている処理が在れば、何もしない。"""
    here = os.path.lexists(a.place)                                 # 場所を作る前に止まった時も、hook は戻せる
    if here and not os.path.isfile(os.path.join(a.place, _roles.MARK)):
        raise Stop(f"{a.place} は、新しい体制の場所でない（何も替えていない）")
    live = []
    for n in os.listdir(proc):
        try:
            cwd = os.readlink(os.path.join(proc, n, "cwd")) if n.isdigit() else ""
        except OSError:
            continue
        if cwd == a.place or cwd.startswith(a.place + os.sep):
            live.append(n)
    if live:
        raise Stop(f"その場所で動いている処理が在る（番号 {'・'.join(sorted(live, key=int)[:10])}）。止めてから流す（何も替えていない）")
    n = 1
    while os.path.lexists(f"{a.place}.off-{n}"):
        n += 1
    if here:
        os.rename(a.place, f"{a.place}.off-{n}")
        print(f"== 退けた：{a.place}.off-{n}（消していない）", file=out)
    else:
        print(f"== {a.place} は無い（退ける物は無い）", file=out)
    dst = os.path.join(a.opt, "arh-hooks", "session_start.py")
    if os.path.isfile(dst + ".before-team"):
        os.replace(dst + ".before-team", dst)
        print(f"== 始めの hook を前の物に戻した：{dst}", file=out)
    return 0


def git_out(run: Callable[..., Any], tool: str, *args: str) -> str | None:
    """共有の写しの git の読み（index を書かない）。読めなければ None。"""
    try:
        p = run(["git", "--no-optional-locks", "--no-replace-objects", "-C", tool, *args], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return p.stdout.strip() if p.returncode == 0 else None


def head_of(run: Callable[..., Any], tool: str) -> str:
    h = git_out(run, tool, "rev-parse", "HEAD") or ""
    return h if re.fullmatch(r"[0-9a-f]{40}", h) else ""


def line(a: argparse.Namespace, team: _roles.Team, run, out) -> int:
    """始めの表示の 1 行（#328）。この道具が在る写し（<opt>/arh-tool）を「動いている版」とする。網は使わない。"""
    tool = os.path.dirname(os.path.dirname(HERE))
    opt = os.path.dirname(tool)
    local = os.environ.get("ARH_TOOL_LOCAL") or os.path.join(opt, "arh-tool-local")
    m = VERSION_RE.search(_roles.read(os.path.join(tool, "arh", "__init__.py")) or b"")
    version = m.group(1).decode("utf-8", "replace")[:20] if m else "?"
    head, drift = head_of(run, tool), []
    pin = (_roles.read(os.path.join(local, "pin")) or b"").decode("utf-8", "replace").strip()
    dirty = git_out(run, tool, "status", "--porcelain")
    if not head or dirty is None:
        drift.append("写しの版が読めない")
    elif dirty:
        drift.append("写しに手の変更")
    if head and pin != head:
        drift.append(f"pin（{pin[:7] or '無い'}）")
    for name in HOOK_COPIES:
        dst = os.path.join(opt, "arh-hooks", name)
        got = None if os.path.islink(dst) else _roles.read(dst)
        if got is None or got != _roles.read(os.path.join(tool, "tools", "ops", "hooks", name)):
            drift.append(f"hook の写し（{name}）")
    place = _roles.place_of(a.place)
    if place:
        try:
            bad = [rel for rel, s in state(place, team) if s not in ("同じ", "在る")]
            if bad:
                drift.append(f"場所の写し（{', '.join(bad[:3])}{' ほか' if len(bad) > 3 else ''}）")
        except (Stop, OSError, ValueError):
            drift.append("場所の写し（照らせない）")
    tail = "無い" if not drift else f"{'・'.join(drift)}。{team.title(team.lead('user'))}と {team.title(team.lead('merge'))}へ"
    print(f"【版】規則と道具 v{version}（{head[:7] or '読めない'}）。ずれ：{tail}。", file=out)
    return 0


def seen_version(d: dict) -> str | None:
    """記録の 1 行が始めの表示（会話に足された hook の文）なら、その版の commit（行が無ければ ""）。ほかの記録は None。
    会話の文や道具の結果に同じ字が在っても読まない。"""
    att = d.get("attachment") if d.get("type") == "attachment" else None
    if not isinstance(att, dict) or att.get("type") != "hook_additional_context" or att.get("hookEvent") != "SessionStart":
        return None
    c = att.get("content")
    text = "\n".join(x for x in (c if isinstance(c, list) else [c]) if isinstance(x, str))
    if "正本から立ち上がる" not in text:
        return None
    m = SEEN_RE.search(text)
    return m.group(1) if m else ""


def models(a: argparse.Namespace, team: _roles.Team, run, out) -> int:
    """会話の記録の応答のモデルを数える。会話の識別は出さない。"""
    base = os.path.join(a.home, ".claude", "projects", re.sub(r"[^A-Za-z0-9]", "-", a.place))
    paths = sorted(glob.glob(os.path.join(glob.escape(base), "*.jsonl")) + glob.glob(os.path.join(glob.escape(base), "*", "subagents", "*.jsonl")))
    want = head_of(run, os.path.join(a.opt, "arh-tool"))
    print("| 始まり | 種類 | 応答のモデル（回） | 深さ（回） | 版は固定と | 最後に読んだ版 |\n| --- | --- | --- | --- | --- | --- |", file=out)
    bad = old = 0
    for p in paths:
        n, deep, first, seen = collections.Counter(), collections.Counter(), "", None
        with open(p, encoding="utf-8", errors="replace") as f:
            for ln in f:
                try:
                    d = json.loads(ln)
                except ValueError:
                    continue
                if not isinstance(d, dict):
                    continue
                v = seen_version(d)
                seen = seen if v is None else v
                first = first or str(d.get("timestamp") or "")[:19]
                m = (d.get("message") or {}).get("model") if d.get("type") == "assistant" and isinstance(d.get("message"), dict) else None
                if str(m or "").startswith("claude-"):
                    n[m] += 1
                    deep[str(d.get("effort") or "記録なし")] += 1
        kind = "主"
        if os.sep + "subagents" + os.sep in p:
            try:
                kind = "副 " + str(json.loads(_roles.read(p[:-len(".jsonl")] + ".meta.json") or b"{}").get("agentType") or "不明")
            except ValueError:
                kind = "副 不明"
        why = [w for w in (team_gate.why_model(m, team, "") for m in n) if w]
        bad += bool(why)
        if kind != "主":
            read = "―"                                  # 副には始めの表示が無い
        elif not want:
            read = "写しの版が読めない"
        elif seen and want.startswith(seen):
            read = f"{seen}（写しと同じ）"
        else:
            read = f"{seen or '版の行が無い'}：読み直しが要る"
            old += 1
        print(f"| {first} | {kind} | {'・'.join(f'{m}（{k}）' for m, k in n.items()) or '応答なし'} | {'・'.join(f'{e}（{k}）' for e, k in deep.items()) or '―'} | {'；'.join(why) or '同じ'} | {read} |", file=out)
    print(f"== 会話と副 {len(paths)}、固定と違う物 {bad}", file=out)
    print(f"== 写し {want[:7] or '読めない'}、読み直しが要る会話 {old}（終了の値には数えない）", file=out)
    return 1 if bad or not paths else 0


def main(argv: list[str] | None = None, run: Callable[..., Any] = subprocess.run, out=sys.stdout) -> int:
    ap = argparse.ArgumentParser(prog="team.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("build", "check", "fix", "models", "hook", "off", "line"):
        s = sub.add_parser(name)
        if name != "hook":
            s.add_argument("place")
        if name in ("build", "hook", "off", "models"):
            s.add_argument("--opt", default="/opt")
        if name == "build":
            s.add_argument("--host-file", required=True)
            s.add_argument("--clones", action="store_true")
            s.add_argument("--dry-run", action="store_true")
        if name == "models":
            s.add_argument("--home", default=os.path.expanduser("~"))
    a = ap.parse_args(argv)
    if a.cmd != "hook":
        a.place = os.path.abspath(a.place)
    try:
        return {"build": build, "check": check, "fix": fix, "models": models, "hook": hook, "off": off, "line": line}[a.cmd](a, _roles.load(env=False), run, out)
    except (Stop, OSError, ValueError) as e:
        print(f"=== TEAM STOP：{e if isinstance(e, Stop) else type(e).__name__ + '：' + str(e)} ===", file=out)
        return 1


if __name__ == "__main__":
    sys.exit(main())
