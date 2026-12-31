#!/usr/bin/env python3
"""主が Codex CLI を、参考意見の副として 1 問だけ呼ぶ道具（#345 の第 1 段）。hook には触れない。設計は docs/codex-helper.md。

    python3 -I codex_ask.py --repo <手元のクローン> --commit <40 桁> --path <道> [--path …] --question <問いのファイル>
        --ticket <repo>#<番号> --now <研究の main の docs/now.md> --decisions <同 docs/decisions.md> --approval <番号>
        --leakcheck <道> --leak-local <道> --codex <道> --codex-home <置き場> --state <記録の置き場> [--dry-run]

送るのは、公開の main に在るファイル（道具が git から自分で取り出す）と、短い問いと、固定の前置きだけ。
どの確かめも、外れるか読めなければ送らない。承認の行（「外へ送る：Codex」）が無ければ呼ばない。
限り：問いの文の言い換えは止められない。手元の git の参照は、同じ権限の者が書き換えられる。
終了：0 通った ／ 2 送らない ／ 3 送った後に答えが取れない。
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import plan  # noqa: E402

PUBLIC = re.compile(r"https://github\.com/t0m0h1r0/(ccd-two-phase|ai-research-harness)(\.git)?")
LIMIT_FILES, LIMIT_QUESTION, LIMIT_LINES = 100_000, 1000, 10
PREAMBLE = ("渡した本文だけを根拠に、問い 1 つに日本語で答える。足りなければ足りないと返す。道具の実行・計算・副の起動・"
            "追加のファイルの参照はしない。これは参考意見で、判定ではない。結論、根拠、確かめていない事を分けて書く。\n")
# 引き渡しの台本の指定を写した物。実際に効くかは、本物を呼んで確かめるまで分からない。
CODEX_ARGS = ["exec", "--ephemeral", "--ignore-user-config", "--skip-git-repo-check", "--sandbox", "read-only",
              "--web-search", "disabled", "--no-subagents", "--disable", "shell_tool", "--disable", "unified_exec",
              "-o", "result.txt", "-"]


class Refuse(Exception):
    pass


def read(path: str, what: str) -> str:
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        raise Refuse(f"{what}が読めない") from None


def lists(now: str) -> tuple[list[str], set[str]]:
    """(読まない物の名, Codex に渡してよい票)。どちらも docs/now.md の行。"""
    names, tickets = [], set()
    for line in now.splitlines():
        cells = [c.strip() for c in line.split("｜")]
        if line.startswith("- 読まない物｜") and len(cells) >= 2:
            names.append(cells[1].strip("`* ").lower())
        elif line.startswith("- Codex に渡してよい票｜") and len(cells) >= 2:
            tickets.add(cells[1])
    if not names or not all(names):
        raise Refuse("読まない物の一覧が読めない")
    return names, tickets


def approved(decisions: str, number: str) -> None:
    for line in decisions.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if line.startswith("|") and re.fullmatch(r"[0-9]{6,20}", number) and cells[-1] == number and "外へ送る：Codex" in line:
            return
    raise Refuse("外へ送る承認の行が無い")


def git(repo: str, *args: str) -> bytes:
    p = subprocess.run(["git", "--no-optional-locks", "--no-replace-objects", "-C", repo, *args],
                       capture_output=True, timeout=60)
    if p.returncode != 0:
        raise Refuse(f"git の読みが通らない（{args[0]}）")
    return p.stdout


def files(a, names: list[str]) -> list[tuple[str, str]]:
    url = git(a.repo, "config", "--get", "remote.origin.url").decode().strip()
    if not PUBLIC.fullmatch(url):
        raise Refuse("origin が公開のリポジトリでない")
    if not re.fullmatch(r"[0-9a-f]{40}", a.commit):
        raise Refuse("commit は 40 桁で書く")
    git(a.repo, "merge-base", "--is-ancestor", a.commit, "refs/remotes/origin/main")
    out, total = [], 0
    for path in a.path:
        if path.startswith(("/", "-", ":")) or ".." in path.split("/") or any(n in path.lower() for n in names):
            raise Refuse(f"渡せない道（{path}）")
        row = git(a.repo, "ls-tree", a.commit, "--", path).decode().split()
        if len(row) < 4 or row[0] not in ("100644", "100755") or row[1] != "blob":
            raise Refuse(f"ふつうのファイルでない（{path}）")
        data = git(a.repo, "cat-file", "blob", row[2])
        total += len(data)
        if total > LIMIT_FILES or b"\0" in data:
            raise Refuse("大きすぎるか、字でない")
        try:
            out.append((path, data.decode("utf-8")))
        except UnicodeDecodeError:
            raise Refuse(f"字でない（{path}）") from None
    return out


def question(path: str, names: list[str]) -> str:
    q = read(path, "問い").strip()
    if not q or len(q) > LIMIT_QUESTION or len(q.splitlines()) > LIMIT_LINES:
        raise Refuse(f"問いは 1〜{LIMIT_LINES} 行、{LIMIT_QUESTION} 字まで")
    if any(n in q.lower() for n in names) or re.search(r"(^|[^A-Za-z0-9_.])/(root|home|opt|etc|tmp|srv|var)/", q):
        raise Refuse("問いに、読まない物の名か内部の道が在る")
    return q


def leak(a, path: str) -> None:
    p = subprocess.run([sys.executable, "-I", a.leakcheck, "--local", a.leak_local, "text", path],
                       capture_output=True, text=True, timeout=120)
    try:
        r = json.loads(p.stdout)
        clean = p.returncode == 0 and r["findings"] == [] and re.search(r"[1-9][0-9]* 件", r["local_forbidden"])
    except (ValueError, KeyError, TypeError):
        clean = False
    if not clean:
        raise Refuse("漏えいの検査が通らない（指摘か、検査できない）")


def run(a) -> int:
    now = read(a.now, "now.md")
    names, tickets = lists(now)
    approved(read(a.decisions, "decisions.md"), a.approval)
    if a.ticket not in tickets:
        raise Refuse("この票は、渡してよい票の一覧に無い")
    body = files(a, names)
    q = question(a.question, names)
    text = PREAMBLE + "".join(f"\n===== {p}（{a.commit}）=====\n{t}\n" for p, t in body) + f"\n===== 問い =====\n{q}\n"
    os.makedirs(a.state, mode=0o700, exist_ok=True)
    with open(os.path.join(a.state, "lock"), "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refuse("ほかの Codex の副が動いている") from None
        if plan.helpers(os.path.expanduser("~"), time.time()):
            raise Refuse("Claude の副が動いている印が在る（副は全部で同時 1 体）")
        job = tempfile.mkdtemp(prefix="job.", dir=a.state)
        sent = os.path.join(job, "input.txt")
        with open(sent, "w", encoding="utf-8") as f:
            f.write(text)
        leak(a, sent)
        entry = dict(at=int(time.time()), ticket=a.ticket, commit=a.commit, paths=a.path,
                     sha256=hashlib.sha256(text.encode()).hexdigest(), job=os.path.basename(job))
        if a.dry_run:
            print(f"== 送らずに止める（--dry-run）：{sent}")
            return 0
        log = os.path.join(a.state, "log.jsonl")

        def note(**kw):
            with open(log, "a", encoding="utf-8") as f:
                f.write(json.dumps(dict(entry, **kw), ensure_ascii=False) + "\n")

        note(event="send")                                   # 送る前に記録する
        env = {"PATH": "/usr/bin:/bin", "HOME": job, "CODEX_HOME": a.codex_home, "LANG": "C.UTF-8"}
        try:
            with open(sent, "rb") as f:
                code = subprocess.run([a.codex, *CODEX_ARGS], stdin=f, cwd=job, env=env, capture_output=True,
                                      timeout=600, pass_fds=(lock.fileno(),)).returncode
        except (OSError, subprocess.TimeoutExpired):
            code = -1
        result = os.path.join(job, "result.txt")
        ok = code == 0 and os.path.isfile(result) and os.path.getsize(result) > 0
        note(event="done", code=code, result=ok)
        with open(log, encoding="utf-8") as f:
            uses = sum(1 for line in f if '"event": "send"' in line)
        if not ok:
            print(f"=== 答えが取れない（終了 {code}）。記録：{job} ===")
            return 3
        print(f"== 参考の答え（判定に数えない）：{result}\n== これまでに送った回数：{uses}（やめる条件は設計の 1 枚）")
        return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="codex_ask.py")
    for name in ("repo", "commit", "question", "ticket", "now", "decisions", "approval",
                 "leakcheck", "leak-local", "codex", "codex-home", "state"):
        ap.add_argument(f"--{name}", required=True)                            # 既定の道を持たない
    ap.add_argument("--path", action="append", required=True)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    os.umask(0o077)
    try:
        return run(a)
    except Refuse as e:
        print(f"=== 送らない：{e} ===")
        return 2


if __name__ == "__main__":
    sys.exit(main())
