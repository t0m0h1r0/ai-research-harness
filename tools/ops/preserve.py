#!/usr/bin/env python3
"""v0.1 の保全（ai-research-harness #1、B 7454506851 の順 1、F 7454575507 の判断 1）：研究のホストにしか無い物を、
非公開のリポジトリの日付つきの場所に、追記だけで写す。

    python3 -I tools/ops/preserve.py [--dry-run] [--work <作業の場所>]

写す物（許す一覧だけ。ほかは写さない）：
  共通の恒久の指示   <作業の場所>/CLAUDE.md
  記憶              ~/.claude/projects/<作業の場所の名>/memory/*.md（索引を含む。リンク・通常のファイルでない物は止める）
  Claude の設定      ~/.claude/settings.json（許可・拒否・hook の結線。認証は入っていない作り）
  各役割の残す物     <作業の場所>/ の下の EXTRA の場所（各役割の申告 ai-research-harness #1、その 68 の 2）。文でない物・
                    5 MB を超える物・リンク・.git などは写さず、MANIFEST の skipped に理由と並べる
  定期の起動の一覧   --triggers <JSON>（定期の起動の一覧：名・時刻・文。その 68 の 3。list_triggers の結果をそのまま渡してよい：
                    識別を捨てて名・時刻・入り切り・文だけを残す。R4 (b)）
  取り直せる参考の実装 写さない。出所（取り直し先と先頭のコミット）だけを MANIFEST の sources に書く（git は走らせない）
写さない物：会話の履歴、認証の置き場（~/.claude/.credentials.json・gh の設定・トークンのファイル）、ローカルの禁止の値の一覧、
hook の本体と依存の版（GitHub に在る。MANIFEST に基盤の main の版だけを書く）。
GitHub の外の写し（その 68 の 5）：写した後に、同じ物を 1 つの書庫のファイル ~/arh-preserve-archive/<日時>.tar.gz（場所は
0700、ファイルは 0600、既に在れば作らない）にする。ユーザーがいつでもホストの外へ持ち出せる。

守り（F の 3 つの条件）
  1. 置き先は DEST に固定。写す直前に毎回、API で `private` と `visibility` を読み、非公開でなければ何も写さずに止まる。
     読んだ値は出力と MANIFEST に残す。公開の 2 つのリポジトリの名は、置き先に使えない（下で拒む）。
  2. 門は認証の形：ファイルの名（.credentials.json・*.env・*.pem・*.key・id_rsa など）と、中身の形（GitHub・Anthropic の
     トークン、鍵の見出し、Bearer、AWS の鍵、Slack のトークン、password・token・api_key などの代入、JWT、
     Authorization の見出し、URL の中の user:pass@）。1 つでも当たれば何も写さない（当たったファイルと規則の名だけを
     出す。値は出さない）。各ファイルは 1 回だけ読み（リンクはたどらない）、そのバイト列を門・SHA・書き込みに使い、
     コミットの前に置き先に書いた木をもう一度門と SHA で照らす。門の外：40 桁の 16 進だけの古い形のトークン（記憶に多い
     コミットの値と見分けられない）。
  3. 追記だけ：置き先の `snapshots/<UTC の日時>/` が既に在れば止まる。消さない・上書きしない。push は早送りだけ
     （拒まれたら止まる。--force は使わない）。
同じ中身なら写さない（v0.2.0-1、#1 F の順）：置き先の最新の写しの MANIFEST と、写す物の (名, SHA-256) の組が全て同じなら、
新しい写しも書庫のファイルも作らずに終わる（`=== PRESERVE SAME`）。MANIFEST の他の欄（読んだ日時・基盤の版・写さない物・
出所）の違いは見ない。--triggers を渡さない時は、無傷な一番新しい写し（最新が壊れていれば、その前の無傷な物）の triggers.json を引き継ぐ（同じく門を通す）：最新の写しだけを
戻す復元が、定期の起動の一覧を失わないため。--dry-run は置き先を取らないので、この 2 つは本番でだけ効く。
終了の値：0 = 写した・同じ中身で写さなかった（--dry-run は確かめが全て通った）、1 = 止まった（何も写していない）。
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from typing import Any, Callable

DEST = "t0m0h1r0/ai-research-preserve"
# 各役割の残す物（#1 の申告。作業の場所からの相対。* は 1 段の名の合わせ）。変えるのは申告と C・E の確かめの後
EXTRA = (
    # A 7454847301：参照解・比べの台本と記録、流れている段 1 の本の出力（PR に入るまで）
    "session-a/c195", "session-a/c3ref", "session-a/ref194", "session-a/scratch162", "session-a/scratch183",
    "session-a/jobs/cc2_job", "session-a/jobs/cc2_resume", "session-a/jobs/cc2_out.json",
    # B 7454536104：伏せた試しの記録、利用量の集計の台本、共通の恒久の指示の下書き
    "session-b/blindtest2", "session-b/usage_scan.py", "session-b/CLAUDE.md.draft",
    # C 7454840250：独立の確かめの模型、道具
    "session-c/tmpd/*.py", "session-c/bin",
    # E 7454840648：独立の再計算・変異の台本と出力、読みの仕様の写し
    "session-e/keep",
    # 共通の場所（B 7454844491）：参考の計算の場所とログ、役割を分ける前の始めの文 2 つ
    "ref/bas-run", "ref/*.log", "next_session_prompt.md", "pr-step4c1-gpu.md",
    # v0.5 の作業の紙（G 7489020594・F 7489029389）：役割ごとの短い紙。文だけ・門を通る
    "session-*/handover/now.md",
)
SOURCES_GIT = ("ref/TwoPhaseFlow", "ref/basilisk-C")      # 取り直せる参考の実装：出所だけ（B 7454844491）
SKIP_DIRS = {".git", "__pycache__", ".venv", "venv", "node_modules"}
MAX_FILE = 5 * 1024 * 1024
MAX_TOTAL = 64 * 1024 * 1024
ARCHIVE_DIR = "arh-preserve-archive"
PUBLIC = ("t0m0h1r0/ai-research-harness", "t0m0h1r0/basilisk-cupy", "t0m0h1r0/ccd-two-phase")   # 研究のリポジトリの新しい名も（その 131 の段 0）
DENY_NAMES = re.compile(r"(^|/)(\.credentials\.json|hosts\.yml|.*\.env|.*\.pem|.*\.key|id_(rsa|ed25519|ecdsa)(\.pub)?|"
                        r"\.netrc|\.git-credentials)$")
SECRET_SHAPES = {
    "github-token": re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"),
    "anthropic-key": re.compile(r"\bsk-ant-[A-Za-z0-9_-]{16,}"),
    "private-key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "bearer": re.compile(r"[Bb]earer\s+[A-Za-z0-9._~+/=-]{20,}"),
    "aws-key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "slack-token": re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}"),
    "password-assign": re.compile(r"(?i)\b(password|passwd|secret)\s*[:=]\s*['\"]?[^\s'\"]{6,}"),
    # C 7454676115 の軽微 1
    "token-assign": re.compile(r"(?i)\b(token|api[_-]?key|auth|cookie|credential)s?\s*[:=]\s*['\"]?[A-Za-z0-9._~+/=-]{16,}"),
    "jwt": re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\."),
    # E 7454690983 の軽微 2。40 桁の 16 進だけの古い形のトークンは、記憶に多いコミットの値と見分けられないので門の外（説明に書く）
    "authorization-header": re.compile(r"(?i)authorization\s*:\s*(token|basic)\s+[A-Za-z0-9._~+/=-]{8,}"),
    "url-credentials": re.compile(r"[a-z][a-z0-9+.-]*://[^\s/:@]+:[^\s/@]+@"),
}


class Stop(Exception):
    pass


def slug(work: str) -> str:
    """Claude Code の作業の場所ごとの記憶の場所の名（パスの / を - に）。"""
    return os.path.abspath(work).replace("/", "-")


def sources(work: str, home: str) -> list[tuple[str, str]]:
    """(写す元, 置き先の中の相対の名)。許す一覧だけ。"""
    out = [(os.path.join(work, "CLAUDE.md"), "CLAUDE.md"),
           (os.path.join(home, ".claude", "settings.json"), "claude/settings.json")]
    if os.path.isfile(os.path.join(work, ".arh-team")):            # 新しい体制の場所（team.py）：自動の記憶は切ってある。ホストの注意は残す
        return out + [(os.path.join(work, "HOST.md"), "HOST.md")]
    mem = os.path.join(home, ".claude", "projects", slug(work), "memory")
    if not os.path.isdir(mem) or os.path.islink(mem):
        raise Stop("記憶の場所が無いか、リンク")
    for n in sorted(os.listdir(mem)):
        p = os.path.join(mem, n)
        if not n.endswith(".md"):
            raise Stop(f"記憶の場所に .md でない物がある：{n}")
        out.append((p, f"memory/{n}"))
    return out


def extra(work: str) -> tuple[list[tuple[str, str]], list[dict]]:
    """EXTRA の場所の、写す候補 (元, extra/<相対>) と、写さない物 [{name, reason}]。リンクはたどらない。"""
    import glob
    files, skipped = [], []
    for pat in EXTRA:
        hits = sorted(glob.glob(os.path.join(work, pat))) if "*" in pat else [os.path.join(work, pat)]
        hits = [h for h in hits if os.path.lexists(h)]
        if not hits:
            skipped.append({"name": f"extra/{pat}", "reason": "無い"})
            continue
        for top in hits:
            for p in _walk(top, skipped, work):
                rel = os.path.relpath(p, work)
                st = os.lstat(p)
                if st.st_size > MAX_FILE:
                    skipped.append({"name": f"extra/{rel}", "reason": f"大きい（{st.st_size} バイト）"})
                    continue
                files.append((p, f"extra/{rel}"))
    return files, skipped


def _walk(top: str, skipped: list[dict], work: str):
    def note(p, why):
        skipped.append({"name": "extra/" + os.path.relpath(p, work), "reason": why})
    if os.path.islink(top):
        note(top, "リンク（たどらない）")
        return
    if os.path.isfile(top):
        yield top
        return
    for d, dirs, names in os.walk(top, followlinks=False):
        for x in sorted(dirs):
            if x in SKIP_DIRS or x.startswith("venv") or os.path.islink(os.path.join(d, x)):
                note(os.path.join(d, x), "写さない場所（.git・venv・リンクなど）")
        dirs[:] = sorted(x for x in dirs if not (x in SKIP_DIRS or x.startswith("venv") or os.path.islink(os.path.join(d, x))))
        for n in sorted(names):
            p = os.path.join(d, n)
            if os.path.islink(p) or not os.path.isfile(p):
                note(p, "リンクか通常のファイルでない")
                continue
            yield p


def source_of(path: str) -> dict:
    """git のクローンの出所（取り直し先と先頭のコミット）を、git を走らせずにファイルから読む。URL の中の認証の形は伏せる。"""
    import configparser
    g = os.path.join(path, ".git")
    out = {"path": path, "url": "読めない", "head": "読めない"}
    try:
        cp = configparser.ConfigParser(strict=False)
        cp.read(os.path.join(g, "config"), encoding="utf-8")
        url = cp.get('remote "origin"', "url", fallback="読めない")
        # 利用者の情報（@ の前）は形を問わず伏せる（トークンだけの形も：E 7455170485 の重要 1）。ほかの認証の形も
        url = re.sub(r"^([a-z][a-z0-9+.-]*://)[^/@\s]*@", r"\1<伏せた>@", url)
        out["url"] = "伏せた（認証の形）" if any(rx.search(url) for rx in SECRET_SHAPES.values()) else url
        with open(os.path.join(g, "HEAD"), encoding="utf-8") as f:
            head = f.read().strip()
        if head.startswith("ref: "):
            ref = head[5:]
            rp = os.path.join(g, ref)
            if os.path.isfile(rp):
                with open(rp, encoding="utf-8") as f:
                    head = f.read().strip()
            else:
                head = "読めない"
                with open(os.path.join(g, "packed-refs"), encoding="utf-8") as f:
                    for line in f:
                        if line.strip().endswith(" " + ref):
                            head = line.split()[0]
        out["head"] = head if re.fullmatch(r"[0-9a-f]{40}", head) else "読めない"
    except (OSError, configparser.Error):
        pass
    return out


def archive_place(home: str, stamp: str) -> str:
    """書庫のファイルの場所を、置き先の写しを取る前に確かめる（C・E の軽微：push の後に止まらないように）。"""
    d = os.path.join(home, ARCHIVE_DIR)
    os.makedirs(d, mode=0o700, exist_ok=True)
    if os.path.islink(d) or stat.S_IMODE(os.lstat(d).st_mode) & 0o077:
        raise Stop("書庫の場所がリンクか、ほかの利用者が読める")
    p = os.path.join(d, f"{stamp}.tar.gz")
    if os.path.lexists(p):
        raise Stop(f"書庫のファイルが既に在る（{stamp}.tar.gz）")
    return p


def archive(target: str, home: str, stamp: str) -> str:
    """GitHub の外の写し：置き先に書いた木を 1 つの書庫のファイルに（場所 0700、ファイル 0600、既に在れば作らない）。"""
    import tarfile
    p = archive_place(home, stamp)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as f, tarfile.open(fileobj=f, mode="w:gz") as tar:
        tar.add(target, arcname=stamp)
    return p


def load(files: list[tuple[str, str]]) -> tuple[list[tuple[str, bytes]], list[str]]:
    """各ファイルを 1 回だけ読む（E 7454690983 の重要 1：門・SHA・書き込みは、この同じバイト列を使う）。
    (置き先の名, バイト列) と、読めない・名の形・リンクなどの当たり。リンクは開く時にもたどらない（O_NOFOLLOW）。"""
    out, hits = [], []
    for src, rel in files:
        if DENY_NAMES.search(rel) or DENY_NAMES.search(src):
            hits.append(f"{rel}：名が認証の置き場の形")
            continue
        try:
            fd = os.open(src, os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError:
            hits.append(f"{rel}：無い")
            continue
        except OSError:
            hits.append(f"{rel}：リンクか通常のファイルでない")
            continue
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                hits.append(f"{rel}：リンクか通常のファイルでない")
                continue
            with os.fdopen(fd, "rb") as f:
                fd = None
                out.append((rel, f.read()))
        finally:
            if fd is not None:
                os.close(fd)
    return out, hits


def gate_bytes(items: list[tuple[str, bytes]]) -> list[str]:
    """認証の形の門（読んだバイト列に）。当たったファイルの置き先の名と規則の名（値は出さない）。"""
    hits = []
    for rel, data in items:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            hits.append(f"{rel}：UTF-8 の文として読めない")
            continue
        hits += [f"{rel}：{name}" for name, rx in SECRET_SHAPES.items() if rx.search(text)]
    return hits


def gate(files: list[tuple[str, str]]) -> list[str]:
    """読んで門にかける（試験と、置き先に書いた木の再検査に使う）。"""
    items, hits = load(files)
    return hits + gate_bytes(items)


def visibility(run: Callable[..., Any]) -> dict:
    if DEST in PUBLIC:
        raise Stop("置き先が公開のリポジトリの名")
    p = run(["gh", "api", f"repos/{DEST}", "--jq", "{private: .private, visibility: .visibility}"],
            capture_output=True, text=True, timeout=60)
    if p.returncode != 0:
        raise Stop("置き先を読めない（無いか、権限が無い）")
    try:
        v = json.loads(p.stdout)
    except ValueError:
        raise Stop("置き先の応答を読めない") from None
    if v.get("private") is not True or v.get("visibility") != "private":
        raise Stop(f"置き先が非公開でない（private={v.get('private')}、visibility={v.get('visibility')}）")
    return v


GIT_AUTH = ["-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential"]   # 研究の push と同じ渡し方


def git(run: Callable[..., Any], *args: str, cwd: str | None = None) -> str:
    """git を、この呼び出しだけの認証（gh の認証。値は台本に出ない）と、端末の入力待ちをしない形で呼ぶ（C 7454676115 の軽微 2）。"""
    base = ["git", *GIT_AUTH, "-c", "commit.gpgsign=false", "-c", "user.name=arh-preserve",
            "-c", "user.email=arh-preserve@users.noreply.github.com"]
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    p = run(base + list(args), capture_output=True, text=True, timeout=300, cwd=cwd, env=env)
    if p.returncode != 0:
        raise Stop(f"git {args[0]} に失敗（終了 {p.returncode}）")
    return p.stdout


SNAP_NAME = re.compile(r"\d{8}T\d{6}Z")


def snapshots(clone: str) -> list[str]:
    """置き先の写しの場所を古い順に（名は日時の形だけを見る）。"""
    d = os.path.join(clone, "snapshots")
    names = sorted(n for n in os.listdir(d) if SNAP_NAME.fullmatch(n)) if os.path.isdir(d) else []
    return [os.path.join(d, n) for n in names]


def latest_snapshot(clone: str) -> str | None:
    """置き先の最新の写しの場所（無ければ None）。"""
    snaps = snapshots(clone)
    return snaps[-1] if snaps else None


def prev_files(prev: str) -> tuple[list[dict] | None, str | None]:
    """最新の写しの MANIFEST の files と、壊れていればその理由。置き先の写しの中に、MANIFEST の全てのファイルが在り（リンク
    でない）、SHA-256 が合う時だけ files を返す（C の #171 の重要 1：置き先の側が欠けた写しを「同じ」の相手にしない）。"""
    try:
        with open(os.path.join(prev, "MANIFEST.json"), encoding="utf-8") as f:
            files = json.load(f)["files"]
        want = {m["name"]: m["sha256"] for m in files}
    except (OSError, ValueError, KeyError, TypeError) as e:
        return None, f"MANIFEST を読めない：{type(e).__name__}"
    got, hits = load([(os.path.join(prev, n), n) for n in want])
    if hits:
        return None, hits[0]
    bad = [n for n, d in got if hashlib.sha256(d).hexdigest() != want[n]]
    if bad:
        return None, f"SHA-256 が合わない：{bad[0]}"
    return files, None


