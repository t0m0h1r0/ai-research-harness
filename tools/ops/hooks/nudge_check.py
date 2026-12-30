#!/usr/bin/env python3
"""始められる票が在るのに回を終える役を、1 回だけ止めて 1 行を返す（Stop の hook。#315）。効いたかは測っていない。

切り方は 1 か所：5 役の場所の `.arh-nudge`。中身が `send` なら止めて返し、`record` なら返さず記録だけ（試験と、置いた直後の確かめ用）。
無い・ほかの字なら、何も読まずに終わる。
返すのは固定の 1 行で、入るのは、確かめた形の番号と、そのまま流せる命令（道はこの hook の場所から作る。役は札の在る字だけ）。
題・本文・外の字は入れない。
返さない時：同じ回の 2 度目／背後の処理が動いているか待ちの状態／自分の起こしの予約が在る／始められる票が無い（書き手が信じられる票で、確かめ待ち・ユーザー待ちでない物）／
役ごとに 1 日 3 回・60 分の間・同じ票 1 日 1 回の上限／計算の要る票（台帳をここから読めない）／利用枠が読めないか少ない／
GitHub が読めない・時間切れ・記録が読めない・書けない。どの失敗も、何もせずに終わる。
上限は、鍵を取ってから記録を読み直して数える（同じ役が同時に終わっても破れない）。記録の壊れた行は飛ばして、残りの行で数える。
利用枠は、送る候補が在る時だけ小さい `claude -p` を 1 回流して読み、30 分持ち回る。出るのは週の枠（5 時間の枠は、出た時だけ見る）。
同じ 5 役の場所では 30 分に 1 回まで：鍵を取ってから持ち回りを読み、問う前に「不明」を書く（問いの途中で止められても、繰り返さない）。
問いは道具を持たず、場所の設定・hook を読まず、会話を保存しない。問いの中でこの hook が起きても、印（`ARH_NUDGE_PROBE`）を見て何もしない。

**停止の知らせの止め**（研究 #1046 段 2。上の促しより先に見る：走りの担当は背後の処理を持つため）。切り方は 5 役の場所の `.arh-tome`（無ければ何も
読まない。`.arh-nudge` とは別）。走りの道具（研究の run_names）が `.arh-hashiri` に足した記録のうち、自分の役の物に、止まった本か始めない本が在り、
それより後の時刻に、会話どうしの送りの道具で、その名の全部を含む本文を誤りなく送った呼び出しが会話の記録に無ければ、回の終わりを止めて固定の
1 行を返す。同じ知らせで止めるのは 1 回だけで、止めた事を書けない時は止めない。役は会話の題（#332）、読めなければ場所の名。指図と窓口の役
（P 統括）は止めない。読めない・壊れている・どんな異常でも通す。安全の境界ではない。
台本が落ちて走行中のまま残った本は「止まった疑い」として数える（run_names の read と同じ見分け。先に起動の印を見て、今の起動と違えば居ない：
機械か入れ物の再起動）。居るか確かめられない本（印や欄が無い・読めない・同じ起動で PID の名前空間が違う・/proc が読めない）は数えない：走っている本に止まった知らせを送らせないため。run_names の show は「分からない」で鳴る。
"""

from __future__ import annotations

import contextlib
import datetime as _dt
import fcntl
import hashlib
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import time
import tomllib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
from session_start import in_team, role_of, talk_role  # noqa: E402
import roles as _roles  # noqa: E402
import team_gate  # noqa: E402
import usage_now  # noqa: E402

