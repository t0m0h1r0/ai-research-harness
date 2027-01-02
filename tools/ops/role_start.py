#!/usr/bin/env python3
"""役の会話を、1 つずつ名指しで起こす入口（#346 の ①）。まだ使わない：使い始めるのはユーザーの承認の後。

    python3 -I role_start.py adopt <役>   <共通の引数>                      # 今動いている会話を、記録に取り込む
    python3 -I role_start.py hold <役>    <共通の引数>                      # わざと止めた役にする（起こさない）。合図の字を出す
    python3 -I role_start.py release <役> --approval <番号> <共通の引数>   # 上を戻す
    python3 -I role_start.py plan <役>    --approval <番号> <共通の引数>   # 何を起こすかを出すだけ
    python3 -IB role_start.py check <役> --place <5 役の場所> [--mark-work <印の場所>]
    python3 -I role_start.py start <役>   --approval <番号> <共通の引数>

共通の引数：--state <記録の置き場> --place <5 役の場所> --claude <claude の道> --tmux <tmux の道>
  --transcripts <5 役の場所の会話の記録の置き場> --decisions <研究の main の最新の docs/decisions.md>
役の題・モデル・深さは、この道具と同じ写しの profiles/basilisk-cupy/project.toml から読む。

決まり：分からなければ起こさない。全部の役を一度に起こす形は無い。会話を止める命令は持たない。
承認は、decisions.md の表の 3 欄がそのまま「| 日付 | 役の起動：<役> | 番号 |」の行（道具が囲みと判定した行と注に触れた行は除く。Markdown 全体は解釈しない）。
戻す承認は「役を戻す：<役>（止め <合図>）」。合図は hold が打つたびに新しく作る（打ち直すと、前の合図の承認では戻せない）。
release は、その時の decisions.md で読み取れたその役の起動と戻しの番号を全部「使った」にする（戻した後は、新しい起動の承認が要る）。
1 つの番号は 1 回だけ（流す前に使った扱いにする）。
adopt は承認も版も見ない。記録が「分からない」の役は取り込まない。
起こした後に、会話の記録の最初の応答の版を指定と照らす。違う・読めないは終了 3（止めていない。人が止める）。深さは照らせない。
限り：同じ利用者・同じ権限の下では、番号も記録も、本人の承認の証明にならない。一覧（claude agents --json）に出ない会話は見えない。
終了：0 通った ／ 2 起こさない（何もしていない） ／ 3 起こした後の確かめが外れた（人が見る）。
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import secrets
import shlex
import subprocess
import sys
import time
import tomllib
import uuid

ROLES = ("P", "T", "N", "V", "K")
MARK = re.compile(r"^\s*[【(（\[]?([PTNVK])(?![a-zA-Z])")
ROW = re.compile(r"\|\s*\d{4}-\d{2}-\d{2}\s*\|\s*([^|]*?)\s*\|\s*([0-9]{6,20})\s*\|\s*")
PROJECT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "profiles", "basilisk-cupy", "project.toml")


class Refuse(Exception):
    pass


class Unreadable(Refuse):
    """承認の表に、読めない字が在る。"""


def listing(claude: str, place: str) -> list[tuple[str, int]]:
    """(役, pid) の一覧。場所の中の、役の分からない会話が 1 つでも在れば止まる。場所の外でも、役の頭の名は数える。"""
    try:
        p = subprocess.run([claude, "agents", "--json"], capture_output=True, text=True, timeout=35, cwd=place)
        rows = json.loads(p.stdout) if p.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        rows = None
    if not isinstance(rows, list):
        raise Refuse("会話の一覧が読めない")
    out, root = [], os.path.realpath(place)
    for r in rows:
        try:
            cwd, name, pid = os.path.realpath(r["cwd"]), r.get("name") or "", int(r["pid"])
            m = MARK.match(name)
        except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
            raise Refuse("会話の一覧に、形の分からない行が在る") from None
        inside = cwd == root or cwd.startswith(root + os.sep)
        if m:
            out.append((m[1], pid))
        elif inside:
            raise Refuse("5 役の場所に、役の分からない会話が在る")
    return out


def alive(pid: int) -> bool:
    if pid <= 0:
        return True                                   # 形の分からない番号は、生きている扱い
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except (OSError, OverflowError):
        return True
    return True


# 承認の表のファイルに在ってはいけない物。読み方を推し量らず、1 つでも在ればどの行も承認にしない。
UNREADABLE = re.compile(r"<|```|~~~|(?m:^)[^\S\n]|[\r\v\f\x1c\x1d\x1e\x85\u2028\u2029]")


# 承認として読んでよいファイルの形：見出し 1 行、地の文と空行、表 1 つ（見出し行・区切り・3 欄の行）、後ろは空行だけ。
HEADER, SEPARATOR = "| 日付 | 決め | 元 |", "| --- | --- | --- |"
CELLS = re.compile(r"\|[^|]*\|[^|]*\|[^|]*\|")
PLAIN = re.compile(r"(?![-#|>+*=_:!\\{\[\]$]|\d+[.)])[^$\[\]]+")   # 地の文：塊を開き得る字で始まらない


def misshapen(text: str) -> int:
    """形を外れた最初の行の番号。外れが無ければ 0。"""
    lines = text.split("\n")
    if not lines[0].startswith("# "):
        return 1
    i = 1
    while i < len(lines) and lines[i] != HEADER:
        if lines[i] and not PLAIN.fullmatch(lines[i]):
            return i + 1
        i += 1
    if lines[i - 1] or lines[i:i + 2] != [HEADER, SEPARATOR]:   # 表の前は空行、後は区切り
        return i + 1
    i += 2
    while i < len(lines) and CELLS.fullmatch(lines[i]):
        i += 1
    return next((j + 1 for j in range(i, len(lines)) if lines[j]), 0)


def table(decisions: str, everything: bool = False) -> list[tuple[str, str]]:
    """decisions.md の、3 欄がそろい、元の欄が番号だけの行の (決め, 番号)。

    注が触れた行と、囲みと判定した行は読まない。everything は番号を「使った」にする側で、行そのものと注を除いた行の両方から拾う。
    """
    try:
        with open(decisions, encoding="utf-8", newline="") as f:
            as_written = f.read()                       # 1 度だけ読む：断りと行の読みが、同じ中身を見る
    except (OSError, ValueError):
        raise Refuse("decisions.md が読めない") from None
    text = as_written.replace("\r\n", "\n").replace("\r", "\n")
    bad = None if everything else UNREADABLE.search(as_written)   # 「使った」にする側は、止めずに全部拾う
    if bad:
        raise Unreadable(f"表に読めない字が在る（decisions.md の {as_written.count(chr(10), 0, bad.start()) + 1} 行め）")
    at = 0 if everything else misshapen(text)
    if at:
        raise Unreadable(f"表の形が違う（decisions.md の {at} 行め）")
    # main と同じ注の除去・囲みの読みを上限とし、元の行でも確かめる。
    raw = text
    # 注の在った行には、消さずに印を残す
    text = re.sub(r"<!--.*?(-->|\Z)", lambda m: "\0" + "\n\0" * m[0].count("\n"), text, flags=re.S)
    rows, fence = [], ""
    for line in text.splitlines():
        mark = re.match(r"(\s*)(`{3,}|~{3,})(.*)", line)
        if fence:                                         # 閉じは、同じ字で開き以上の長さ、後ろに字が無い行
            if mark and len(mark[1]) <= 3 and mark[2].startswith(fence) and not mark[3].strip("\0 \t"):
                fence = ""
            continue
        if mark and not (mark[2][0] == "`" and "`" in mark[3]):
            fence = mark[2]
            continue
        m = None if "\0" in line else ROW.fullmatch(line)
        if m:
            rows.append((m[1], m[2]))
    eligible = set(rows)
    text = raw
    # 注と囲みの解釈が食い違っても、注に触れた元の行は採らない。
    marked = re.sub(r"<!--.*?(?:-->|\Z)", lambda m: "\0" + "\n\0" * m[0].count("\n"), text, flags=re.S)
    rows, fence, comment, indent = [], "", False, 0
    for line, guarded in zip(text.split("\n"), marked.split("\n"), strict=True):
        # 囲みの中の注はただの字。閉じには空白以外を許さない。
        mark = re.match(r" {0,3}(`{3,}|~{3,})(.*)", line)
        if fence:
            if indent and line.strip(" \t") and len(line) - len(line.lstrip(" ")) < indent:
                break                     # 字下げした囲みの終わりがあいまい：ここから後は承認にしない（「使った」には下で拾う）
            if mark and mark[1].startswith(fence) and not mark[2].strip(" \t"):
                fence = ""
            continue
        if not comment and mark and not (mark[1][0] == "`" and "`" in mark[2]):
            fence, indent = mark[1], len(line) - len(line.lstrip(" "))
            continue
        if comment or "<!--" in line:
            pos = 0
            while True:
                token = "-->" if comment else "<!--"
                i = line.find(token, pos)
                if i < 0:
                    break
                comment = not comment
                pos = i + len(token)
            continue
        m = None if "\0" in guarded else ROW.fullmatch(line)
        if (m and (m[1],m[2]) in eligible and line.splitlines()==[line]):
            rows.append((m[1], m[2]))
    if not everything:
        return rows
    # 受理した全行を必ず含め、隠された番号も消費する。
    seen = set(rows)
    cuts = (r"<!--.*?(-->|$)", r"^.*?-->")
    for source in (raw, re.sub(r"<!--.*?(?:-->|\Z)", "", raw, flags=re.S)):
        for line in source.splitlines():
            for candidate in (line, *(re.sub(c, "", line) for c in cuts)):
                for match in ROW.finditer(candidate):
                    seen.add((match[1], match[2]))
    return sorted(seen)


def approved(decisions: str, number: str, words: str) -> None:
    if not re.fullmatch(r"[0-9]{6,20}", number or ""):
        raise Refuse("承認の番号の形が違う")
    if (words, number) not in table(decisions):
        raise Refuse(f"番号 {number} の「{words}」の承認の行が無い")


def use_number(state: str, number: str) -> None:
    os.makedirs(os.path.join(state, "used"), mode=0o700, exist_ok=True)
    try:
        os.close(os.open(os.path.join(state, "used", number), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    except FileExistsError:
        raise Refuse(f"承認の番号 {number} は使った物") from None


def used(state: str, number: str) -> bool:
    return os.path.lexists(os.path.join(state, "used", number))


def save(state: str, role: str, data: dict) -> None:
    tmp = os.path.join(state, f"{role}.json.new")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, os.path.join(state, f"{role}.json"))


def wanted(role: str) -> tuple[str, str, str]:
    """(題, モデル, 深さ)。正本の project.toml から。"""
    try:
        with open(PROJECT, "rb") as f:
            row = tomllib.load(f)["roles"][role.lower()]
        return "【" + row["title"].replace(" ", "") + "】", str(row["model"]), str(row["effort"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise Refuse("project.toml が読めない") from None


def command(a, role: str, session: str) -> list[str]:
    title, model, effort = wanted(role)
    try:
        with open(os.path.join(os.path.dirname(PROJECT), "engines.toml"), "rb") as f:
            template = tomllib.load(f)["prompts"]["start"]
        prompt = template.format(title=title, instructions="CLAUDE.md")
    except (OSError, KeyError, ValueError, TypeError, AttributeError) as e:
        raise Refuse("共通の起動指示が読めない") from e
    if not prompt.strip():
        raise Refuse("共通の起動指示が空")
    inner = [a.claude, "--session-id", session, "--name", title, "--model", model, "--effort", effort,
             "--remote-control", title, prompt]
    return [a.tmux, "new-session", "-d", "-s", f"crest-main-{role}", "-c", a.place, shlex.join(inner)]


def answered(path: str) -> set[str]:
    """会話の記録の、主の応答の版。読めない行は飛ばす。"""
    seen: set[str] = set()
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    o = json.loads(line)
                    if o["type"] == "assistant" and not o.get("isSidechain"):
                        model = o["message"]["model"]
                        if isinstance(model, str) and model != "<synthetic>":
                            seen.add(model)
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
    except OSError:
        pass
    return seen


def check_start(a, role: str) -> None:
    """起こしてよいかの確かめ（何も書かない）。"""
    if os.path.lexists(os.path.join(a.state, f"{role}.hold")):
        raise Refuse(f"{role} は、わざと止めた役")
    approved(a.decisions, a.approval, f"役の起動：{role}")
    if used(a.state, a.approval):
        raise Refuse(f"承認の番号 {a.approval} は使った物")
    if not all(os.path.isfile(p) and os.access(p, os.X_OK) for p in (a.claude, a.tmux)):
        raise Refuse("claude か tmux の道が、実行できるファイルでない")
    if any(r == role for r, _ in listing(a.claude, a.place)):
        raise Refuse(f"{role} の会話が一覧に在る")
    try:
        with open(os.path.join(a.state, f"{role}.json"), encoding="utf-8") as f:
            pid = int(json.load(f)["pid"])
    except (OSError, KeyError, TypeError, ValueError, OverflowError):
        raise Refuse(f"{role} の前の会話の記録が無いか読めない（止まったと確かめられない）") from None
    if alive(pid):
        raise Refuse(f"{role} の前の会話の処理が残っている（止まったと確かめられない）")


def held_word(path: str) -> str:
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    except (OSError, ValueError):
        return ""


def hold_role(a, role: str) -> int:
    path = os.path.join(a.state, f"{role}.hold")
    word = secrets.token_hex(4)                          # 打ち直しのたびに替える（出ていた戻しの承認は通らなくなる）
    tmp = f"{path}.{os.getpid()}.new"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(word)
    os.replace(tmp, path)
    print(f"== {role} を、起こさない役にした。戻す承認の字：役を戻す：{role}（止め {word}）")
    return 0


def retire(a, role: str) -> None:
    """止める前の起動と戻しの番号を、全部「使った」扱いにする。できなければ戻さない。"""
    start_word = f"役の起動：{role}"
    for w, number in table(a.decisions, everything=True):
        if (w == start_word or w.startswith(f"役を戻す：{role}")) and not used(a.state, number):
            try:
                use_number(a.state, number)
            except OSError:
                raise Refuse(f"番号 {number} を使った扱いにできないので、戻さない") from None


def release_role(a, role: str) -> int:
    path = os.path.join(a.state, f"{role}.hold")
    if not os.path.lexists(path):
        raise Refuse(f"{role} は、止めた役でない")
    word = held_word(path)
    if not re.fullmatch(r"[0-9a-f]{8}", word):
        raise Refuse(f"{role} の止めの合図が読めない（hold を打ち直す）")
    words = f"役を戻す：{role}（止め {word}）"
    try:
        approved(a.decisions, a.approval, words)
    except Unreadable:                                   # 断る時も、今拾える番号は後で使えないようにする
        retire(a, role)
        raise
    if used(a.state, a.approval):
        raise Refuse(f"承認の番号 {a.approval} は使った物")
    retire(a, role)
    released = f"{path}.released-{a.approval}"
    os.rename(path, released)
    if held_word(released) != word:                       # 戻している間に hold が打たれた
        if not os.path.lexists(path):
            os.rename(released, path)
        raise Refuse(f"{role} は、戻している間に止め直された")
    print(f"== {role} を戻した")
    return 0


def start(a, role: str) -> int:
    session = str(uuid.uuid4())
    cmd = command(a, role, session)
    _, model, effort = wanted(role)
    use_number(a.state, a.approval)
    record = dict(pid=0, approval=a.approval, at=int(time.time()), model=model, effort=effort)
    save(a.state, role, record)                          # 起こした後に分からなくなっても、次を起こさない
    try:
        ok = subprocess.run(cmd, capture_output=True, text=True, timeout=60, cwd=a.place).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        ok = False
    if not ok:
        print(f"=== 起こせたか分からない（{role}）。人が見る ===")
        return 3
    try:
        return confirm(a, role, session, record, model)
    except (OSError, ValueError, KeyError, TypeError, Refuse, subprocess.SubprocessError) as e:
        print(f"=== {role} 起動後の失敗。止めていない：{e}")
        return 3


def confirm(a, role, session, record, model):
    pids, seen = None, set()
    deadline = time.monotonic() + a.wait
    while True:
        try:
            pids = [pid for r, pid in listing(a.claude, a.place) if r == role]
        except Refuse:
            pids = None
        seen = answered(os.path.join(a.transcripts, f"{session}.jsonl"))
        if (pids and seen) or time.monotonic() >= deadline:
            break
        time.sleep(1)
    save(a.state, role, dict(record, seen=sorted(seen)))
    if pids is None:
        print(f"=== {role} を起こした後の一覧が読めない（本数は分からない）。止めていない。人が見る ===")
    elif len(pids) != 1:
        print(f"=== {role} の会話が {len(pids)} 本見える。止めていない。人が見る ===")
    elif not seen:
        print(f"=== {role} の実際の版が読めない。止めていない。人が見る ===")
    elif seen != {model}:
        print(f"=== {role} の版が違う（指定 {model}／実際 {', '.join(sorted(seen))}）。止めていない。人が止める ===")
    else:
        save(a.state, role, dict(record, pid=pids[0], seen=sorted(seen)))
        print(f"== {role} を起こした（1 本、版 {model}）")
        return 0
    return 3


def run(a) -> int:
    role = a.role
    if a.verb == "check":
        guard(a)
        print("担当の条件は起動可（印・記録の変更なし。承認・既存会話は別途確認）")
        return 0
    os.makedirs(a.state, mode=0o700, exist_ok=True)
    if a.verb == "hold":                                  # 止めるのは錠を待たない
        return hold_role(a, role)
    with open(os.path.join(a.state, "lock"), "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refuse("ほかの起こしが動いている") from None
        if a.verb == "release":
            return release_role(a, role)
        if a.verb == "adopt":
            pids = [p for r, p in listing(a.claude, a.place) if r == role]
            if len(pids) != 1 or not alive(pids[0]):
                raise Refuse(f"{role} の会話が、ちょうど 1 つ動いていない")
            record = os.path.join(a.state, f"{role}.json")
            if os.path.lexists(record):
                try:
                    with open(record, encoding="utf-8") as f:
                        known = int(json.load(f)["pid"]) > 0
                except (OSError, KeyError, TypeError, ValueError, OverflowError):
                    known = False
                if not known:
                    raise Refuse(f"{role} の記録が「分からない」か読めない（人が確かめて、記録を片づける）")
            save(a.state, role, dict(pid=pids[0], approval=None, at=int(time.time())))
            print(f"== {role} の今の会話を記録した")
            return 0
        check_start(a, role)
        if a.verb == "plan":
            print(shlex.join(command(a, role, "<起こす時に決める>")))
            return 0
        from contextlib import ExitStack
        with ExitStack() as stack:
            guard(a,stack)
            return start(a,role)


def guard(a,stack=None,run=None,proc="/proc"):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import writer_guard
    work = os.path.realpath(a.mark_work or a.place)
    if not os.path.isdir(work) or not os.path.isdir(a.place):
        raise Refuse("起動場所または印の場所が無い（--mark-work を確認）")
    try:
        if not os.path.samefile(a.place, work) and any(
                os.path.lexists(os.path.join(a.place,name)) for name in (".arh-env",".arh-engine")):
            raise Refuse("起動場所に担当記録があるため別の --mark-work は使用不可")
        if stack is not None:
            stack.enter_context(writer_guard.exclusive(work))
        writer_guard.check_claude(work, run or subprocess.run, proc)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError,
            writer_guard.Denied, writer_guard.role.Stop) as e:
        raise Refuse(f"担当権限が確認できない（--mark-work を確認）：{e}") from e


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="role_start.py")
    ap.add_argument("verb", choices=("adopt", "hold", "release", "plan", "check", "start"))
    ap.add_argument("role", choices=ROLES)
    ap.add_argument("--mark-work", help="envmark の --work と同じ場所。省略時は --place")
    ap.add_argument("--approval", default="")
    for name in ("state", "place", "claude", "tmux", "transcripts", "decisions"):
        ap.add_argument(f"--{name}", required=name=="place")
    ap.add_argument("--wait", type=int, default=180, help="起こした後に確かめを待つ秒数")
    a = ap.parse_args(argv)
    if a.verb != "check":
        for name in ("state","claude","tmux","transcripts","decisions"):
            if getattr(a,name) is None:
                ap.error(f"--{name} が必要")
    os.umask(0o077)
    try:
        return run(a)
    except Refuse as e:
        print(f"=== 起こさない：{e} ===")
        return 2


if __name__ == "__main__":
    sys.exit(main())
