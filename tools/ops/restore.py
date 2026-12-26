#!/usr/bin/env python3
"""v0.1 の復元（ai-research-harness #1、B 7454506851 の順 2、F 7456233572）：新しい LXC で、保全の写しから今の運用を戻す。

    python3 -I tools/ops/restore.py [--from-archive <書庫のファイル>] [--work <作業の場所>] [--home <ホーム>]
                                    [--opt <道具の置き場の親>] [--roles <役割の字の並び。既定は今の役の全部>] [--no-clone] [--no-venv] [--dry-run]

前提：bootstrap.sh が apt・Claude Code・gh のログインを済ませた後に流す（root で）。
写しの取り先：既定は保全の置き先（tools/ops/preserve.py の DEST、非公開）の最新の snapshots/<日時>/。--from-archive は
保全が作った書庫のファイル（ユーザーがホストの外へ持ち出した物）。
戻す物（写しの中の物だけ。MANIFEST の SHA-256 と照らしてから）
  CLAUDE.md → <作業>/CLAUDE.md、claude/settings.json → <ホーム>/.claude/settings.json、
  memory/*.md → <ホーム>/.claude/projects/<作業の名>/memory/、extra/<相対> → <作業>/<相対>、
  triggers.json → <作業>/restore/triggers.json（定期の起動は claude.ai の側で作り直す：その時の参考）
置く物：基盤の道具（main）を <opt>/arh-tool に、hook の本体（tools/ops/hooks の session_start.py・no_wait.py）を
  <opt>/arh-hooks に、漏えいの検査のローカルの禁止の値の一覧を <opt>/arh-tool-local/leak-local.toml に。一覧の値は、写しから
  持ってこず、新しいホストの事実から作る（作業の場所・<opt>/arh-tool・<ホーム>/.claude の絶対パス：研究のホストの一覧と同じ
  種類の 3 つ）。空の一覧は置かない（C 7456314884 の重要 1：空の一覧は投稿の前の確かめを素通りさせる）。
  共有の道具は --tool-rev（承認済みのリリースの 40 桁。立ち上げの REV と同じ）に固定して取り、hook・門のひな形もその版から置く
  （#1 B 7527953548 の R0：前の版は main の先頭＝未承認の版を置いた）。そろわなければ止まる。
  固定の版の印 <opt>/arh-tool-local/pin に、置いた道具の版（--tool-rev と同じ 40 桁）を書く。作ったクローンの全てに、push の前の門
  （道具の中の arh/hooks/pre-push。--opt が /opt でない時は、門の既定の場所の 2 行だけを --opt に替える）を 0755 で置く。
  core.hooksPath が設定されたクローン・中身の違う門が在るクローンは止まる（門が使われない・上書きしない）。#1 G 7523594078：
  前の版は pin も門も置かず、戻した環境では漏えいの検査の門が無いまま push が通った。
  後から役割が作るクローンにも門が入るように、git のひな形の場所 <opt>/arh-tool-local/git-template（hooks/pre-push＝門）を作り、
  <ホーム>/.gitconfig の init.templateDir に書く（既に別の init.templateDir が在れば止まる。#1 B 7523989988：新しいクローンでも
  門が置かれる事）。
作る物：役割ごとの作業の場所 <作業>/session-<役割>/ に研究のリポジトリ（c・e・f・g は基盤のリポジトリも）、共通の研究の
  クローン <作業>/basilisk-cupy と、その venv（requirements/cpu.lock。GPU は v0.1 の外）。
守り：既に在る物は上書きしない（在れば止まる）。書庫のファイルの中の絶対パス・`..`・リンク・通常でない物は拒む。
  MANIFEST と合わない物が 1 つでもあれば、何も置かずに止まる。git の認証は保全と同じ（gh の認証、この呼び出しだけ）。
差だけを戻す（v0.5 の T2、#206 の 5 節。既に戻した環境を、後の写しに合わせる）：
    python3 -I tools/ops/restore.py --update --snapshot <写しの名> [--expect-base <前の写しの名>] [--dry-run] [--work …] [--home …]
  置き先の名指しの写しの中の物（MANIFEST と照らす）のうち、戻し先と SHA-256 が違う・無い物だけを書く。同じ物は触れない。
  戻し先の今の物は、書く前に <作業>/restore/before-<日時>/<写しの中の名> へ移す（消さない。記憶の場所に .md でない物を残さない：
  保全が止まるため）。--expect-base：戻し先の今の物が、その前の写しの MANIFEST と同じ時だけ書く（1 つでも違えば何も書かずに止まる：
  前の写しの後に、この環境で書き換えられた物を失わない。通しの S6）。許可の設定（claude/settings.json）は書かない（違えば
  「人が確かめる」と出す）。写しに無く戻し先に在る物は消さない。道具・クローン・venv には触れない。リンク・通常でない戻し先は止まる。
  全てを確かめてから書く（途中で止まった時は、同じ命令をもう 1 回流すと、書けた物は「同じ」として飛ばす）。
  注（C の #208 の軽微）：1 つの物を退けた後・書く前に止まると、その戻し先は無い。--expect-base つきの流し直しは「前の写しと違う」
  で止まる：restore/before-<日時>/ の退けた物を元の場所へ戻してから流し直すか、中身を確かめて --expect-base を外して流す。
門の読み（読むだけ。#1 B 7523610885 の (a)）：
    python3 -I tools/ops/restore.py --check-gates [--work …] [--opt …]
  <作業>/<repo> と <作業>/session-<役割>/<repo> の git のクローンごとに、push の前の門の状態を 1 行（ひな形と同じ／中身が違う
  ／無い／core.hooksPath で使われない）と持ち主の役割を出す。pin と道具の版の一致も出す。何も書かない。門を入れるのは、
  各クローンの持ち主（ほかの担当のクローンは書き換えない）。
終了の値：0 = 戻した（--dry-run は確かめが全て通った）、1 = 止まった。--check-gates は、門の無い・使われない物が在れば 1。
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import filecmp
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
from typing import Any, Callable

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import roles as _roles  # noqa: E402
import preserve as _pv  # noqa: E402  DEST・slug・GIT_AUTH を同じ物に

RESEARCH = "https://github.com/t0m0h1r0/ccd-two-phase.git"   # 名称の変更の段 2。ローカルのディレクトリ名は段 3 まで basilisk-cupy
HARNESS = "https://github.com/t0m0h1r0/ai-research-harness.git"
TEAM = _roles.load()
HARNESS_ROLES = {r for d in ("review_math", "review_quality", "merge", "tools") for r in TEAM.duty(d)}   # 基盤のクローンも作る役
HOOKS = ("session_start.py", "no_wait.py")
NO_UPDATE = ("claude/settings.json",)          # 差の戻しで書かない物（許可の設定）


class Stop(Exception):
    pass


def run_ok(run: Callable[..., Any], argv: list[str], what: str, cwd: str | None = None, timeout: int = 1800) -> str:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    p = run(argv, capture_output=True, text=True, timeout=timeout, cwd=cwd, env=env)
    if p.returncode != 0:
        raise Stop(f"{what}に失敗（終了 {p.returncode}）")
    return p.stdout


def git(run, *args, cwd=None, timeout=1800):
    return run_ok(run, ["git", *_pv.GIT_AUTH, *args], f"git {args[0]} ", cwd=cwd, timeout=timeout)


def safe_extract(arc: str, dest: str) -> str:
    """書庫のファイルを展開する。絶対パス・`..`・リンク・通常でない物は拒む。最上位の名（日時）を返す。"""
    with tarfile.open(arc, "r:gz") as tar:
        tops = set()
        for m in tar.getmembers():
            parts = m.name.split("/")
            if m.name.startswith("/") or ".." in parts or not (m.isfile() or m.isdir()):
                raise Stop(f"書庫のファイルに許さない物がある（{m.name[:80]}）")
            tops.add(parts[0])
        if len(tops) != 1:
            raise Stop("書庫のファイルの最上位が 1 つでない")
        tar.extractall(dest, filter="data")
    return tops.pop()


def fetch_snapshot(run, tmp: str, archive: str | None, name: str | None = None) -> str:
    """写しの場所（MANIFEST.json の在る所）を返す。name が在れば、置き先のその名の写し（無ければ止まる）。"""
    if archive:
        top = safe_extract(archive, tmp)
        return os.path.join(tmp, top)
    v = json.loads(run_ok(run, ["gh", "api", f"repos/{_pv.DEST}", "--jq", "{private: .private, visibility: .visibility}"],
                          "置き先を読む"))
    if v.get("private") is not True or v.get("visibility") != "private":
        raise Stop("置き先が非公開でない")
    clone = os.path.join(tmp, "preserve")
    git(run, "clone", "-q", "--depth", "1", f"https://github.com/{_pv.DEST}.git", clone)
    snaps = sorted(n for n in os.listdir(os.path.join(clone, "snapshots")) if re.fullmatch(r"\d{8}T\d{6}Z", n))
    if not snaps:
        raise Stop("置き先に写しが無い")
    if name is not None:
        if name not in snaps:
            raise Stop(f"置き先に写し {name} が無い")
        return os.path.join(clone, "snapshots", name)
    return os.path.join(clone, "snapshots", snaps[-1])


def sha_file(path: str) -> str | None:
    """通常のファイルの SHA-256。無ければ None。リンク・通常でない物は Stop（たどらない・書き換えない）。"""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)   # FIFO で待たない
    except FileNotFoundError:
        return None
    except OSError:
        raise Stop(f"戻し先がリンクか読めない（{path}）") from None
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise Stop(f"戻し先が通常のファイルでない（{path}）")
        return hashlib.sha256(f.read()).hexdigest()


def manifest(snap: str) -> dict[str, str]:
    with open(os.path.join(snap, "MANIFEST.json"), encoding="utf-8") as f:
        return {m["name"]: m["sha256"] for m in json.load(f)["files"]}


def update_plan(snap: str, work: str, home: str, base: dict[str, str] | None) -> tuple[list, list, list]:
    """(書く物 [(元, 先, 名, 在るか)], 同じ物の数の名, 人が確かめる物 [(名, 理由)])。
    base（--expect-base の写しの MANIFEST）が在れば、戻し先の今の物が base と同じ時だけ書く（違えば Stop：何も書かない）。"""
    want = manifest(snap)
    pairs = plan(snap, work, home)                                # MANIFEST と照らす（合わなければ Stop）
    write, same, human = [], [], []
    for src, dst in pairs:
        name = os.path.relpath(src, snap)
        have = sha_file(dst)
        if have == want[name]:
            same.append(name)
            continue
        if name in NO_UPDATE:                                     # 許可の設定：道具は書かない（#206 の守る物）
            human.append((name, "違う（許可の設定。道具は書き換えない：人が確かめる）"))
            continue
        if base is not None and have != base.get(name):
            raise Stop(f"戻し先の今の物が、前の写しと違う（{name}）：その後に書き換えられた。何も書かない")
        write.append((src, dst, name, have is not None))
    return write, same, human


def apply_update(write: list, work: str, stamp: str) -> str:
    """書く。在る物は <作業>/restore/before-<日時>/<名> へ移してから（記憶の場所に .md でない物を残さない：保全が止まるため）。"""
    aside = os.path.join(work, "restore", f"before-{stamp}")
    for src, dst, name, there in write:
        if there:
            keep = os.path.join(aside, name)
            os.makedirs(os.path.dirname(keep), mode=0o700, exist_ok=True)
            if os.path.lexists(keep):
                raise Stop(f"退ける先が既に在る（{keep}）")
            os.rename(dst, keep)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        claude = f"{os.sep}.claude{os.sep}" in dst
        fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600 if claude else 0o644)
        with open(src, "rb") as f, os.fdopen(fd, "wb") as g:
            g.write(f.read())
    return aside


def plan(snap: str, work: str, home: str) -> list[tuple[str, str]]:
    """(写しの中の物, 置く先)。MANIFEST の SHA-256 と照らす。合わない・MANIFEST に無い物があれば止まる。"""
    with open(os.path.join(snap, "MANIFEST.json"), encoding="utf-8") as f:
        man = json.load(f)
    mem = os.path.join(home, ".claude", "projects", _pv.slug(work), "memory")
    out = []
    for m in man["files"]:
        name = m["name"]
        if name.startswith("/") or ".." in name.split("/"):
            raise Stop(f"MANIFEST に許さない名がある（{name[:80]}）")
        src = os.path.join(snap, name)
        try:
            fd = os.open(src, os.O_RDONLY | os.O_NOFOLLOW)     # 写しの中のリンクはたどらない（E 7456326040 の軽微 4）
        except OSError:
            raise Stop(f"写しの中に読めない物かリンクがある（{name}）") from None
        with os.fdopen(fd, "rb") as f:
            if hashlib.sha256(f.read()).hexdigest() != m["sha256"]:
                raise Stop(f"写しの中身が MANIFEST と合わない（{name}）")
        if name == "CLAUDE.md":
            dst = os.path.join(work, "CLAUDE.md")
        elif name == "claude/settings.json":
            dst = os.path.join(home, ".claude", "settings.json")
        elif name.startswith("memory/"):
            dst = os.path.join(mem, name[len("memory/"):])
        elif name.startswith("extra/"):
            dst = os.path.join(work, name[len("extra/"):])
        elif name == "triggers.json":
            dst = os.path.join(work, "restore", "triggers.json")
        else:
            raise Stop(f"MANIFEST に戻し先の決まっていない物がある（{name}）")
        out.append((src, dst))
    return out


def place(pairs: list[tuple[str, str]]) -> None:
    """全ての置く先が無い事を先に確かめ（1 つでも在れば何も置かない）、それから置く（上書きしない）。"""
    there = [d for _, d in pairs if os.path.lexists(d)]
    if there:
        raise Stop(f"置く先に既に在る物がある（{len(there)} 件。例：{there[0]}）。上書きしない")
    for src, dst in pairs:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        claude = f"{os.sep}.claude{os.sep}" in dst
        fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600 if claude else 0o644)
        with open(src, "rb") as f, os.fdopen(fd, "wb") as g:
            g.write(f.read())
    for src, dst in pairs:                                       # ~/.claude の下の場所は 0700（E 7456326040 の軽微 2）
        if f"{os.sep}.claude{os.sep}" in dst:
            d = dst.split(f"{os.sep}.claude{os.sep}")[0] + f"{os.sep}.claude"
            for root, dirs, _ in os.walk(d):
                os.chmod(root, 0o700)


def local_values(work: str, opt: str, home: str) -> list[str]:
    """ローカルの禁止の値（新しいホストの事実から。空にしない）。"""
    vals = [os.path.abspath(work), os.path.join(os.path.abspath(opt), "arh-tool"), os.path.join(os.path.abspath(home), ".claude")]
    if not all(vals):
        raise Stop("ローカルの禁止の値を作れない")
    return vals


def tools(run, opt: str, dry: bool, work: str = "", home: str = "", rev: str = "") -> list[str]:
    """共有の道具・hook・pin・門のひな形を、**承認済みの版 rev（40 桁）に固定して**置く（#1 B 7527953548 の R0 (a)：
    前の版は版を指さずに取り、その時の main の先頭＝未承認の版が置かれた）。道具・pin・門・hook が 1 つの版でそろわなければ止まる。"""
    if not re.fullmatch(r"[0-9a-f]{40}", rev or ""):
        raise Stop("共有の道具の版（--tool-rev：承認済みのリリースの 40 桁）が要る。main の先頭は取らない")
    done = []
    tool = os.path.join(opt, "arh-tool")
    hooks = os.path.join(opt, "arh-hooks")
    local = os.path.join(opt, "arh-tool-local", "leak-local.toml")
    pin = os.path.join(opt, "arh-tool-local", "pin")
    tdir = os.path.join(opt, "arh-tool-local", "git-template")
    gitconfig = os.path.join(home or os.path.expanduser("~"), ".gitconfig")
    for p in (tool, hooks, local, pin, tdir):
        if os.path.lexists(p):
            raise Stop(f"道具の置き場が既に在る（{p}）。上書きしない")
    if dry:
        if template_dir(run, gitconfig):
            raise Stop(f"init.templateDir が既に在る（{gitconfig}）。上書きしない")
        return [f"取る：{tool}（版 {rev[:7]}）", f"置く：{hooks}", f"置く：{local}", f"置く：{pin}（{rev[:7]}）",
                f"置く：{tdir}（init.templateDir）"]
    git(run, "clone", "-q", HARNESS, tool)
    git(run, "-C", tool, "checkout", "-q", "--detach", rev)
    if git(run, "-C", tool, "rev-parse", "HEAD").strip() != rev:
        raise Stop(f"置いた道具の版が、承認の版 {rev[:7]} でない（hook・pin を置かない）")
    os.makedirs(hooks)
    for h in HOOKS:
        shutil.copyfile(os.path.join(tool, "tools", "ops", "hooks", h), os.path.join(hooks, h))
    os.makedirs(os.path.dirname(local))
    vals = local_values(work, opt, home)
    with open(local, "x", encoding="utf-8") as f:
        f.write("# ローカルの禁止の値の一覧（v0.1 の復元で、このホストの事実から作った。必要なら足す）\nforbidden = [\n"
                + "".join(f"  {json.dumps(v, ensure_ascii=False)},\n" for v in vals) + "]\n")
    head = git(run, "-C", tool, "rev-parse", "HEAD").strip()
    if head != rev:
        raise Stop("置いた道具の版を読めない・承認の版でない（pin を書かない）")
    with open(pin, "x", encoding="utf-8") as f:
        f.write(head + "\n")
    os.chmod(pin, 0o644)
    if template_dir(run, gitconfig):
        raise Stop(f"init.templateDir が既に在る（{gitconfig}）。上書きしない")
    os.makedirs(os.path.join(tdir, "hooks"))
    g = os.path.join(tdir, "hooks", "pre-push")
    with open(g, "x", encoding="utf-8") as f:
        f.write(gate_text(os.path.join(tool, "arh", "hooks", "pre-push"), opt))
    os.chmod(g, 0o755)
    run_ok(run, ["git", "config", "--file", gitconfig, "init.templateDir", tdir], "init.templateDir を書く")
    with open(pin, encoding="utf-8") as f:                            # そろいの確かめ：道具・pin・hook・門のひな形が同じ版
        pinned = f.read().strip()
    differ = [h for h in HOOKS if not filecmp.cmp(os.path.join(tool, "tools", "ops", "hooks", h), os.path.join(hooks, h),
                                                  shallow=False)]
    with open(g, encoding="utf-8") as f:
        gate_ok = f.read() == gate_text(os.path.join(tool, "arh", "hooks", "pre-push"), opt)
    if pinned != rev or git(run, "-C", tool, "rev-parse", "HEAD").strip() != rev or differ or not gate_ok:
        raise Stop(f"道具・pin・hook・門のひな形が、1 つの版 {rev[:7]} でそろわない（置いた物は残る：中身を確かめてから退ける）")
    done += [f"取った：{tool}", f"置いた：{hooks}", f"置いた：{local}", f"置いた：{pin}（{head[:7]}）",
             f"置いた：{tdir}（{gitconfig} の init.templateDir：後から作るクローンにも門が入る）"]
    return done


def template_dir(run, gitconfig: str) -> str:
    p = run(["git", "config", "--file", gitconfig, "--get", "init.templateDir"], capture_output=True, text=True, timeout=60)
    return (p.stdout or "").strip() if p.returncode == 0 else ""


GATE_DEFAULTS = ('ARH_TOOL="${ARH_TOOL:-/opt/arh-tool}"', 'ARH_TOOL_LOCAL="${ARH_TOOL_LOCAL:-/opt/arh-tool-local}"')


def gate_text(template: str, opt: str) -> str:
    """push の前の門（道具の中のひな形 template）。--opt が /opt なら、ひな形とバイトで同じ。"""
    with open(template, encoding="utf-8") as f:
        text = f.read()
    if os.path.abspath(opt) != "/opt":
        for d in GATE_DEFAULTS:
            if text.count(d) != 1:
                raise Stop("門のひな形の既定の場所の行が見つからない（門を置かない）")
            text = text.replace(d, d.replace("/opt/", os.path.abspath(opt) + "/"))
    return text


def gates(run, opt: str, clones: list[str]) -> list[str]:
    """作ったクローンの全てに、push の前の門を置く（#1 G 7523594078）。"""
    text, done = gate_text(os.path.join(opt, "arh-tool", "arh", "hooks", "pre-push"), opt), []
    for c in clones:
        p = run(["git", "-C", c, "config", "--get", "core.hooksPath"], capture_output=True, text=True, timeout=60)
        if p.returncode == 0 and (p.stdout or "").strip():
            raise Stop(f"core.hooksPath が設定されている（{c}）：門が使われない")
        h = os.path.join(c, ".git", "hooks", "pre-push")
        if os.path.lexists(h):
            with open(h, encoding="utf-8", errors="replace") as f:
                same = not os.path.islink(h) and f.read() == text
            if same and os.stat(h).st_mode & 0o111:
                done.append(f"門は既に在る（ひな形と同じ。init.templateDir から）：{h}")
                continue
            raise Stop(f"中身の違う門が既に在る（{h}）。上書きしない")
        os.makedirs(os.path.dirname(h), exist_ok=True)
        with open(h, "x", encoding="utf-8") as f:
            f.write(text)
        os.chmod(h, 0o755)
        done.append(f"門を置いた：{h}")
    return done