TIMEOUT, PROBE_TIMEOUT = 8, 12       # 秒。設定の hook の上限は 25 秒
RECORD_LOCK, RECORD_WAIT = "nudge-record.lock", 2          # 回数を数えて書く間の鍵と、待つ上限（秒）
SWITCH, LOG, CACHE = ".arh-nudge", "nudge-record.jsonl", "nudge-usage.json"
PER_DAY, GAP_MIN, CACHE_MIN = 3, 60, 30
LOCK, LOCK_WAIT = "nudge-usage.lock", PROBE_TIMEOUT + 1   # ほかの役の問いが終わるまで待つ上限（秒）
MARK = "ARH_NUDGE_PROBE"             # 利用枠を読む問いの中だと示す環境の印（hook の輪を切る）
WEEK = 7 * 24 * 3600
LINE = "始められる票が {item} に在る（`{cmd}` で確かめる）。始められない訳が在れば、そのまま終えてよい。"
PLAN = os.path.join(os.path.dirname(HERE), "plan.py")     # 行に書く道。5 役の場所からは名だけでは開けない
ID = re.compile(r"(?:ccd-two-phase|ai-research-harness)#[1-9][0-9]*")
ROLE = re.compile(r"[a-z]")
JST = _dt.timezone(_dt.timedelta(hours=9))
# 利用枠を読む問いは、場所の設定・hook・道具を読ませない
# 問いの文は `-p` の直後に置く（`--tools` の後ろに置くと、道具の名と読まれて流れない）
PROBE = [*usage_now.CMD[:2], usage_now.CMD[-1], *usage_now.CMD[2:-1], "--setting-sources", "project", "--strict-mcp-config", "--no-session-persistence", "--tools", ""]


# ---------------------------------------------------------------- 停止の知らせ（研究 #1046 段 2）

TOME, HASHIRI = ".arh-tome", ".arh-hashiri"                       # 切り方の印と、走りの記録の一覧（run_names が足す）
TOME_LOG, TOME_LOCK = "tome-record.jsonl", "tome-record.lock"     # 止めた（か、送ったと見た）知らせ
LIST_MAX, RECORD_MAX, TALK_MAX = 1 << 18, 4 << 20, 64 << 20       # 読む上限（バイト）。一覧と会話の記録は末から
RECORDS, GROUPS, NAMES = 100, 5, 10                               # 見る記録の数、1 行に入れる組と本の数
NAME = re.compile(r"[A-Za-z0-9_.-]{1,40}")
TOME_LINE = "走りが止まったか始まらない本が在り、送った記録が無い。P 統括へ 1 行送る（値は書かない）：{what}"


def plain_file(path: str, limit: int, tail: bool = False) -> str:
    """普通のファイルだけを読む（FIFO などで止まらない）。上限を超える物は、末から読むか、読まない（OSError）。"""
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or (st.st_size > limit and not tail):
            raise OSError("読まない")
        f.seek(max(0, st.st_size - limit))
        return f.read(limit).decode("utf-8", errors="replace")


def stamp(text: str) -> float:
    return _dt.datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


def listed(place: str, role: str) -> list[str]:
    """一覧のうち、担当が role の記録の道（新しい方から RECORDS 本まで。重なりは 1 つ）。"""
    out: dict[str, None] = {}
    for ln in reversed(plain_file(os.path.join(place, HASHIRI), LIST_MAX, tail=True).split("\n")):
        try:
            d = json.loads(ln)
            path, who = d["path"], d["role"]
        except (ValueError, KeyError, TypeError, RecursionError):
            continue
        if who == role and isinstance(path, str) and os.path.isabs(path):
            out.setdefault(path)
    return list(out)[:RECORDS]


def boot_id() -> str | None:
    try:
        with open("/proc/sys/kernel/random/boot_id") as f:
            return f.read().strip() or None
    except OSError:
        return None


def pid_ns() -> str | None:
    try:
        return os.readlink("/proc/self/ns/pid")
    except OSError:
        return None


def proc_start(pid: int) -> str:
    """/proc の始まりの刻み。終わった物は ""。読めなければ例外。"""
    with open(f"/proc/{int(pid)}/stat") as f:
        x = f.read().rsplit(")", 1)[1].split()
    return "" if x[0] in "ZX" else x[19]


def init_mark() -> str | None:
    """起動の印の片方：/proc/1 の始まりの刻み（入れ物の再起動で替わる）。読めなければ None。"""
    try:
        return proc_start(1) or None
    except (OSError, ValueError, IndexError):
        return None