def file_set(files: list[dict]) -> set[tuple[str, str]]:
    return {(m["name"], m["sha256"]) for m in files}


def harness_head(run: Callable[..., Any]) -> str:
    p = run(["gh", "api", "repos/t0m0h1r0/ai-research-harness/commits/main", "--jq", ".sha"],
            capture_output=True, text=True, timeout=60)
    return p.stdout.strip() if p.returncode == 0 and re.fullmatch(r"[0-9a-f]{40}", p.stdout.strip()) else "読めない"


TRIGGER_KEYS = ("name", "cron_expression", "run_once_at", "enabled", "ended_reason", "prompt")


def normalize_triggers(data: bytes) -> bytes:
    """定期の起動の一覧（#1 B 7527953548 の R4 (b)）：list_triggers の結果をそのまま渡せるように、名・時刻・入り切り・文だけを
    残す（識別・会話の識別・最後の実行の記録は捨てる）。前からの形（{"triggers": [{"name", "cron_utc", …}]}）はそのまま。"""
    try:
        d = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return data                                              # 読めない物は、そのまま門に渡す
    ts = d.get("triggers") if isinstance(d, dict) else d if isinstance(d, list) else None
    if not isinstance(ts, list) or not any(isinstance(t, dict) and ("id" in t or "cron_expression" in t) for t in ts):
        return data
    out = {"note": "list_triggers の結果から、名・時刻・入り切り・文だけを残した（識別は捨てた）",
           "triggers": [{k: t[k] for k in TRIGGER_KEYS if k in t} for t in ts if isinstance(t, dict)]}
    return (json.dumps(out, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def unpushed(run: Callable[..., Any], work: str) -> list[tuple[str, int | None, int | None]]:
    """作業の場所のクローンごとの、push していないコミットの数と、作業の木の変更の数（R4 (c)：写さない。知らせるだけ）。
    読めない所は None（0 で埋めない）。場所は作業の場所からの相対。"""
    rows = []
    cands = [os.path.join(work, "basilisk-cupy")] + sorted(
        os.path.join(work, d, r) for d in os.listdir(work) if re.fullmatch(r"session-[a-z]", d)
        and os.path.isdir(os.path.join(work, d)) for r in os.listdir(os.path.join(work, d)))
    for c in cands:
        if not os.path.isdir(os.path.join(c, ".git")) or os.path.islink(c):
            continue
        n = d = None
        try:
            # --no-optional-locks：ほかの役割のクローンの index を書き換えない・index.lock を取らない（#240 E 7528447165 の Major）。
            # HEAD も数える：切り離した HEAD の上の、push していないコミット（#240 C 7528443029 の 1）
            n = int(git(run, "--no-optional-locks", "-C", c, "rev-list", "--count", "HEAD", "--branches", "--not",
                        "--remotes").strip())
            d = len([l for l in git(run, "--no-optional-locks", "-C", c, "status", "--porcelain").splitlines() if l.strip()])
        except (Stop, ValueError):
            pass
        rows.append((os.path.relpath(c, work), n, d))
    return rows


def main(argv: list[str] | None = None, run: Callable[..., Any] = subprocess.run,
         now: Callable[[], _dt.datetime] = lambda: _dt.datetime.now(_dt.timezone.utc),
         home: str | None = None, tmp_parent: str | None = None, out=sys.stdout) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--work", default=os.getcwd(), help="作業の場所（既定：今の場所。CLAUDE.md と記憶の場所の名を決める）")
    ap.add_argument("--triggers", help="定期の起動の一覧（JSON。名・時刻・文）。門を通して triggers.json として写す")
    a = ap.parse_args(argv)
    home = home or os.path.expanduser("~")
    tmp = None
    try:
        v = visibility(run)
        print(f"== 置き先：{DEST}（private={v['private']}、visibility={v['visibility']}）", file=out)
        ups = unpushed(run, a.work) if os.path.isdir(a.work) else []
        lost = [(r, n, d) for r, n, d in ups if n or d or n is None or d is None]
        print(f"== push していない変更（写さない。この環境を失うと失う分）：クローン {len(ups)} のうち {len(lost)}" +
              "".join(f"\n   {r}：コミット {'読めない' if n is None else n}・作業の木の変更 {'読めない' if d is None else d}"
                      for r, n, d in lost), file=out)
        files = sources(a.work, home)
        if a.triggers:
            files.append((a.triggers, "triggers.json"))
        items, hits = load(files)
        items = [(r, normalize_triggers(d) if r == "triggers.json" else d) for r, d in items]
        hits += gate_bytes(items)
        xfiles, skipped = extra(a.work)
        xitems, xhits = load(xfiles)
        hits += xhits
        for rel, data in xitems:                                 # 足す場所の文でない物は、写さずに並べる（門で調べられない）
            try:
                data.decode("utf-8")
            except UnicodeDecodeError:
                skipped.append({"name": rel, "reason": "文でない（門で調べられないので写さない）"})
        xitems = [(r, d) for r, d in xitems if r not in {s["name"] for s in skipped}]
        hits += gate_bytes(xitems)
        if hits:
            raise Stop("認証の形の門に当たった：" + "；".join(hits[:20]))
        items += xitems
        if sum(len(d) for _, d in items) > MAX_TOTAL:
            raise Stop(f"写す物の合計が {MAX_TOTAL} バイトを超える")
        stamp = now().strftime("%Y%m%dT%H%M%SZ")
        head = harness_head(run)
        srcs = [source_of(os.path.join(a.work, s)) for s in SOURCES_GIT]

        def build(items, carried):
            manifest = {"snapshot": stamp, "dest": DEST, "visibility": v, "harness_main": head,
                        "files": [{"name": rel, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
                                  for rel, data in items],
                        "skipped": skipped, "sources": srcs}
            if carried:
                manifest["triggers_from"] = carried
            mbytes = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
            mhits = gate_bytes([("MANIFEST.json", mbytes)])     # MANIFEST も門を通す（E 7455170485 の重要 1）
            if mhits:
                raise Stop("認証の形の門に当たった：" + "；".join(mhits))
            return manifest, mbytes

        def report(items, trig):
            print(f"== 写す物：{len(items)} ファイル（記憶 {sum(r.startswith('memory/') for r, _ in items)}、"
                  f"各役割の残す物 {sum(r.startswith('extra/') for r, _ in items)}、定期の起動 {trig}）、"
                  f"写さない物 {len(skipped)}、門：当たり 0", file=out)

        manifest, mbytes = build(items, None)
        archive_place(home, stamp)                               # 書庫の場所を先に確かめる
        if a.dry_run:
            report(items, "1" if a.triggers else "0（本番では前の写しから引き継ぐ）")
            print("=== PRESERVE DRY-RUN（書いていない。同じ中身かは本番で置き先を取って見る） ===", file=out)
            return 0
        tmp = tempfile.mkdtemp(prefix="arh-preserve-", dir=tmp_parent)
        clone = os.path.join(tmp, "dest")
        git(run, "clone", "-q", "--depth", "1", f"https://github.com/{DEST}.git", clone)
        snaps = snapshots(clone)
        prev = snaps[-1] if snaps else None
        trig = "1" if a.triggers else "0"
        pfiles, broken = (prev_files(prev) if prev else (None, None))
        src, sfiles = prev, pfiles                               # 引き継ぎ元：無傷な一番新しい写し（C の #171・#172 の軽微）
        if broken:                                               # C の #171 の重要 1・軽微 2：壊れた写しを「同じ」の相手にしない
            print(f"== 最新の写し snapshots/{os.path.basename(prev)} が MANIFEST と合わない（{broken}）："
                  "同じと読まず、新しく写す", file=out)
            src, sfiles = None, None
            for older in reversed(snaps[:-1]):
                ofiles, obroken = prev_files(older)
                if ofiles is not None:
                    src, sfiles = older, ofiles
                    break
        if not a.triggers and sfiles is not None and any(m["name"] == "triggers.json" for m in sfiles):
            got, ghits = load([(os.path.join(src, "triggers.json"), "triggers.json")])
            ghits += gate_bytes(got)
            if ghits:
                raise Stop("前の写しの定期の起動の一覧が門に当たった：" + "；".join(ghits))
            items = items + got
            manifest, mbytes = build(items, os.path.basename(src))
            age = (now() - _dt.datetime.strptime(os.path.basename(src), "%Y%m%dT%H%M%SZ").replace(
                tzinfo=_dt.timezone.utc)).total_seconds() / 3600
            trig = (f"1（前の写し {os.path.basename(src)} から引き継いだ：{age:.0f} 時間前の一覧。定期の起動を替えた後は "
                    f"--triggers で新しい一覧を渡す"
                    f"{'。最新の写しは壊れていたので、無傷な一番新しい写しから' if src != prev else ''}）")
        if pfiles is not None:
            report(items, trig)
            if file_set(manifest["files"]) == file_set(pfiles):
                print(f"=== PRESERVE SAME：最新の写し snapshots/{os.path.basename(prev)} と同じ中身（{len(items)} ファイル。"
                      "置き先の写しの実在と SHA-256 も確かめた）。写していない（書庫のファイルも作らない） ===", file=out)
                return 0
        else:
            report(items, trig)
        target = os.path.join(clone, "snapshots", stamp)
        if os.path.lexists(target):
            raise Stop(f"置き先に同じ日時の場所が既に在る（snapshots/{stamp}）")
        for rel, data in items:                                  # 門を通った同じバイト列を書く
            d = os.path.join(target, rel)
            os.makedirs(os.path.dirname(d), exist_ok=True)
            with open(d, "xb") as f:
                f.write(data)
        with open(os.path.join(target, "MANIFEST.json"), "xb") as f:
            f.write(mbytes)
        # コミットの前に、置き先に足した木をもう一度門にかけ、MANIFEST の SHA と照らす（E 7454690983 の重要 1）
        written = [(os.path.join(target, m["name"]), m["name"]) for m in manifest["files"]]
        again, again_hits = load(written + [(os.path.join(target, "MANIFEST.json"), "MANIFEST.json")])
        again_hits += gate_bytes(again)
        if again_hits or [hashlib.sha256(d).hexdigest() for _, d in again[:-1]] != [m["sha256"] for m in manifest["files"]] \
                or again[-1][1] != mbytes:
            raise Stop("置き先に書いた木が、門か MANIFEST の SHA と合わない：" + "；".join(again_hits[:5]))
        git(run, "add", "--", os.path.join("snapshots", stamp), cwd=clone)
        st = git(run, "status", "--porcelain", cwd=clone)
        if any(not ln.startswith("A  ") for ln in st.splitlines() if ln.strip()):
            raise Stop("置き先で、足す以外の変更がある（消す・上書きの形）")
        git(run, "commit", "-q", "-m", f"保全 {stamp}（{len(items)} ファイル）", cwd=clone)
        visibility(run)                                          # push の直前にもう一度（F の条件 1）
        git(run, "push", "-q", "origin", "HEAD:main", cwd=clone)  # 早送りだけ（--force は使わない）
        try:
            arc = archive(target, home, stamp)
        except (Stop, OSError) as e:
            print(f"=== PRESERVE PARTIAL：置き先には写した（snapshots/{stamp}、{len(items)} ファイル）。書庫のファイルだけ失敗："
                  f"{e} ===", file=out)
            return 1
        print(f"== 書庫のファイル：~/{ARCHIVE_DIR}/{os.path.basename(arc)}（0600）", file=out)
        print(f"=== PRESERVE DONE：snapshots/{stamp}（{len(items)} ファイル） ===", file=out)
        return 0
    except Stop as e:
        print(f"=== PRESERVE STOP：{e}（何も写していない） ===", file=out)
        return 1
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
