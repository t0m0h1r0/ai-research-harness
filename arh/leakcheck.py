"""公開の前の漏えいの検査（#17。読み取りだけ）。

  python3 -m arh.leakcheck text [FILE|-]          投稿の前の本文（Issue・PR・コメント）
  python3 -m arh.leakcheck files PATH...           試験のログ・出力のファイル
  python3 -m arh.leakcheck push [--range A..B]     これから push するコミット（既定：どのリモートにも無いコミット）
  python3 -m arh.leakcheck history [--rev REV] [--max N]   公開済みの履歴（件数と種類だけ）
  共通：--local FILE（禁止の値の一覧。既定 ~/.config/arh/leak-local.toml、無くてもよい）

規則は arh/leak_rules.toml（public。規則の形だけ）。禁止の値そのもの（ホスト名・作業の根のパスなど）は、
リポジトリの外のローカルの設定に置く：
    forbidden = ["<禁止の値>", ...]
ホストの名前（socket.gethostname）は、ローカルの設定が無くても検査する。ただし一般の語と同じ名前がありうるので、
アドレスの形（`@<ホスト名>`、`<ホスト名>.localdomain`・`.local`・`.lan`・`.internal`・`.home`）だけで検出する（規則 hostname）。

出力は、検出した場所（ファイル・行・コミットの短いハッシュ・欄）と規則の名前だけ。**検出した値を写さない。**
終了の状態：0 = 検出なし、1 = 検出あり、2 = 検査できない（規則・設定・git・ファイルの誤り）。
読み取りだけ：ファイル・リポジトリ・GitHub に書かない。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import socket
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from typing import Iterable

RULES_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "leak_rules.toml")
DEFAULT_LOCAL = "~/.config/arh/leak-local.toml"
MAX_FILE_BYTES = 20 << 20


class CheckError(Exception):
    """検査できない（終了の状態 2）。"""


@dataclass(frozen=True)
class Rule:
    name: str
    rx: re.Pattern
    allow: tuple[re.Pattern, ...] = ()

    def hits(self, text: str) -> int:
        n = 0
        for m in self.rx.finditer(text):
            if not any(a.search(m.group(0)) for a in self.allow):
                n += 1
        return n


@dataclass(frozen=True)
class Finding:
    where: str
    rule: str

    def to_dict(self) -> dict[str, str]:
        return {"where": self.where, "rule": self.rule}


# ---------------------------------------------------------------- 規則と設定

def load_rules(path: str = RULES_PATH) -> list[Rule]:
    try:
        with open(path, "rb") as f:
            d = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise CheckError(f"規則を読めない（{type(e).__name__}）") from None
    if d.get("schema_version") != 1 or not isinstance(d.get("rule"), list) or not d["rule"]:
        raise CheckError("規則の形が違う")
    rules = []
    for i, r in enumerate(d["rule"]):
        if not isinstance(r, dict) or set(r) - {"name", "pattern", "allow"} or "name" not in r or "pattern" not in r:
            raise CheckError(f"規則 {i + 1} 番目の形が違う")
        try:
            rules.append(Rule(str(r["name"]), re.compile(r["pattern"]),
                              tuple(re.compile(a) for a in r.get("allow", []))))
        except re.error:
            raise CheckError(f"規則 {r['name']} の正規表現が誤り") from None
    return rules


def load_forbidden(local: str | None) -> list[str]:
    """ローカルの禁止の値。明示の指定のファイルが無ければ誤り、既定の場所に無ければ空。"""
    path = os.path.expanduser(local or DEFAULT_LOCAL)
    if not os.path.exists(path):
        if local:
            raise CheckError("指定のローカルの設定が無い")
        vals = []
    else:
        try:
            with open(path, "rb") as f:
                d = tomllib.load(f)
        except (OSError, tomllib.TOMLDecodeError):
            raise CheckError("ローカルの設定を読めない") from None
        vals = d.get("forbidden", [])
        if not isinstance(vals, list) or not all(isinstance(v, str) for v in vals):
            raise CheckError("ローカルの設定の forbidden は文字列の一覧にする")
    return [v for v in vals if len(v) >= 3]


def forbidden_rule(values: list[str]) -> Rule | None:
    """ローカルの禁止の値：大文字と小文字を区別した、語の境界つきの一致。"""
    if not values:
        return None
    alts = "|".join(re.escape(v) for v in sorted(set(values), key=len, reverse=True))
    return Rule("forbidden-value", re.compile(rf"(?<![A-Za-z0-9_])(?:{alts})(?![A-Za-z0-9_])"))


def hostname_rule(host: str | None = None) -> Rule | None:
    host = socket.gethostname() if host is None else host
    host = host.split(".")[0]
    if not host or host == "localhost" or not re.fullmatch(r"[A-Za-z0-9-]{1,63}", host):
        return None
    h = re.escape(host)
    return Rule("hostname", re.compile(
        rf"(?<=@){h}(?![A-Za-z0-9-])|(?<![A-Za-z0-9-]){h}\.(?:localdomain|local|lan|internal|home)\b", re.I))


# ---------------------------------------------------------------- 検査

def scan_text(text: str, rules: list[Rule], where: str) -> list[Finding]:
    out = []
    for i, line in enumerate(text.splitlines(), start=1):
        for r in rules:
            if r.hits(line):
                out.append(Finding(f"{where}:{i}", r.name))
    return out


def _shown_path(p: str) -> str:
    """出力に出すパス：作業の場所の下なら相対、外なら名前だけ（内部の絶対パスを出さない）。"""
    rel = os.path.relpath(os.path.abspath(p))
    return rel if not rel.startswith("..") else os.path.basename(p)


def scan_files(paths: Iterable[str], rules: list[Rule]) -> list[Finding]:
    out = []
    for p in paths:
        try:
            if os.path.getsize(p) > MAX_FILE_BYTES:
                raise CheckError(f"大きすぎるファイル（{os.path.basename(p)}）")
            with open(p, "rb") as f:
                data = f.read()
        except OSError:
            raise CheckError(f"読めないファイル（{os.path.basename(p)}）") from None
        shown = _shown_path(p)
        if b"\0" in data[:8192]:
            out.append(Finding(shown, "binary-not-checked"))
            continue
        out += scan_text(data.decode("utf-8", "replace"), rules, shown)
    return out


def _git(args: list[str], cwd: str) -> str:
    try:
        p = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired):
        raise CheckError("git を実行できない") from None
    if p.returncode != 0:
        raise CheckError(f"git {args[0]} が失敗した")
    return p.stdout


AUTHOR_RULE = "commit-identity"


def identity_findings(c: str, field: str, name: str, email: str, rules: list[Rule]) -> list[Finding]:
    """作者・コミッターの欄：アドレスは許可の一覧（noreply）だけ。名前・アドレスに禁止の値が無いこと。"""
    out = []
    email_rule = next((r for r in rules if r.name == "email"), None)
    ok_email = email_rule is not None and email_rule.hits(email) == 0 and bool(email_rule.rx.fullmatch(email))
    if not ok_email:
        out.append(Finding(f"commit {c}:{field}-email", AUTHOR_RULE))
    for r in rules:
        if r.name != "email" and (r.hits(name) or r.hits(email)):
            out.append(Finding(f"commit {c}:{field}", r.name))
    return out


def scan_commits(commits: list[str], rules: list[Rule], cwd: str) -> list[Finding]:
    out = []
    for c in commits:
        short = c[:7]
        meta = _git(["show", "-s", "--format=%an%x00%ae%x00%cn%x00%ce%x00%B", c], cwd)
        parts = meta.split("\0", 4)
        if len(parts) < 5:
            raise CheckError("コミットの情報を読めない")
        an, ae, cn, ce, body = parts
        out += identity_findings(short, "author", an, ae, rules)
        out += identity_findings(short, "committer", cn, ce, rules)
        out += [Finding(f"commit {short}:message:{f.where.rsplit(':', 1)[1]}", f.rule)
                for f in scan_text(body, rules, "m")]
        diff = _git(["show", "--format=", "--unified=0", "--no-color", "--no-ext-diff", c], cwd)
        cur = "?"
        ln = 0
        for line in diff.splitlines():
            if line.startswith("+++ "):
                cur = line[6:] if line.startswith("+++ b/") else line[4:]
                continue
            m = re.match(r"^@@ -\d+(?:,\d+)? \+(\d+)", line)
            if m:
                ln = int(m.group(1))
                continue
            if line.startswith("+"):
                for r in rules:
                    if r.hits(line[1:]):
                        out.append(Finding(f"commit {short}:{cur}:{ln}", r.name))
                ln += 1
    return out


def unpushed(cwd: str, rng: str | None) -> list[str]:
    if rng:
        return _git(["rev-list", "--reverse", rng], cwd).split()
    return _git(["rev-list", "--reverse", "HEAD", "--not", "--remotes"], cwd).split()


def history(cwd: str, rev: str, max_n: int | None, rules: list[Rule]) -> dict:
    args = ["rev-list", rev] + ([f"--max-count={max_n}"] if max_n else [])
    commits = _git(args, cwd).split()
    found = scan_commits(commits, rules, cwd)
    by_rule: dict[str, int] = {}
    by_field: dict[str, int] = {}
    hit_commits = set()
    for f in found:
        by_rule[f.rule] = by_rule.get(f.rule, 0) + 1
        field = f.where.split(":", 1)[1].split(":")[0]
        kind = field if field in ("author", "committer", "author-email", "committer-email", "message") else "diff"
        by_field[kind] = by_field.get(kind, 0) + 1
        hit_commits.add(f.where.split(":")[0])
    return {"commits_checked": len(commits), "commits_with_findings": len(hit_commits),
            "findings_by_rule": dict(sorted(by_rule.items())), "findings_by_field": dict(sorted(by_field.items()))}


# ---------------------------------------------------------------- 入口

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python3 -m arh.leakcheck")
    p.add_argument("--local", help=f"禁止の値の一覧（既定 {DEFAULT_LOCAL}）")
    p.add_argument("--rules", default=RULES_PATH, help=argparse.SUPPRESS)
    p.add_argument("--repo", default=".", help="git のリポジトリ（push・history）")
    sub = p.add_subparsers(dest="mode", required=True)
    t = sub.add_parser("text")
    t.add_argument("file", nargs="?", default="-")
    fl = sub.add_parser("files")
    fl.add_argument("paths", nargs="+")
    ps = sub.add_parser("push")
    ps.add_argument("--range")
    hs = sub.add_parser("history")
    hs.add_argument("--rev", default="--remotes")
    hs.add_argument("--max", type=int)
    a = p.parse_args(argv)
    try:
        rules = load_rules(a.rules)
        for extra in (forbidden_rule(load_forbidden(a.local)), hostname_rule()):
            if extra:
                rules.append(extra)
        if a.mode == "text":
            if a.file == "-":
                text = sys.stdin.read()
            else:
                try:
                    with open(a.file, encoding="utf-8", errors="replace") as f:
                        text = f.read()
                except OSError:
                    raise CheckError("本文のファイルを読めない") from None
            found = scan_text(text, rules, "text")
        elif a.mode == "files":
            found = scan_files(a.paths, rules)
        elif a.mode == "push":
            found = scan_commits(unpushed(a.repo, a.range), rules, a.repo)
        else:
            rep = history(a.repo, a.rev, a.max, rules)
            print(json.dumps({"mode": "history", **rep}, ensure_ascii=False, indent=2))
            return 1 if rep["commits_with_findings"] else 0
    except CheckError as e:
        print(json.dumps({"mode": a.mode, "error": str(e)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps({"mode": a.mode, "findings": [f.to_dict() for f in found]}, ensure_ascii=False, indent=2))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