def alive(e: dict) -> bool | None:
    """記録の行を書いたプロセスが、True：居る／False：居ない／None：分からない（研究の run_names.ikiteru と同じ見分け）。"""
    boot, init = boot_id(), init_mark()
    if any(e.get(k) and now and e[k] != now for k, now in (("boot", boot), ("init", init))):     # 起動の印を先に見る
        return False
    if not (e.get("boot") and e.get("init") and boot and init):
        return None
    if not (e.get("pid") and e.get("start") and e.get("ns")) or e["ns"] != pid_ns():
        return None
    try:
        return proc_start(e["pid"]) == e["start"]               # 同じ PID でも刻みが違えば、別のプロセス
    except (FileNotFoundError, ProcessLookupError):
        return False
    except (OSError, ValueError, TypeError, IndexError, OverflowError):
        return None


def writer(e: dict) -> tuple:
    return (e.get("pid"), e.get("start"), e.get("boot"), e.get("init"), e.get("ns"))


def notices(path: str) -> list[dict]:
    """1 つの記録の知らせ（組ごと）：止まった本・止まった疑いの本・始めない本と、その状態になった一番後の時刻。"""
    kumi: dict[str, list[str]] = {}
    state: dict[str, tuple[str, float, dict, bool]] = {}              # 状態・時刻・行・落ちた後に見つかった物か
    for ln in plain_file(path, RECORD_MAX).split("\n"):
        try:
            e = json.loads(ln)
            at, kind = stamp(e["utc"]), e["e"]
            if kind == "yotei":
                new = {str(k): [str(x) for x in v] for k, v in e["kumi"].items()}
                for k, v in new.items():                                # 予定を重ねた時は、名を足し合わせる（run_names と同じ）
                    kumi[k] = list(dict.fromkeys(kumi.get(k, []) + v))
            elif kind in ("走行中", "済み", "止まった", "始めない"):
                for x in e["names"]:
                    old = state.get(str(x))
                    if old and old[0] == kind:                          # 同じ状態の書き直しは、新しい知らせにしない
                        if kind == "走行中":
                            state[str(x)] = (kind, at, e, False)         # 書き手は新しい方
                    elif kind == "止まった" and old and old[0] == "走行中" and writer(old[2]) != writer(e):
                        state[str(x)] = (kind, old[1], e, True)          # 前の台本の走行中を、後の台本が止まったと書いた：同じ知らせ
                    else:
                        state[str(x)] = (kind, at, e, False)
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError):
            continue
    out = []
    for k, names in kumi.items():
        got = {x: state[x] for x in names if x in state}
        u = [x for x, s in got.items() if s[3] or (s[0] == "走行中" and alive(s[2]) is False)]
        a, b = ([x for x, s in got.items() if s[0] == kind and x not in u] for kind in ("止まった", "始めない"))
        if a or u or b:
            at = max(got[x][1] for x in a + u + b)
            both = [x for x in names if x in a or x in u]           # 疑いが後で「止まった」と書かれても、鍵は同じ
            key = hashlib.sha256(json.dumps([path, k, both, b, at]).encode()).hexdigest()
            out.append(dict(key=key, kumi=k, tomatta=a, utagai=u, hajimenai=b, at=at))
    return out


def send_tool(name: object) -> bool:
    return isinstance(name, str) and (name == "SendMessage" or (name.startswith("mcp__") and name.endswith("__send_message")))


def failed(block: dict) -> bool:
    """送りの結果が誤りか。結果の本文が {"success": false} の形も誤り。"""
    if block.get("is_error"):
        return True
    body = block.get("content")
    for text in [body] if isinstance(body, str) else [x.get("text") for x in body or [] if isinstance(x, dict)]:
        try:
            if json.loads(text).get("success") is False:
                return True
        except (ValueError, TypeError, AttributeError, RecursionError):
            pass
    return False


def sends(path: str) -> list[tuple[float, str]] | None:
    """会話の記録の、誤りなく終わった送りの (時刻, 本文)。記録として読めなければ None。主の会話の行だけ。"""
    called: dict[str, tuple[float, str]] = {}
    done, readable = [], False
    for ln in plain_file(path, TALK_MAX, tail=True).split("\n"):
        use = "SendMessage" in ln or "send_message" in ln
        answer = bool(called) and '"tool_result"' in ln and any(i in ln for i in called)
        if readable and not use and not answer:
            continue
        try:
            d = json.loads(ln)
            if not isinstance(d, dict):
                continue
            readable = True
            if d.get("isSidechain"):
                continue
            for c in d["message"]["content"]:
                if not isinstance(c, dict):
                    continue
                if c.get("type") == "tool_use" and d.get("type") == "assistant" and send_tool(c.get("name")):
                    body = "\n".join(v for k, v in c["input"].items() if k in ("message", "content") and isinstance(v, str))
                    called[str(c["id"])] = (stamp(d["timestamp"]), body)
                elif c.get("type") == "tool_result" and d.get("type") == "user" and c.get("tool_use_id") in called:
                    got = called.pop(c["tool_use_id"])
                    if not failed(c):
                        done.append(got)
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError):
            continue
    return done if readable else None


