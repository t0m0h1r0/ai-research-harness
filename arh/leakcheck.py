"""公開の前の漏えいの検査（#17。読み取りだけ）。

  python3 -m arh.leakcheck text [FILE|-]          投稿の前の本文（Issue・PR・コメント）
  python3 -m arh.leakcheck files PATH...           試験のログ・出力のファイル
  python3 -m arh.leakcheck push [--range A..B]     これから push するコミット（既定：どのリモートにも無いコミット）
  python3 -m arh.leakcheck pre-push                git の pre-push のフック（標準入力の ref の組を全て検査。枝・タグの名前、注釈つきタグの本文を含む）
  python3 -m arh.leakcheck history [--rev REV] [--max N]   公開済みの履歴（件数と種類だけ）
  共通：--local FILE（禁止の値の一覧。既定 ~/.config/arh/leak-local.toml、無くてもよい）

規則は arh/leak_rules.toml（public。規則の形だけ）。禁止の値そのもの（ホスト名・作業の根のパスなど）は、
リポジトリの外のローカルの設定に置く：
    forbidden = ["<禁止の値>", ...]
ホストの名前（socket.gethostname）は、ローカルの設定が無くても検査する。ただし一般の語と同じ名前がありうるので、
アドレスの形（`@<ホスト名>`、`<ホスト名>.localdomain`・`.local`・`.lan`・`.internal`・`.home`）だけで検出する（規則 hostname）。

出力は、検出した場所（ファイル・行・コミットの短いハッシュ・欄）と規則の名前だけ。**検出した値を写さない。**
ファイルの名前・枝の名前そのものが規則に当たる場合は、場所の表示を「伏せた名前 n」にする。
誤りの文にも、ファイルの名前・git の出力・例外の中身を入れない。一時のファイルを作らない。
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
    """ローカルの禁止の値：大文字と小文字を区別した、**部分の一致**（前後の文字で打ち消されない）。"""
    if not values:
        return None
    alts = "|".join(re.escape(v) for v in sorted(set(values), key=len, reverse=True))
    return Rule("forbidden-value", re.compile(alts))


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
    namer = Namer(rules)
    for n, p in enumerate(paths, start=1):
        try:
            if os.path.getsize(p) > MAX_FILE_BYTES:
                raise CheckError(f"{n} 番目のファイルが大きすぎる")
            with open(p, "rb") as f:
                data = f.read()
        except OSError:
            raise CheckError(f"{n} 番目のファイルを読めない") from None
        shown = namer.show(_shown_path(p), "")
        if b"\0" in data[:8192]:
            out.append(Finding(shown, BINARY_RULE))
            continue
        out += scan_text(data.decode("utf-8", "replace"), rules, shown)
    return out + namer.found


def _git(args: list[str], cwd: str) -> str:
    try:
        p = subprocess.run(["git", *args], cwd=cwd, capture_output=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired):
        raise CheckError("git を実行できない") from None
    if p.returncode != 0:
        raise CheckError(f"git {next((a for a in args if not a.startswith('-') and '=' not in a), '')} が失敗した")
    return p.stdout.decode("utf-8", "replace")  # UTF-8 でない内容も、置き換えて検査する


AUTHOR_RULE = "commit-identity"
BINARY_RULE = "binary-not-checked"


class Namer:
    """場所の表示に使う名前。規則に当たる名前は伏せ、名前そのものの検出を記録する。"""

    def __init__(self, rules: list[Rule]):
        self.rules, self.hidden, self.found = rules, {}, []

    def show(self, name: str, where_prefix: str) -> str:
        hits = [r.name for r in self.rules if r.hits(name)]
        if not hits:
            return name
        if name not in self.hidden:
            self.hidden[name] = f"<伏せた名前 {len(self.hidden) + 1}>"
            for h in hits:
                self.found.append(Finding(f"{where_prefix}{self.hidden[name]}:name", h))
        return self.hidden[name]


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
    namer = Namer(rules)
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
        diff = _git(["-c", "core.quotePath=false", "show", "--format=", "--unified=0", "--no-color",
                     "--no-ext-diff", "--no-textconv", "--no-renames", c], cwd)
        cur = "?"
        ln = 0
        in_header = False
        for line in diff.splitlines():
            if line.startswith("diff --git "):
                in_header, cur = True, "?"
                continue
            if in_header:
                if line.startswith("+++ "):
                    raw = line[6:] if line.startswith("+++ b/") else line[4:]
                    if raw != "/dev/null":
                        cur = namer.show(raw, f"commit {short}:")
                    continue
                m = re.match(r"^Binary files (?:a/)?(.+?) and (?:b/)?(.+) differ$", line)
                if m:
                    target = m.group(2) if m.group(2) != "/dev/null" else m.group(1)
                    out.append(Finding(f"commit {short}:{namer.show(target, f'commit {short}:')}", BINARY_RULE))
                    continue
                if line.startswith("@@"):
                    in_header = False
                else:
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
    return out + namer.found


ZERO = "0" * 40


def pre_push(stdin_text: str, rules: list[Rule], cwd: str) -> list[Finding]:
    """pre-push のフックの標準入力（<local ref> <local sha> <remote ref> <remote sha>）の全ての組を検査する。"""
    out: list[Finding] = []
    namer = Namer(rules)
    commits: list[str] = []
    for i, line in enumerate(stdin_text.splitlines(), start=1):
        parts = line.split()
        if not parts:
            continue
        if len(parts) != 4 or not all(re.fullmatch(r"[0-9a-f]{40,64}", x) for x in (parts[1], parts[3])):
            raise CheckError(f"フックの入力の {i} 行目の形が違う")
        lref, lsha, rref, rsha = parts
        if set(lsha) == {"0"}:
            continue  # 削除の push
        for ref in (lref, rref):
            namer.show(ref, "ref:")
        if _git(["cat-file", "-t", lsha], cwd).strip() == "tag":
            tag = _git(["cat-file", "-p", lsha], cwd)
            head, _, body = tag.partition("\n\n")
            m = re.search(r"^tagger (.*) <([^>]*)>", head, re.M)
            if m:
                out += identity_findings(lsha[:7], "tagger", m.group(1), m.group(2), rules)
            out += [Finding(f"tag {lsha[:7]}:message:{f.where.rsplit(':', 1)[1]}", f.rule)
                    for f in scan_text(body, rules, "m")]
            lsha = _git(["rev-parse", f"{lsha}^{{commit}}"], cwd).strip()
        rng = [lsha, "--not", "--remotes"] if set(rsha) == {"0"} else [f"{rsha}..{lsha}"]
        for c in _git(["rev-list", "--reverse", *rng], cwd).split():
            if c not in commits:
                commits.append(c)
    return out + namer.found + scan_commits(commits, rules, cwd)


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

class _Parser(argparse.ArgumentParser):
    """引数の誤りの文に、引数の中身（値を含みうる）を出さない。"""

    def error(self, message):  # noqa: D401
        sys.stderr.write(json.dumps({"mode": None, "error": "引数の誤り（使い方は --help）"}, ensure_ascii=False) + "\n")
        raise SystemExit(2)


def main(argv: list[str] | None = None) -> int:
    p = _Parser(prog="leakcheck")
    p.add_argument("--local", help=f"禁止の値の一覧（既定 {DEFAULT_LOCAL}）")
    p.add_argument("--rules", default=RULES_PATH, help=argparse.SUPPRESS)
    p.add_argument("--repo", default=".", help="git のリポジトリ（push・pre-push・history）")
    p.add_argument("--allow-no-local", action="store_true",
                   help="push・pre-push で、ローカルの禁止の値の一覧が無くても検査を続ける（明示の指定だけ）")
    sub = p.add_subparsers(dest="mode", required=True, parser_class=_Parser)
    t = sub.add_parser("text")
    t.add_argument("file", nargs="?", default="-")
    fl = sub.add_parser("files")
    fl.add_argument("paths", nargs="+")
    ps = sub.add_parser("push")
    ps.add_argument("--range")
    sub.add_parser("pre-push")
    hs = sub.add_parser("history")
    hs.add_argument("--rev", default="--remotes")
    hs.add_argument("--max", type=int)
    try:
        a = p.parse_args(argv)
    except SystemExit as e:
        return int(e.code or 0)
    try:
        return _run(a)
    except CheckError as e:
        print(json.dumps({"mode": a.mode, "error": str(e)}, ensure_ascii=False), file=sys.stderr)
        return 2
    except Exception as e:  # 想定外の誤り：例外の中身（値を含みうる）を出さない
        print(json.dumps({"mode": a.mode, "error": f"想定外の誤り（{type(e).__name__}）"}, ensure_ascii=False),
              file=sys.stderr)
        return 2


def _run(a: argparse.Namespace) -> int:
    rules = load_rules(a.rules)
    forbidden = load_forbidden(a.local)
    for extra in (forbidden_rule(forbidden), hostname_rule()):
        if extra:
            rules.append(extra)
    note = (f"ローカルの禁止の値 {len(forbidden)} 件" if forbidden
            else "ローカルの禁止の値の一覧なし（ホストの名前と規則の形だけを検査した）")
    if not forbidden and a.mode in ("push", "pre-push") and not a.allow_no_local:
        # 公開の前の関門では、この計算機に固有の値の検査の未実施を「通す」にしない（R-SAFE-1）
        raise CheckError("ローカルの禁止の値の一覧が無い（--local で指定するか、--allow-no-local で明示して省く）")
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
    elif a.mode == "pre-push":
        found = pre_push(sys.stdin.read(), rules, a.repo)
    else:
        rep = history(a.repo, a.rev, a.max, rules)
        print(json.dumps({"mode": "history", "local_forbidden": note, **rep}, ensure_ascii=False, indent=2))
        return 1 if rep["commits_with_findings"] else 0
    print(json.dumps({"mode": a.mode, "local_forbidden": note, "findings": [f.to_dict() for f in found]},
                     ensure_ascii=False, indent=2))
    return 1 if found else 0


if __name__ == "__main__":
    # 推奨の起動：python3 -I <道具の絶対の場所>/arh/leakcheck.py …
    # （-I：カレントのディレクトリ・PYTHONPATH を読み込みの経路に入れない。検査される側が道具を差し替えられない）
    sys.exit(main())