def workplaces(run, work: str, roles: str, clone: bool, venv: bool, dry: bool, opt: str = "/opt") -> list[str]:
    done = []
    jobs = [(os.path.join(work, "basilisk-cupy"), RESEARCH)]
    for r in roles:
        base = os.path.join(work, f"session-{r}")
        jobs.append((os.path.join(base, "basilisk-cupy"), RESEARCH))
        if r in HARNESS_ROLES:
            jobs.append((os.path.join(base, "ai-research-harness"), HARNESS))
    for dst, url in jobs:
        if os.path.lexists(dst):
            raise Stop(f"作業の場所のクローンが既に在る（{dst}）。上書きしない")
    if dry or not clone:
        return [f"取る：{d}" for d, _ in jobs] + ([f"門を置く：{len(jobs)} のクローン"] if clone else []) + \
            (["venv：作る"] if venv else [])
    for dst, url in jobs:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        git(run, "clone", "-q", url, dst)
        done.append(f"取った：{dst}")
    done += gates(run, opt, [d for d, _ in jobs])
    if venv:
        v = os.path.join(work, "basilisk-cupy", ".venv")
        run_ok(run, [sys.executable, "-m", "venv", v], "venv を作る")
        run_ok(run, [os.path.join(v, "bin", "python"), "-m", "pip", "install", "-q", "-r",
                     os.path.join(work, "basilisk-cupy", "requirements", "cpu.lock")], "依存を入れる", timeout=3600)
        done.append(f"作った：{v}")
    return done