def carried(n: dict, sent: list[tuple[float, str]]) -> bool:
    """知らせより後の 1 回の送りに、止まった本と始めない本の名が全部在るか（名の一部への当たりは数えない）。"""
    names = [re.compile(rf"(?<![A-Za-z0-9_.-]){re.escape(x)}(?![A-Za-z0-9_-]|\.[A-Za-z0-9_])") for x in n["tomatta"] + n["utagai"] + n["hajimenai"]]
    word = "止まった" if n["utagai"] else ""        # 疑いの時刻は走り始め：始めを伝えた送りを、止まった知らせと数えない
    return any(at > n["at"] and word in body and all(p.search(body) for p in names) for at, body in sent)


def keys(path: str) -> set[str] | None:
    """止めた知らせの記録。無ければ空、在るのに読めなければ None。壊れた行は飛ばす。"""
    if not os.path.lexists(path):
        return set()
    out = set()
    try:
        text = plain_file(path, RECORD_MAX)
    except OSError:
        return None
    for ln in text.split("\n"):
        try:
            out.add(str(json.loads(ln)["key"]))
        except (ValueError, KeyError, TypeError, RecursionError):
            continue
    return out


def tome_line(found: list[dict]) -> str:
    def names(xs: list[str]) -> str:
        ok = [x for x in xs if NAME.fullmatch(x)][:NAMES]
        return "・".join(ok + ([f"ほか {len(xs) - len(ok)} 本"] if len(xs) > len(ok) else [])) or "無し"
    what = [f"組 {n['kumi'] if NAME.fullmatch(n['kumi']) else '（名は出さない）'}｜止まった本 {names(n['tomatta'])}"
            + (f"｜止まった疑いの本（台本が居ない） {names(n['utagai'])}" if n["utagai"] else "") + f"｜始まらない本 {names(n['hajimenai'])}"
            for n in found[:GROUPS]]
    return TOME_LINE.format(what="／".join(what) + (f"／ほか {len(found) - GROUPS} 組" if len(found) > GROUPS else ""))


def duty_role(d: dict, place: str) -> str:
    """この会話の役（題が先、読めなければ場所の名）。今の役でない・指図か窓口の役なら ""。"""
    path = str(d.get("transcript_path") or "")
    who = talk_role(d["cwd"], team_gate.transcript_title(path) if os.path.isfile(path) else "")
    team = _roles.load(env=False)
    if who is None or who[0] not in tuple(team.current):
        return ""
    return "" if {"direct", "user"} & set(team.rows[who[0]].get("duties") or []) else who[0]


def stopped(d: dict, now: float) -> dict | None:
    """停止の知らせを送っていない担当の回を、知らせごとに 1 回だけ止める。"""
    place = in_team(d["cwd"])
    if not place or not os.path.lexists(os.path.join(place, TOME)):
        return None
    role = duty_role(d, place)
    if not role:
        return None
    found = []
    for path in listed(place, role):
        try:
            found += notices(path)
        except (OSError, ValueError):
            continue
    log = os.path.join(place, TOME_LOG)
    seen = keys(log)
    if seen is None or not (found := [n for n in found if n["key"] not in seen]):
        return None
    sent = sends(str(d.get("transcript_path") or ""))
    if sent is None:
        return None
    with locked(place, TOME_LOCK, RECORD_WAIT) as held:
        seen = keys(log) if held else None
        if seen is None:
            return None
        found = [n for n in found if n["key"] not in seen]
        due = [n for n in found if not carried(n, sent)]
        wrote = all(append(log, dict(at=now, role=role, key=n["key"], what="block" if n in due else "sent")) for n in found)
        after = keys(log)                                             # 読み返せる時だけ止める（次の回に繰り返さないため）
        if not due or not wrote or after is None or any(n["key"] not in after for n in due):
            return None
    return {"decision": "block", "reason": tome_line(due)}


