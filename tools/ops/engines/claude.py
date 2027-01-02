"""Claude Code の接ぎ手（読むだけの所）。関数の並びと返す形は codex.py と同じ。

会話の記録は `<ホーム>/.claude/projects/<場所の名>/<識別>.jsonl`、副は `<識別>/subagents/<名>.jsonl` と `<名>.meta.json`。
形は製品の内部の物で、版で変わり得る。書きかけの行が在るので、JSON でない行は飛ばす。
"""

from __future__ import annotations

import collections
import glob
import json
import os
import re
import subprocess
from typing import Any, Iterator

from . import Source, Unknown, moment, processes

NAME, TITLE = "claude", "Claude"
SESSION_ENV = "CLAUDE_CODE_SESSION_ID"
TOKENS = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
USAGE_ARGV = ["claude", "-p", "--model", "haiku", "--output-format", "stream-json", "--verbose", "--max-turns", "1", "ok とだけ答える"]
# 場所の設定・hook・道具を読ませない形。問いの文は `-p` の直後に置く（`--tools` の後ろに置くと、道具の名と読まれて流れない）
PROBE_ARGV = [*USAGE_ARGV[:2], USAGE_ARGV[-1], *USAGE_ARGV[2:-1], "--setting-sources", "project", "--strict-mcp-config",
              "--no-session-persistence", "--tools", ""]


def _run(source: Source, argv: list[str], **kw) -> Any:
    try:
        return (source.run or subprocess.run)(argv, capture_output=True, text=True, **kw)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Unknown(f"{NAME} を流せない（{type(e).__name__}）") from e


# ---------------------------------------------------------------- 処理・版・会話

def kind(argv: list[str]) -> str:
    """"session"（会話）か "bridge"（Remote Control の橋）。"""
    return "bridge" if len(argv) > 1 and argv[1] in ("rc", "remote-control") else "session"


def procs(proc: str = "/proc") -> list[dict[str, Any]]:
    """この製品の処理：pid・argv・cwd（読めなければ None）・kind・engine。"""
    return [dict(pid=pid, argv=argv, cwd=cwd, kind=kind(argv), engine=NAME) for pid, argv, cwd in processes(proc)
            if os.path.basename(argv[0]) == NAME or "/claude/versions/" in argv[0]]


def version(source: Source) -> str:
    """版の命令の出力の 1 行め。"""
    p = _run(source, [source.binary or NAME, "--version"], timeout=120)
    if p.returncode != 0:
        raise Unknown(f"版（終了 {p.returncode}）")
    text = ((p.stdout or "") + (p.stderr or "")).strip()
    if not text:
        raise Unknown("版（出力が空）", seen="")
    return text.splitlines()[0]


def sessions(source: Source, place: str) -> list[dict[str, Any]]:
    """動いている会話：id・name・pid・cwd・state。place で聞くが、ほかの場所の会話も返す。id と state は、出力に無ければ None。
    形の分からない行が在れば Unknown（seen にその前の行まで）。一覧に無い事だけで「居ない」としない。"""
    p = _run(source, [source.binary or NAME, "agents", "--json"], timeout=35, cwd=place)
    try:
        rows = json.loads(p.stdout) if p.returncode == 0 else None
    except ValueError:
        rows = None
    if not isinstance(rows, list):
        raise Unknown("会話の一覧")
    out: list[dict[str, Any]] = []
    for r in rows:
        try:
            cwd, name, pid = os.path.realpath(r["cwd"]), r.get("name") or "", int(r["pid"])
            if not isinstance(name, str):
                raise TypeError("name")
        except (KeyError, TypeError, ValueError, OverflowError, AttributeError) as e:
            raise Unknown("会話の一覧の行", seen=out) from e
        out.append(dict(id=r.get("sessionId"), name=name, pid=pid, cwd=cwd, state=r.get("status")))
    return out


def own_session(env: Any) -> str:
    """この道具を呼んだ会話の識別。"""
    if not env.get(SESSION_ENV):
        raise Unknown(f"{SESSION_ENV} が無い")
    return env[SESSION_ENV]


# ---------------------------------------------------------------- 会話の記録の場所と行