RESEARCH_ORIGIN = re.compile(r"[/:]t0m0h1r0/(ccd-two-phase|basilisk-cupy)(\.git)?$")


def origin_url(run, clone: str) -> str:
    p = run(["git", "-C", clone, "config", "--get", "remote.origin.url"], capture_output=True, text=True, timeout=60)
    return (p.stdout or "").strip() if p.returncode == 0 else ""


def check_gates(run, work: str, opt: str, out) -> int:
    """読むだけ：クローンごとの門の状態と持ち主（#1 B 7523610885 の (a)）。"""
    try:
        tmpl = gate_text(os.path.join(opt, "arh-tool", "arh", "hooks", "pre-push"), opt)
    except (OSError, Stop):
        tmpl = None
    try:                                                       # #266 E 7739042945 の ②：G の研究のクローンは、版の G のフックとも比べる
        with open(os.path.join(opt, "arh-tool", "tools", "ops", "research_hooks", "g_pre_push.sh"), encoding="utf-8") as f:
            g_tmpl = f.read()
        if os.path.abspath(opt) != "/opt":
            g_tmpl = g_tmpl.replace("/opt/arh-tool/", os.path.join(os.path.abspath(opt), "arh-tool") + "/")
    except OSError:
        g_tmpl = None
    rows, bad = [], 0
    places = [("共通", work)] + [(n[len("session-"):].upper(), os.path.join(work, n))
                                  for n in sorted(os.listdir(work)) if re.fullmatch(r"session-[a-z]", n)]
    for owner, base in places:
        for repo in sorted(os.listdir(base)) if os.path.isdir(base) else []:
            c = os.path.join(base, repo)
            if not os.path.isdir(os.path.join(c, ".git")) or os.path.islink(c):
                continue
            p = run(["git", "-C", c, "config", "--get", "core.hooksPath"], capture_output=True, text=True, timeout=60)
            h = os.path.join(c, ".git", "hooks", "pre-push")
            if p.returncode == 0 and (p.stdout or "").strip():
                state = "core.hooksPath で使われない"
            elif not os.path.isfile(h):
                state = "無い"
            else:
                with open(h, encoding="utf-8", errors="replace") as f:
                    body = f.read()
                state = "ひな形と同じ" if tmpl is not None and body == tmpl else "中身が違う（読む人が確かめる）"
                if state != "ひな形と同じ" and owner.lower() in TEAM.duty("tools", TEAM.known) and g_tmpl is not None and body == g_tmpl \
                        and not os.path.islink(h) and RESEARCH_ORIGIN.search(origin_url(run, c)):
                    state = "G のフック（版と同じ。最後に門を呼ぶ）"
            bad += state in ("無い", "core.hooksPath で使われない")
            rows.append((owner, os.path.relpath(c, work), state))
    pin = os.path.join(opt, "arh-tool-local", "pin")
    try:
        with open(pin, encoding="utf-8") as f:
            pv_ = f.read().strip()
    except OSError:
        pv_ = ""
    head = run(["git", "-C", os.path.join(opt, "arh-tool"), "rev-parse", "HEAD"], capture_output=True, text=True,
               timeout=60).stdout.strip()
    print("| 持ち主 | クローン（作業の場所から） | 門 |\n| --- | --- | --- |", file=out)
    for r in rows:
        print("| %s | %s | %s |" % r, file=out)
    print(f"== pin と道具の版：{'一致' if pv_ and pv_ == head else '一致しない・読めない'}"
          f"（ひな形：{'読めた' if tmpl is not None else '読めない'}）", file=out)
    print(f"== 門の無い・使われないクローン：{bad}（入れるのは各クローンの持ち主）", file=out)
    return 1 if bad or not (pv_ and pv_ == head) else 0