def mode(place: str) -> str:
    try:
        with open(os.path.join(place, SWITCH), encoding="utf-8") as f:
            word = f.read(32).strip()
    except (OSError, ValueError):
        return ""
    return word if word in ("record", "send") else ""


def ready_now(run) -> list[tuple[str, str, bool]] | None:
    """[(役の字, 番号, 計算が要るか)]。読めなければ None（無い、とは読まない）。"""
    tool = os.path.join(os.environ.get("ARH_TOOL", "/opt/arh-tool"), "tools", "ops", "plan.py")
    try:
        p = run([sys.executable, "-I", tool, "--ready"], capture_output=True, text=True, timeout=TIMEOUT, stdin=subprocess.DEVNULL)
        rows = json.loads(p.stdout) if p.returncode == 0 else None
        if not isinstance(rows, list):
            return None
        return [(r["owner"], r["id"], r["compute"] is not False) for r in rows
                if ROLE.fullmatch(str(r["owner"])) and ID.fullmatch(str(r["id"]))]
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
        return None


def line(item: str, role: str) -> str:
    """返す 1 行。命令は `--brief`：題を出すのは、書き手が信じられる票だけ。"""
    return LINE.format(item=item, cmd=f"python3 -I {shlex.quote(PLAN)} --brief --role {role}")


def has_card(role: str) -> bool:
    tool = os.environ.get("ARH_TOOL", "/opt/arh-tool")
    return os.path.isfile(os.path.join(tool, "profiles", "basilisk-cupy", "roles", role.upper() + ".md"))


def limits() -> dict:
    tool = os.environ.get("ARH_TOOL", "/opt/arh-tool")
    with open(os.path.join(tool, "profiles", "basilisk-cupy", "project.toml"), "rb") as f:
        return tomllib.load(f)["plan"]


def cached(path: str, now: float) -> dict | None:
    """30 分以内の持ち回り。同時に終わる役の時刻は前後するので、差の向きは見ない。"""
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        if abs(now - d["at"]) < CACHE_MIN * 60:
            return d
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def store(place: str, d: dict) -> None:
    fd, tmp = tempfile.mkstemp(prefix=CACHE, dir=place)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(d, f)
    os.replace(tmp, os.path.join(place, CACHE))


def probe(run) -> dict:
    """小さい問いを 1 回流す。時間切れは、起こした子 1 つを run が止める。読めなければ空。"""
    try:
        with tempfile.TemporaryDirectory(prefix="arh-nudge-") as tmp:
            p = run(PROBE, capture_output=True, text=True, timeout=PROBE_TIMEOUT, cwd=tmp, stdin=subprocess.DEVNULL,
                    env={**os.environ, MARK: "1"})
        return usage_now.windows((p.stdout or "").splitlines())
    except (OSError, ValueError, TypeError, subprocess.TimeoutExpired):
        return {}