def records_dir(home: str, place: str) -> str:
    """その作業の場所の、会話の記録の置き場（Source の records に渡す）。"""
    return os.path.join(home, ".claude", "projects", re.sub(r"[^A-Za-z0-9]", "-", place))


def _base(source: Source) -> str:
    """記録の置き場の glob（records が無い時。home の全部の場所）。"""
    if source.home:
        return os.path.join(glob.escape(source.home), ".claude", "projects", "*")
    raise Unknown("会話の記録の置き場が渡されていない")


def _names(folder: str, *, optional: bool = False) -> list[str]:
    """置き場の中の名（隠し名は除く）。開けなければ Unknown。optional は、無い物と置き場でない物を空と数える。"""
    try:
        got = os.listdir(folder)
    except OSError as e:
        if optional and isinstance(e, (FileNotFoundError, NotADirectoryError)):
            return []
        if isinstance(e, FileNotFoundError):
            raise Unknown("会話の記録の置き場が無い：この利用者で会話を 1 つ始めてから、流し直す") from e
        raise Unknown(f"会話の記録の置き場が壊れているか読めない（{type(e).__name__}）：置き場の形と権限を直す") from e
    return [n for n in got if not n.startswith(".")]


def _listings(source: Source) -> list[tuple[str, list[str]]]:
    """(記録の置き場, 中の名)。home なら全部の場所。"""
    if source.records:
        return [(source.records, _names(source.records))]
    if source.home:
        root = os.path.join(source.home, ".claude", "projects")
        places = [os.path.join(root, n) for n in _names(root)]
        return [(p, _names(p, optional=True)) for p in places]
    raise Unknown("会話の記録の置き場が渡されていない")


def _helper_records(place: str, session: str) -> list[str]:
    """その会話の副の記録の道。副の置き場が無ければ空。"""
    folder = os.path.join(place, session, "subagents")
    return [os.path.join(folder, n) for n in _names(folder, optional=True) if n.endswith(".jsonl")]


def transcript(source: Source, session: str) -> str:
    """会話の記録の道。home から探す時は、リンクでない物が 1 つに決まらなければ Unknown。"""
    if not session or "/" in session or session.startswith("."):
        raise Unknown("会話の識別の形")
    if source.records:
        return os.path.join(source.records, session + ".jsonl")
    hits = glob.glob(os.path.join(_base(source), glob.escape(session) + ".jsonl"))
    if len(hits) != 1 or os.path.islink(hits[0]):
        raise Unknown("会話の記録が 1 つに決まらない")
    return hits[0]


def transcripts(source: Source) -> list[tuple[str, str, str | None]]:
    """主と副の記録の (道, 会話の識別, 副の名。主は None)。道の順。置き場が開けなければ Unknown。"""
    stem = lambda p: os.path.basename(p)[:-len(".jsonl")]                                       # noqa: E731
    out: list[tuple[str, str, str | None]] = []
    for place, names in _listings(source):
        for n in names:
            if n.endswith(".jsonl"):
                out.append((os.path.join(place, n), stem(n), None))
            out += [(p, n, stem(p)) for p in _helper_records(place, n)]
    return sorted(out, key=lambda x: x[0])


def records(path: str, *, follow: bool = True) -> Iterator[dict]:
    """記録の行（object だけ）。follow=False はリンクを開かない。開けない時は OSError のまま。"""
    fd = os.open(path, os.O_RDONLY | (0 if follow else os.O_NOFOLLOW))
    with os.fdopen(fd, encoding="utf-8", errors="replace") as f:
        for ln in f:
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            if isinstance(d, dict):
                yield d


def answer(d: dict) -> dict[str, Any] | None:
    """1 行が応答なら model・effort（記録に無ければ None）・at・side（副の行）・known（この製品のモデルの名の形）。製品が作った応答は None。"""
    m = d.get("message")
    if d.get("type") != "assistant" or not isinstance(m, dict):
        return None
    model = m.get("model")
    if not isinstance(model, str) or model == "<synthetic>":
        return None
    return dict(model=model, effort=d.get("effort"), at=d.get("timestamp"), side=bool(d.get("isSidechain")),
                known=model.startswith("claude-"))