def main(argv: list[str] | None = None, run: Callable[..., Any] = subprocess.run, out=sys.stdout) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--from-archive")
    ap.add_argument("--work", default=os.path.join(os.path.expanduser("~"), "work"))
    ap.add_argument("--home", default=os.path.expanduser("~"))
    ap.add_argument("--opt", default="/opt")
    ap.add_argument("--roles", default=TEAM.current)
    ap.add_argument("--no-clone", action="store_true")
    ap.add_argument("--no-venv", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--update", action="store_true")
    ap.add_argument("--snapshot")
    ap.add_argument("--expect-base")
    ap.add_argument("--check-gates", action="store_true")
    ap.add_argument("--tool-rev", default="", help="共有の道具を固定する承認済みの版（40 桁）。立ち上げ（bootstrap.sh）の REV と同じ")
    a = ap.parse_args(argv)
    if a.check_gates:
        return check_gates(run, a.work, a.opt, out)
    if not a.roles or set(a.roles) - set(TEAM.active):
        print(f"=== RESTORE STOP：--roles は {TEAM.words()} の文字 ===", file=out)
        return 1
    if a.update or a.snapshot or a.expect_base:
        return update(a, run, out)
    tmp = tempfile.mkdtemp(prefix="arh-restore-")
    placed = False
    try:
        snap = fetch_snapshot(run, tmp, a.from_archive)
        pairs = plan(snap, a.work, a.home)
        there = [d for _, d in pairs if os.path.lexists(d)]
        if there:
            raise Stop(f"置く先に既に在る物がある（{len(there)} 件。例：{there[0]}）。上書きしない")
        print(f"== 写し：{os.path.basename(snap)}、戻す物 {len(pairs)}（MANIFEST と全て一致）", file=out)
        notes = tools(run, a.opt, True, a.work, a.home, a.tool_rev) + workplaces(run, a.work, a.roles, not a.no_clone, not a.no_venv, True,
                                                                     a.opt)
        if a.dry_run:
            for n in notes:
                print("  " + n, file=out)
            print("=== RESTORE DRY-RUN（何も置いていない） ===", file=out)
            return 0
        place(pairs)
        placed = True
        print(f"== 戻した：{len(pairs)}（~/.claude の下は 0600・場所は 0700）", file=out)
        for n in tools(run, a.opt, False, a.work, a.home, a.tool_rev) + workplaces(run, a.work, a.roles, not a.no_clone, not a.no_venv, False,
                                                                       a.opt):
            print("  " + n, file=out)
        print(f"== ローカルの禁止の値：このホストの事実から {len(local_values(a.work, a.opt, a.home))} 個（作業の場所・道具・"
              "Claude の設定の場所の絶対パス）。ほかに伏せる値があれば足す", file=out)
        print("=== RESTORE DONE ===", file=out)
        return 0
    except (Stop, OSError, ValueError, KeyError, tarfile.TarError) as e:
        print(f"=== RESTORE STOP：{e} ===", file=out)
        if placed:                                               # 途中で止まった：残った物と消し方（E 7456326040 の軽微 5）
            print(f"== 写しは置いた後に止まった。もう一度流す前に、置いた物を退けるか消す：{a.work}/CLAUDE.md・"
                  f"{a.work}/session-*・{a.work}/basilisk-cupy・{a.home}/.claude/settings.json・{a.home}/.claude/projects・"
                  f"{a.opt}/arh-tool・{a.opt}/arh-hooks・{a.opt}/arh-tool-local（中身を確かめてから）", file=out)
        return 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def update(a: argparse.Namespace, run: Callable[..., Any], out) -> int:
    tmp = tempfile.mkdtemp(prefix="arh-restore-")
    try:
        names = [n for n in (a.snapshot, a.expect_base) if n is not None]
        if not a.update or a.snapshot is None:
            raise Stop("差の戻しは --update --snapshot <写しの名> の形（--expect-base はその時だけ）")
        if a.from_archive:
            raise Stop("差の戻しは置き先の写しから（--from-archive は使わない）")
        if not all(re.fullmatch(r"\d{8}T\d{6}Z", n) for n in names):
            raise Stop("写しの名は YYYYMMDDTHHMMSSZ")
        snap = fetch_snapshot(run, tmp, None, a.snapshot)
        base = manifest(os.path.join(os.path.dirname(snap), a.expect_base)) if a.expect_base else None
        write, same, human = update_plan(snap, a.work, a.home, base)
        print(f"== 写し：{a.snapshot}（MANIFEST と全て一致）。同じ {len(same)}・書く {len(write)}"
              f"（うち今の物を退ける {sum(1 for w in write if w[3])}）・人が確かめる {len(human)}"
              + (f"。前の写し {a.expect_base} と、書く先の今の物が全て同じ" if base is not None else ""), file=out)
        for _, _, name, there in write:
            print(f"  {'替える' if there else '足す'}：{name}", file=out)
        for name, why in human:
            print(f"  {why}：{name}", file=out)
        if a.dry_run:
            print("=== RESTORE UPDATE DRY-RUN（何も書いていない） ===", file=out)
            return 0
        stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        aside = apply_update(write, a.work, stamp)
        if any(w[3] for w in write):
            print(f"== 今の物を退けた：{aside}", file=out)
        print(f"=== RESTORE UPDATE DONE（書いた {len(write)}） ===", file=out)
        return 0
    except (Stop, OSError, ValueError, KeyError) as e:
        print(f"=== RESTORE STOP：{e} ===", file=out)
        return 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