@contextlib.contextmanager
def locked(place: str, name: str, wait: float):
    """場所の鍵。時間内に取れたかを返す。閉じると解ける（途中で止められても同じ）。"""
    fd = os.open(os.path.join(place, name), os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        end, held = time.monotonic() + wait, False
        while not held:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                held = True
            except BlockingIOError:
                if time.monotonic() >= end:
                    break
                time.sleep(0.1)
        yield held
    finally:
        os.close(fd)


def usage(place: str, run, now: float) -> dict | None:
    """利用枠の数字（30 分まで持ち回る）。読めない事も持ち回る。鍵が時間内に取れなければ None。"""
    path = os.path.join(place, CACHE)
    with locked(place, LOCK, LOCK_WAIT) as held:
        if not held:
            return None
        d = cached(path, now)
        if d is None:
            store(place, {"at": now})                   # 先に「不明」を置く
            d = {"at": now, **probe(run)}
            store(place, d)
        return d


def quota_ok(place: str, run, now: float) -> bool:
    """週の枠が読めて、残りが在り、使いが経過より速すぎない時だけ真（線は project.toml の [plan]）。分からなければ偽。"""
    try:
        cfg, u = limits(), usage(place, run, now) or {}
        week, five = u.get("seven_day") or {}, u.get("five_hour")
        used, reset = week.get("used"), week.get("resets_at")
        if used is None or reset is None or reset <= now:
            return False
        passed = 100 * (1 - (reset - now) / WEEK)
        if used >= cfg["stop"] or used - passed >= cfg["ahead"]:
            return False
        if five and five.get("resets_at", 0) > now and (five.get("used") is None or five["used"] >= cfg["five_hour"]):
            return False
        return True
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def history(path: str) -> list[dict] | None:
    """前の記録。無ければ []、在るのに開けなければ None。壊れた行は飛ばす（1 行で全役がずっと黙らないように）。"""
    if not os.path.lexists(path):
        return []
    out = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for ln in f:
                try:
                    d = json.loads(ln)
                    row = {"at": float(d["at"]), "role": str(d["role"]), "item": str(d["item"]), "mode": str(d["mode"])}
                except (ValueError, KeyError, TypeError, OverflowError, RecursionError):
                    continue
                if 0 <= row["at"] < 1e11:                 # 日付にできない数は、壊れた行
                    out.append(row)
    except OSError:
        return None
    return out


def append(path: str, row: dict) -> bool:
    """記録に 1 行足す。書き切れた時だけ真。前の行が途中で切れていれば、改行してから書く。"""
    fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        size = os.fstat(fd).st_size
        data = (json.dumps(row) + "\n").encode()
        if size and os.pread(fd, 1, size - 1) != b"\n":
            data = b"\n" + data
        return os.write(fd, data) == len(data)
    finally:
        os.close(fd)


def choose(past: list[dict], word: str, role: str, own: list[str], now: float) -> str | None:
    day = lambda at: _dt.datetime.fromtimestamp(at, JST).date()                                  # noqa: E731
    mine = [d for d in past if d["role"] == role and d["mode"] == word]
    today = [d for d in mine if day(d["at"]) == day(now)]
    if len(today) >= PER_DAY or (mine and now - mine[-1]["at"] < GAP_MIN * 60):
        return None
    return next((i for i in own if i not in {d["item"] for d in today}), None)


def decide(d: object, run=subprocess.run, now: float | None = None) -> dict | None:
    """返す時は {"decision": "block", "reason": 1 行}、ほかは None。"""
    if os.environ.get(MARK):
        return None
    if not isinstance(d, dict) or d.get("stop_hook_active") is True or not isinstance(d.get("cwd"), str):
        return None
    try:
        got = stopped(d, time.time() if now is None else now)      # 下の早く返る条件より先に見る
    except Exception:                                    # noqa: BLE001  どんな異常でも通す。下の促しは替えない
        got = None
    if got:
        return got
    if any(isinstance(t, dict) and t.get("status") in ("running", "pending") for t in (d.get("background_tasks") or [])):
        return None
    if d.get("session_crons"):                       # 自分の起こしの予約が在る＝待ちの回
        return None
    who, place = role_of(d["cwd"]), in_team(d["cwd"])
    word = mode(place) if place else ""
    if who is None or not word or not has_card(who[0]):
        return None
    role, now = who[0], time.time() if now is None else now
    path = os.path.join(place, LOG)
    past, got = history(path), ready_now(run)
    if past is None or got is None:
        return None
    own = [i for o, i, compute in got if o == role and not compute]
    if choose(past, word, role, own, now) is None or (word == "send" and not quota_ok(place, run, now)):
        return None
    with locked(place, RECORD_LOCK, RECORD_WAIT) as held:          # 読み直して数え、書けてから返す
        past = history(path) if held else None
        item = None if past is None else choose(past, word, role, own, now)
        if item is None or not append(path, dict(at=now, role=role, item=item, mode=word)):
            return None
    return {"decision": "block", "reason": line(item, role)} if word == "send" else None


def main() -> int:
    try:
        got = decide(json.load(sys.stdin))
        if got:
            print(json.dumps(got, ensure_ascii=False))
    except Exception:                                    # noqa: BLE001  どんな異常でも、回の終わりを邪魔しない
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