def tokens(d: dict) -> tuple[str, dict[str, int]] | None:
    """1 行が応答なら (応答の識別, TOKENS の数)。1 つの応答は複数の行に分かれるので、識別ごとに 1 回だけ数える。"""
    m = d.get("message")
    if d.get("type") != "assistant" or not isinstance(m, dict) or not isinstance(m.get("usage"), dict):
        return None
    ident = m.get("id") or d.get("requestId")
    return (ident, {k: m["usage"][k] for k in TOKENS if isinstance(m["usage"].get(k), int)}) if ident else None


# ---------------------------------------------------------------- 会話の記録から読む物

def observed(source: Source, session: str) -> list[dict[str, Any]]:
    """主の応答（answer の形）を、記録の順に。まだ答えていなければ空。記録が読めなければ Unknown（seen にその前まで）。"""
    out: list[dict[str, Any]] = []
    try:
        for d in records(transcript(source, session)):
            x = answer(d)
            if x and not x["side"]:
                out.append(x)
    except OSError as e:
        raise Unknown(f"会話の記録（{type(e).__name__}）", seen=out) from e
    return out


def same_model(want: str, got: str) -> bool:
    """決めた名と見た名が同じか。見た名の末の [1m] などは版でない。"""
    if not (isinstance(want, str) and want and isinstance(got, str) and got):
        raise Unknown("モデルの名")
    return re.sub(r"\[[^\]]*\]$", "", got) == want


def _failure(d: dict) -> str:
    if (d.get("error") == "rate_limit" or d.get("apiError") == "usage_limit_reached"
            or d.get("apiErrorType") == "rate_limit_error"):
        return "rate_limit"
    return str(d.get("error") or d.get("apiErrorType") or "unknown")


def turns(source: Source, session: str) -> list[dict[str, Any]]:
    """主の順番を、始まりの順に：id・state（open＝途中、done、stopped＝人が止めた、error）・error（種類。利用枠は "rate_limit"）。"""
    out: list[dict[str, Any]] = []
    try:
        for d in records(transcript(source, session)):
            m = d.get("message")
            if d.get("isSidechain") or d.get("isCompactSummary") or not isinstance(m, dict):
                continue
            if d.get("type") == "user":
                c = m.get("content")
                blocks = [x for x in c if isinstance(x, dict)] if isinstance(c, list) else [dict(type="text", text=c)]
                text = next((x["text"] for x in blocks if isinstance(x.get("text"), str)), "")
                if text.startswith("[Request interrupted") and out:
                    out[-1].update(state="stopped", error=None)
                elif not d.get("isMeta") and not any(x.get("type") == "tool_result" for x in blocks):
                    out.append(dict(id=d.get("uuid"), state="open", error=None))
            elif d.get("type") == "assistant":
                if not out:
                    out.append(dict(id=d.get("uuid"), state="open", error=None))
                if d.get("isApiErrorMessage") is True:
                    out[-1].update(state="error", error=_failure(d))
                elif m.get("model") != "<synthetic>":
                    out[-1].update(state="open" if m.get("stop_reason") in (None, "tool_use") else "done", error=None)
    except OSError as e:
        raise Unknown(f"会話の記録（{type(e).__name__}）", seen=out) from e
    return out


def helpers(source: Source, session: str | None = None, since: float | None = None) -> list[dict[str, Any]]:
    """副：path（記録）・session・name・model・kind（定義の名）・finished・unread（副の控えが読めない。ほかの欄は決まらない）。
    session を省けば全部の会話の分。since より前に止まった記録は除く。深さは、副の記録の answer で読む。置き場が開けなければ Unknown。"""
    out = []
    found = [p for place, names in _listings(source)
             for s in ([session] if session else names) for p in _helper_records(place, s)]
    for p in sorted(found):
        meta, unread = {}, False
        try:
            if since is not None and os.path.getmtime(p) < since:
                continue
            with open(p[:-len(".jsonl")] + ".meta.json", encoding="utf-8") as f:
                meta = json.load(f)
        except (OSError, ValueError):
            unread = True
        if not isinstance(meta, dict):
            raise Unknown("副の控えが壊れている：記録の横の .meta.json を直すか、よけて流し直す", seen=out)
        out.append(dict(path=p, session=os.path.basename(os.path.dirname(os.path.dirname(p))),
                        name=os.path.basename(p)[:-len(".jsonl")], model=meta.get("model"), kind=meta.get("agentType"),
                        finished=bool(meta.get("finished")), unread=unread))
    return out


def spent(source: Source, session: str, since: Any = None, until: Any = None, *, gap: int = 300, watch: int = 3) -> dict[str, Any]:
    """主の消費：tot（TOKENS の和）・responses・last_ctx・first・last・active_h（間隔が gap 秒未満の区間の和）・tools・
    watch と watch_runs（同じ命令を watch 回以上）・compactions。since・until（時刻）の外と時刻の無い行は、窓の時は数えない。"""
    usage: dict[str, dict[str, int]] = {}
    last_ctx, times, compactions = None, [], 0
    tools: collections.Counter = collections.Counter()
    cmds: collections.Counter = collections.Counter()
    try:
        for d in records(transcript(source, session), follow=False):
            t = moment(d.get("timestamp"))
            if (since or until) and (t is None or (since and t < since) or (until and t > until)):
                continue
            if t:
                times.append(t)
            if d.get("isCompactSummary"):
                compactions += 1
            m = d.get("message")
            if d.get("type") != "assistant" or not isinstance(m, dict) or d.get("isSidechain"):
                continue
            got = tokens(d)
            if got and got[0] not in usage:
                usage[got[0]] = got[1]
                last_ctx = sum(got[1].get(k, 0) for k in TOKENS if k != "output_tokens")
            for c in m.get("content") or []:
                if isinstance(c, dict) and c.get("type") == "tool_use":
                    tools[c.get("name") or "?"] += 1
                    if c.get("name") == "Bash" and isinstance((c.get("input") or {}).get("command"), str):
                        cmds[c["input"]["command"]] += 1
    except OSError as e:
        raise Unknown(f"会話の記録（{type(e).__name__}）") from e
    times.sort()
    active = sum((b - a).total_seconds() for a, b in zip(times, times[1:]) if (b - a).total_seconds() < gap)
    return {"responses": len(usage), "last_ctx": last_ctx, "tot": {k: sum(u.get(k, 0) for u in usage.values()) for k in TOKENS},
            "first": times[0] if times else None, "last": times[-1] if times else None, "active_h": active / 3600, "tools": tools,
            "watch": sum(1 for n in cmds.values() if n >= watch), "watch_runs": sum(n for n in cmds.values() if n >= watch),
            "compactions": compactions}


# ---------------------------------------------------------------- 利用枠

def _windows(lines: list[str]) -> dict:
    """短い 1 回の出力から、five_hour・seven_day → used（%。出ていなければ None）・resets_at（秒）。形が違えば Unknown。"""
    out: dict = {}
    try:
        for ln in lines:
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            if not isinstance(d, dict) or d.get("type") != "rate_limit_event":
                continue
            i = d.get("rate_limit_info") or {}
            got = dict(i.get("unifiedWindows") or {})
            if i.get("rateLimitType") and i["rateLimitType"] not in got:
                got[i["rateLimitType"]] = i
            for k, w in got.items():
                if k in ("five_hour", "seven_day") and isinstance(w, dict) and isinstance(w.get("resetsAt"), (int, float)):
                    used = 100.0 if w.get("status") == "rejected" else w.get("utilization") * 100 if isinstance(w.get("utilization"), (int, float)) else None
                    out[k] = dict(used=used, resets_at=w["resetsAt"])
    except (TypeError, ValueError, AttributeError, RecursionError) as e:
        raise Unknown("利用枠の行の形", seen=out) from e
    return out


def usage(source: Source, cwd: str, *, probe: bool = False, timeout: float = 120, env: dict | None = None) -> dict:
    """利用枠（_windows の形）。小さい問いを 1 回流す。cwd は、決まりの文を読ませない空の場所。probe は設定・hook・道具も読ませない形。
    枠が 1 つも読めなければ Unknown（枠が余っている事にしない）。"""
    p = _run(source, PROBE_ARGV if probe else USAGE_ARGV, timeout=timeout, cwd=cwd, stdin=subprocess.DEVNULL,
             **({} if env is None else {"env": env}))
    got = _windows((p.stdout or "").splitlines())
    if not got:
        raise Unknown("利用枠の行が出力に無い")
    return got
