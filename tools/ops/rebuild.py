#!/usr/bin/env python3
"""空のサーバから体制を作り直す（#375：Claude は段 0〜10、Codex は起動の前まで）。入口は rebuild.sh。

    rebuild.sh up --engine claude|codex|both [--until p] [--answers <ファイル>] [--with gpu,lean] [--json]
    rebuild.sh plan | check [--json]

終了の値：0 済み／1 違う・失敗／2 まだ無い・使い方の誤り／3 未（人の手が要る・残りが在る）。
在る物は消さず、上書きしない。認証の中身は読まない。画面には道・氏名・宛先を出さない（命令の出力は状態の置き場の log）。
版・モデル・役は正本（project.toml・engines.toml・lock）、入れる道具の固定は rebuild-pins.toml から読む。固定が無い物は止まる。
--root は試験用：全部の道をその下に移し、その外への書き込みと、その外の命令を断る。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
import types
import uuid

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import role_start  # noqa: E402

DONE, TODO, DIFF = "済み", "未", "違う"
MISSING = "無い"         # この版に道具が無い（在るように書かない）
NO_LAUNCH = "Codex の起動と復帰の道具（#356）が無い。Codex の役は起こしていない"
ORDER = "pkvtn"          # 起こす順（#375 の段 9）。役の一覧そのものは project.toml
LOST = "戻らない物：push していない変更、会話の履歴、走りの生の状態（研究の 8141322690：計算し直し）、役の私的な控え、認証。"
AI_ENV = ("CLAUDECODE", "CODEX_SANDBOX", "CODEX_THREAD_ID")   # AI の道具の中から流した印（在れば、人の手とは数えない）


class Stop(Exception):
    def __init__(self, why: str, code: int = 1):
        super().__init__(why)
        self.code = code


class Human:
    """人の手。端末が無い・AI の道具の中なら、代わりに答える道は無い。"""

    def present(self) -> bool:
        return sys.stdin.isatty() and sys.stdout.isatty() and not any(os.environ.get(k) for k in AI_ENV)

    def ask(self, question: str) -> str:
        return input(question + " > ").strip()


class Ctx:
    def __init__(self, a: argparse.Namespace, human: Human):
        self.a, self.human, self.rows = a, human, []
        self.root = os.path.realpath(a.root) if a.root else ""
        if self.root == os.sep:
            raise Stop("--root に / は使えない", 2)
        if a.profile and not self.root:
            raise Stop("--profile は、--root の時だけ", 2)
        at = lambda p: self.root + p if self.root else p                                     # noqa: E731
        self.home = at("/home") if self.root else os.path.expanduser("~")
        self.opt, self.proc, self.etc = at("/opt"), at("/proc"), at("/etc")
        self.bin, self.statedir, self.lean = at("/usr/local/bin"), at("/var/lib/arh-rebuild"), at("/opt/crest-lean")
        self.path = os.pathsep.join([self.bin, at("/bin")]) if self.root else os.environ.get("PATH", os.defpath)
        self.place = os.path.abspath(a.place or os.path.join(self.home, "team"))
        self.common = os.path.abspath(a.common or os.path.join(self.home, "work"))
        for p in (self.place, self.common):
            self.inside(p)
        self.tool_dir = os.path.join(self.opt, "arh-tool")
        self.local = os.path.join(self.opt, "arh-tool-local")
        self.venv = os.path.join(self.common, "venv")
        self.own_profile = a.profile or os.path.join(HERE, "..", "..", "profiles", "basilisk-cupy")
        try:
            with open(os.path.join(self.statedir, "journal.json"), encoding="utf-8") as f:
                self.journal = json.load(f)
        except FileNotFoundError:
            self.journal = {}
        # 指定が無い時（plan・check）は、始めた時の指定
        self.engine = a.engine or self.journal.get("started", {}).get("engine") or "claude"
        self.engines = ("claude", "codex") if self.engine == "both" else (self.engine,)

    # ---- 道と書き込み ----
    def inside(self, path: str) -> str:
        if self.root:
            real = os.path.realpath(path)
            if real != self.root and not real.startswith(self.root + os.sep):
                raise Stop("移し先（--root）の外を使おうとした")
        return path

    def mkdir(self, path: str, mode: int = 0o755) -> str:
        os.makedirs(self.inside(path), mode=mode, exist_ok=True)
        return path

    def put(self, path: str, data: bytes, mode: int = 0o600) -> None:
        """無ければ書く。同じなら何もしない。違えば止まる。"""
        self.inside(path)
        if os.path.lexists(path):
            if os.path.islink(path) or read(path) != data:
                raise Stop(f"{os.path.basename(path)} が在り、中身が違う（上書きしない）")
            return
        self.mkdir(os.path.dirname(path))
        fd, tmp = tempfile.mkstemp(prefix=os.path.basename(path) + ".new-", dir=os.path.dirname(path))
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, path)

    def note(self, **kw) -> None:
        self.journal.update(kw)
        self.mkdir(self.statedir, 0o700)
        path = self.inside(os.path.join(self.statedir, "journal.json"))
        with open(path + ".new", "w", encoding="utf-8") as f:
            json.dump(self.journal, f)
        os.replace(path + ".new", path)

    # ---- 外の命令 ----
    def which(self, name: str) -> str | None:
        return shutil.which(name, path=self.path)

    def tool(self, name: str) -> str:
        p = name if os.sep in name else self.which(name)
        if not p or not os.path.isfile(p):
            raise Stop(f"命令 {os.path.basename(name)} が無い")
        return self.inside(p)

    def env(self) -> dict[str, str]:
        if not self.root:
            return dict(os.environ)
        return {"PATH": self.path, "HOME": self.home, "GIT_CONFIG_GLOBAL": os.path.join(self.home, ".gitconfig"), "LANG": "C.UTF-8"}

    def run(self, *cmd: str, cwd: str | None = None, timeout: int = 1800) -> tuple[int, str]:
        """(終了, 標準出力)。出力は画面に出さない。"""
        try:
            p = subprocess.run([self.tool(cmd[0]), *cmd[1:]], capture_output=True, text=True, env=self.env(), cwd=cwd,
                               stdin=subprocess.DEVNULL, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired):
            return 127, ""
        return p.returncode, p.stdout

    def must(self, *cmd: str, cwd: str | None = None, extra: dict[str, str] | None = None) -> str:
        """変える命令。出力は log に足す。"""
        self.mkdir(self.statedir, 0o700)
        log = self.inside(os.path.join(self.statedir, "log"))
        with open(os.open(log, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600), "a") as f:
            rc = subprocess.run([self.tool(cmd[0]), *cmd[1:]], stdout=f, stderr=f, env={**self.env(), **(extra or {})}, cwd=cwd,
                                stdin=subprocess.DEVNULL).returncode
        if rc:
            raise Stop(f"{os.path.basename(cmd[0])} が終了 {rc}（出力は状態の置き場の log）")
        return ""

    def git(self, *args: str) -> None:
        self.must("git", "-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential", *args)

    # ---- 正本 ----
    def profile(self) -> str:
        shared = os.path.join(self.tool_dir, "profiles", "basilisk-cupy")
        return shared if self.journal.get("tool_ready") and os.path.isfile(os.path.join(shared, "project.toml")) else self.own_profile

    def project(self, own: bool = False) -> dict:
        """own：入れる物の固定は、いつも流している写しの正本で読む（途中で読み先が替わらない）。"""
        with open(os.path.join(self.own_profile if own else self.profile(), "project.toml"), "rb") as f:
            return tomllib.load(f)

    def roles(self) -> list[str]:
        ids = self.project()["roles"]
        order = sorted(ids, key=lambda r: ORDER.index(r) if r in ORDER else len(ORDER))
        return [r for r in order if not self.a.until or r == self.a.until]

    def repo(self, name: str) -> tuple[str, str]:
        url = self.project()["repositories"][name]["url"]
        return url, url.rsplit("/", 1)[-1].removesuffix(".git")

    def research(self) -> str:
        return os.path.join(self.common, self.repo("research")[1])

    def python(self) -> str:
        return "python" + self.project(own=True)["dependencies"]["python"]


def read(path: str) -> bytes | None:
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def sha(path: str) -> str:
    data = read(path)
    return "" if data is None else hashlib.sha256(data).hexdigest()


def free_bytes(path: str) -> int:
    return shutil.disk_usage(path).free


def meminfo(c: "Ctx", key: str) -> int:
    """<proc>/meminfo の値（KiB）。読めなければ 0（段 0 の線で止まる側）。"""
    m = re.search(rf"^{key}:\s*(\d+)", (read(os.path.join(c.proc, "meminfo")) or b"").decode(), re.M)
    return int(m[1]) if m else 0


# ---- 入れる道具の固定 ----
NEW_PIN = "新しい版を人が選んで、profiles/basilisk-cupy/rebuild-pins.toml の 1 枚を PR で替える（最新は入れない）"


def pin(c: "Ctx", name: str) -> dict[str, str] | None:
    try:
        with open(os.path.join(c.own_profile, "rebuild-pins.toml"), "rb") as f:
            p = tomllib.load(f)[name]
        ok = (re.fullmatch(r"\d+\.\d+\.\d+", p["version"]) and re.fullmatch(r"[0-9a-f]{64}", p["sha256"])
              and p["url"].startswith("https://") and p["source"] and re.fullmatch(r"\d{4}-\d{2}-\d{2}", p["copied"]))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return p if ok else None


def fetch(c: "Ctx", name: str) -> str:
    """固定の物を一時の場所に取り、SHA-256 を照らす。取れた物の道。失敗した物も消さない。"""
    p = pin(c, name)
    if not p:
        raise Stop(f"{name} の固定が無いか読めない。{NEW_PIN}")
    fd, tmp = tempfile.mkstemp(prefix=f"{name}.download-", dir=c.mkdir(c.statedir, 0o700))
    os.close(fd)
    try:
        c.must("curl", "-fsSL", "--proto", "=https", "-o", tmp, p["url"])
    except Stop:
        raise Stop(f"固定の {name} {p['version']} が取れない（配布に無いか、網）。配布に無い時は、{NEW_PIN}") from None
    if sha(tmp) != p["sha256"]:
        raise Stop(f"取った {name} の SHA-256 が固定と違う（残した：状態の置き場の {os.path.basename(tmp)}）。{NEW_PIN}")
    return tmp


# ---- 段 0 照らし ----
def existing(c: Ctx) -> list[str]:
    seen = {"共有の道具": c.tool_dir, "共有の hook": os.path.join(c.opt, "arh-hooks"), "非公開の設定": c.local, "Lean の共有": c.lean,
            "体制": c.place, "研究のクローン": c.research(), "venv": c.venv, "Claude の利用者の場所": os.path.join(c.home, ".claude"),
            "Codex の利用者の場所": os.path.join(c.home, ".codex")}
    out = [k for k, p in seen.items() if os.path.lexists(p)]
    return out + [n for n in ("claude", "codex") if c.which(n)]


def here(c: Ctx) -> dict:
    return {"place": c.place, "common": c.common, "engine": c.engine}


def check0(c: Ctx):
    started = c.journal.get("started")
    if started:
        return (DONE, "") if started == here(c) else (DIFF, "前の続きと、場所か道具の指定が違う")
    found = existing(c)
    return (DIFF, "空のサーバでない：" + "・".join(found)) if found else (TODO, "")


def do0(c: Ctx):
    if platform.system() != "Linux" or platform.machine() != "x86_64" or not c.which("apt-get"):
        raise Stop("Linux x86_64 で apt の在るサーバだけ")
    if "gpu" in c.a.extras and not c.which("nvidia-smi"):
        raise Stop("GPU のドライバが見えない（--with gpu）")
    if c.which("curl") and c.run("curl", "-fsSI", c.repo("harness")[0], timeout=30)[0]:
        raise Stop("GitHub に届かない")
    for name in (*(PIN_NAMES[e] for e in c.engines), "elan"):
        p = pin(c, name)
        print(f"== 固定：{name} {p['version']}（写した日 {p['copied']}）" if p else f"== 固定：{name} は無いか読めない", file=sys.stderr)
    lean = "lean" in c.a.extras
    free, total, avail = free_bytes(c.root or os.sep), meminfo(c, "MemTotal"), meminfo(c, "MemAvailable")
    print(f"== 空きの容量 {free >> 30} GB、メモリ {total >> 20} GB", file=sys.stderr)
    # 始めに止まる線（続きの回では見ない）
    disk = 30 if lean else 20      # Lean の共有が約 4.6 GB、クローンは 1 つ約 0.4 GB で役の数だけ要る／arh doctor が 20 GB で警告
    if free < disk << 30:
        raise Stop(f"空きの容量が {disk} GB 未満")
    if total < 7 << 20:            # 8 GB の入れ物で通す
        raise Stop("メモリ（MemTotal）が 7 GiB 未満")
    if lean and avail < 10 << 20:  # team-rebuild.md の 7 節の check.py setup は 10 GB 以上
        raise Stop("--with lean は、使えるメモリ（MemAvailable）が 10 GiB 以上")
    c.note(started=here(c))


# ---- 段 1 包み ----
def packages(c: Ctx) -> list[str]:
    py = c.python()
    return ["git", "gh", py, py + "-venv", "tmux", "curl", "ca-certificates"]


def check1(c: Ctx):
    if not c.which("dpkg-query"):
        return TODO, "dpkg-query が無い"
    lack = [p for p in packages(c) if "install ok installed" not in c.run("dpkg-query", "-W", "-f=${Status}", p)[1]]
    return (TODO, "無い包み：" + " ".join(lack)) if lack else (DONE, "")


def do1(c: Ctx):
    c.must("apt-get", "update")
    c.must("apt-get", "install", "-y", *packages(c))


# ---- 段 2 AI の道具 ----
PIN_NAMES = {"claude": "claude_code", "codex": "codex"}
# 配布の包みの中の道（experiments/codex-lab/install と同じ 2 つ。同じ場所に並べて置く）
CODEX_FILES = {n: f"package/vendor/x86_64-unknown-linux-musl/{d}/{n}" for n, d in (("codex", "bin"), ("bwrap", "codex-resources"))}


def check2_claude(c: Ctx):
    p, dst = pin(c, "claude_code"), os.path.join(c.bin, "claude")
    if not p:
        return TODO, "Claude Code の固定が rebuild-pins.toml に無いか読めない"
    if not os.path.lexists(dst):
        return TODO, ""
    return (DONE, "") if sha(dst) == p["sha256"] else (DIFF, "claude が固定の SHA-256 と違う（自動の更新でも替わり得る）")


def check2_codex(c: Ctx):
    p, got = pin(c, "codex"), c.journal.get("codex")
    if not p:
        return TODO, "Codex の固定が rebuild-pins.toml に無いか読めない"
    there = [n for n in CODEX_FILES if os.path.lexists(os.path.join(c.bin, n))]
    if not got:
        return (DIFF, "codex か bwrap が在るが、この台本の記録が無い") if there else (TODO, "")
    if got["package"] != p["sha256"]:
        return DIFF, "Codex の固定が、入れた時の物と違う"
    if any(sha(os.path.join(c.bin, n)) != got[n] for n in there):
        return DIFF, "codex か bwrap が、固定の包みから入れた物と違う"
    return (DONE, "") if len(there) == len(CODEX_FILES) else (TODO, "")


CHECK2 = {"claude": check2_claude, "codex": check2_codex}


def check2(c: Ctx):
    got = [CHECK2[e](c) for e in c.engines]
    for state in (DIFF, TODO):
        notes = [n for s, n in got if s == state]
        if notes:
            return state, "・".join(n for n in notes if n)
    return DONE, ""


def install_claude(c: Ctx):
    c.mkdir(c.bin)
    tmp = fetch(c, "claude_code")
    os.chmod(tmp, 0o755)
    os.replace(tmp, os.path.join(c.bin, "claude"))


def install_codex(c: Ctx):
    tmp = fetch(c, "codex")
    data = {}
    with tarfile.open(tmp, "r:gz") as tar:            # 名指しの 2 つだけを読む（展開しない）
        for name, member in CODEX_FILES.items():
            try:
                found = tar.getmember(member)
            except KeyError:
                found = None
            if not found or not found.isfile():
                raise Stop(f"Codex の包みに {name} が無い。{NEW_PIN}")
            data[name] = tar.extractfile(found).read()
    c.note(codex={"package": pin(c, "codex")["sha256"], **{n: hashlib.sha256(d).hexdigest() for n, d in data.items()}})
    for name, body in data.items():
        c.put(os.path.join(c.bin, name), body, 0o755)
    print(f"== 残した一時の物（状態の置き場）：{os.path.basename(tmp)}", file=sys.stderr)


def do2(c: Ctx):
    for e in c.engines:
        if CHECK2[e](c)[0] != DONE:
            {"claude": install_claude, "codex": install_codex}[e](c)


# ---- 段 3 ログイン ----
LOGINS = {"gh": (("auth", "status"), ("auth", "login")), "claude": (("auth", "status"), ("auth", "login")),
          "codex": (("login", "status"), ("login", "--device-auth"))}


def logins(c: Ctx) -> list[tuple]:
    return [(n, *LOGINS[n]) for n in ("gh", *c.engines)]


def logged(c: Ctx, name: str, status: tuple) -> bool:
    return bool(c.which(name)) and c.run(name, *status, timeout=60)[0] == 0


def check3(c: Ctx):
    lack = [n for n, s, _ in logins(c) if not logged(c, n, s)]
    if lack:
        return TODO, "ログインが未：" + "・".join(lack)
    return (DONE, "") if c.journal.get("old_server_stopped") else (TODO, "前のサーバが止まったかの確認が未")


def do3(c: Ctx):
    if not c.human.present():
        raise Stop("ログインと確認は人が要る。端末で、同じ命令を流す", 3)
    for name, status, login in logins(c):
        if not logged(c, name, status):
            if subprocess.run([c.tool(name), *login], env=c.env()).returncode or not logged(c, name, status):
                raise Stop(f"{name} のログインが済んでいない", 3)
    if not c.journal.get("old_server_stopped"):
        repo = c.repo("research")[0].removeprefix("https://github.com/").removesuffix(".git")
        rc, out = c.run("gh", "api", f"repos/{repo}/issues/comments?sort=updated&direction=desc&per_page=1", "--jq", ".[0].updated_at")
        when = out.strip() if rc == 0 and re.fullmatch(r"[0-9TZ:\-]{10,25}", out.strip()) else "読めない"
        if c.human.ask(f"研究の直近の投稿のコメントは {when}。前のサーバは止まっていますか（yes と打つ）") != "yes":
            raise Stop("前のサーバが止まった確認が無い", 3)
        c.note(old_server_stopped=True)


# ---- 段 4 共有の道具 ----
HOOKS = (("SessionStart", "startup|clear|compact", "session_start.py"), ("PreToolUse", "Bash|Monitor", "no_wait.py"))


def user_settings(c: Ctx) -> tuple[str, dict]:
    hooks: dict = {}
    for event, matcher, name in HOOKS:
        cmd = f"python3 -I {os.path.join(c.opt, 'arh-hooks', name)}"
        hooks[event] = [{"matcher": matcher, "hooks": [{"type": "command", "command": cmd, "timeout": 10}]}]
    return os.path.join(c.home, ".claude", "settings.json"), {"hooks": hooks}


def head(c: Ctx, ref: str) -> str:
    rc, out = c.run("git", "--no-optional-locks", "-C", c.tool_dir, "rev-parse", ref)
    return out.strip() if rc == 0 and re.fullmatch(r"[0-9a-f]{40}", out.strip()) else ""


def hooks_registered(c: Ctx) -> bool:
    path, want = user_settings(c)
    try:
        got = json.loads(read(path) or b"{}")["hooks"]
        return all(e in got.get(k, []) for k, v in want["hooks"].items() for e in v)
    except (ValueError, KeyError, TypeError, AttributeError):
        return False


def check4(c: Ctx):
    if not os.path.lexists(c.tool_dir):
        return TODO, ""
    tag = c.journal.get("tag")
    if not tag:
        return DIFF, "共有の道具が在るが、この台本の記録が無い"
    if not c.journal.get("tool_ready"):
        return TODO, "途中"
    h = head(c, "HEAD")
    pinned = (read(os.path.join(c.local, "pin")) or b"").decode().strip()
    if not h or h != head(c, f"refs/tags/{tag}^{{commit}}") or pinned != h:
        return DIFF, "版か pin が違う"
    return (DONE, "") if hooks_registered(c) else (DIFF, "利用者の設定の hook が無い（在る設定は書き換えない。人が 2 つ足す）")


def do4(c: Ctx):
    url, _ = c.repo("harness")
    tag = c.journal.get("tag")
    if not tag:
        rc, out = c.run("gh", "release", "list", "-R", url.removeprefix("https://github.com/").removesuffix(".git"),
                        "--json", "tagName,isLatest,isDraft,isPrerelease")
        try:
            tags = [r["tagName"] for r in json.loads(out) if r["isLatest"] and not r["isDraft"] and not r["isPrerelease"]] if rc == 0 else []
        except (ValueError, KeyError, TypeError):
            tags = []
        if len(tags) != 1 or not re.fullmatch(r"[A-Za-z0-9][\w.\-]*", tags[0]):
            raise Stop("承認済みの最新のリリースが 1 つに決まらない")
        tag = tags[0]
        c.note(tag=tag)
    if not os.path.lexists(c.tool_dir):
        c.mkdir(c.opt)
        c.git("clone", "-q", url, c.inside(c.tool_dir))
    want = head(c, f"refs/tags/{tag}^{{commit}}")
    if not want:
        raise Stop("共有の道具に、タグが無いか読めない（人が退けてから、同じ命令）")
    if head(c, "HEAD") != want:
        c.must("git", "-C", c.tool_dir, "checkout", "-q", "--detach", f"refs/tags/{tag}")
    src = lambda *p: read(os.path.join(c.tool_dir, *p))                                     # noqa: E731
    copies = [(os.path.join(c.opt, "arh-hooks", n), src("tools", "ops", "hooks", n), 0o644) for _, _, n in HOOKS]
    template = os.path.join(c.local, "git-template")
    copies.append((os.path.join(template, "hooks", "pre-push"), src("arh", "hooks", "pre-push"), 0o755))
    for dst, data, mode in copies:
        if data is None:
            raise Stop("共有の道具に、写す元が無い")
        c.put(dst, data, mode)
    c.put(os.path.join(c.local, "pin"), (want + "\n").encode(), 0o644)
    rc, now = c.run("git", "config", "--global", "--get", "init.templateDir")
    if rc == 0 and now.strip() != template:
        raise Stop("init.templateDir が別の値で在る")
    if rc:
        c.must("git", "config", "--global", "init.templateDir", template)
    path, want_settings = user_settings(c)
    if not os.path.lexists(path):
        c.put(path, (json.dumps(want_settings, indent=2) + "\n").encode())
    c.note(tool_ready=True)


# ---- 段 5 非公開の設定 ----
KEYS = {"real_name": "氏名（禁止の一覧に入る。公開しない）", "private_email": "非公開のメール（禁止の一覧に入る）",
        "author_name": "commit の作者の名", "author_email": "commit の作者の noreply アドレス", "usage": "このホストの使い方（1 行）"}


def leak_path(c: Ctx) -> str:
    return os.path.join(c.local, "leak-local.toml")


def leak_ok(c: Ctx) -> bool:
    try:
        with open(leak_path(c), "rb") as f:
            v = tomllib.load(f)["forbidden"]
        return bool(v) and all(isinstance(x, str) and x.strip() for x in v)
    except (OSError, ValueError, KeyError, TypeError):
        return False


def check5(c: Ctx):
    host, conf = os.path.join(c.statedir, "HOST.md"), os.path.join(c.local, "ledger.conf")
    if os.path.lexists(leak_path(c)) and not leak_ok(c):
        return DIFF, "禁止の一覧が空か読めない"
    if not (leak_ok(c) and os.path.isfile(host) and os.path.isfile(conf)):
        return TODO, ""
    if re.search(r"<[^<>\n]*[^\x00-\x7f][^<>\n]*>", read(host).decode("utf-8", "replace")):
        return TODO, "HOST.md に空欄 <…> が残っている（人が状態の置き場の HOST.md を埋める）"
    if any(c.run("git", "config", "--global", "--get", k)[0] for k in ("user.name", "user.email")):
        return TODO, "commit の作者が未"
    return DONE, ""


def answers(c: Ctx) -> dict:
    if not c.human.present():
        raise Stop("非公開の値は人が答える。端末で、同じ命令を流す", 3)
    got: dict = {}
    if c.a.answers:
        st = os.stat(c.inside(c.a.answers))
        if st.st_mode & 0o077:
            raise Stop("--answers のファイルは 0600 にする")
        with open(c.a.answers, "rb") as f:
            got = tomllib.load(f)
    for k, q in KEYS.items():
        got[k] = str(got.get(k) or c.human.ask(q))
        if not got[k].strip() or "\n" in got[k]:
            raise Stop(f"値 {k} が空か、行が複数")
    if "noreply" not in got["author_email"]:
        raise Stop("作者のアドレスは noreply の物にする")
    return got


def do5(c: Ctx):
    host, conf = os.path.join(c.statedir, "HOST.md"), os.path.join(c.local, "ledger.conf")
    if not (leak_ok(c) and os.path.isfile(host) and os.path.isfile(conf)
            and not any(c.run("git", "config", "--global", "--get", k)[0] for k in ("user.name", "user.email"))):
        v = answers(c)
        names = c.run("hostname")[1].split() + c.run("hostname", "-I")[1].split()
        if not names:
            raise Stop("ホスト名が読めない")
        ledger = os.path.join(c.research(), "tools", "ops", "ledger.sh")
        if not os.path.lexists(host):
            base = read(os.path.join(c.tool_dir, "docs", "host-notes-template.md"))
            if base is None:
                raise Stop("HOST.md の雛形が無い")
            more = (f"\n## このホストの値（rebuild が書いた）\n- 使い方：{v['usage']}\n- 体制：{c.place}\n- 共通：{c.common}\n"
                    f"- 仮想環境：{c.venv}\n- 台帳の入口：{ledger}\n- ホスト名とアドレス：{' '.join(names)}\n"
                    f"- コア {os.cpu_count()}、メモリ {meminfo(c, 'MemTotal') >> 20} GB\n")
            c.put(host, base + more.encode())
        if not os.path.lexists(leak_path(c)):
            words = [c.place, c.common, c.tool_dir, *(os.path.join(c.home, "." + e) for e in c.engines),
                     v["real_name"], v["private_email"],
                     *names, *map(str, v.get("forbidden", []))]
            body = ", ".join(json.dumps(w, ensure_ascii=False) for w in dict.fromkeys(words) if w.strip())
            c.put(leak_path(c), f"forbidden = [{body}]\n".encode())
        if not os.path.lexists(conf):
            c.mkdir(os.path.join(c.common, "ledger"), 0o700)
            c.put(conf, (f"BUDGET_DIR={os.path.join(c.common, 'ledger')}\nBUDGET_ROOT={c.place}\nBUDGET_PAUSE={c.place}\n"
                         f"BUDGET_PYTHON={os.path.join(c.venv, 'bin', 'python')}\n").encode())
        for key, val in (("user.name", v["author_name"]), ("user.email", v["author_email"])):
            rc, now = c.run("git", "config", "--global", "--get", key)
            if rc:
                c.must("git", "config", "--global", key, val)
            elif now.strip() != val:
                raise Stop(f"git の {key} が別の値で在る")


# ---- 段 6 研究 ----
def lock_file(c: Ctx) -> str:
    return os.path.join(c.research(), c.project()["runtimes"]["impl" if "gpu" in c.a.extras else "design"]["requirements"])


def check6(c: Ctx):
    if os.path.lexists(c.research()):
        rc, url = c.run("git", "--no-optional-locks", "-C", c.research(), "remote", "get-url", "origin")
        if rc or url.strip() != c.repo("research")[0]:
            return DIFF, "研究のクローンの取り先が違う"
    if os.path.lexists(c.venv) and not c.journal.get("venv_ours"):
        return DIFF, "venv が在るが、この台本の記録が無い"
    done = c.journal.get("venv_lock")
    if done and done != sha(lock_file(c)):
        return DIFF, "lock が、入れた時の物と違う"
    if not done or not os.path.isdir(c.research()):
        return TODO, ""
    if "lean" not in c.a.extras:
        return DONE, ""
    if os.path.lexists(c.lean) and not c.journal.get("lean_ours"):
        return DIFF, "Lean の共有が在るが、この台本の記録が無い"
    got, p = c.journal.get("lean"), pin(c, "elan")
    if not got:
        return TODO, ""
    return (DONE, "") if p and got == p["sha256"] else (DIFF, "elan の固定が、入れた時の物と違う")


def lean(c: Ctx):
    """固定の elan を取って Lean の共有の場所に入れ、研究の formal/check.py setup。"""
    home = os.path.join(c.lean, "elan")
    env = {"ELAN_HOME": home}
    c.note(lean_ours=True)
    c.mkdir(home)
    p = pin(c, "elan")
    if not p:
        raise Stop(f"elan の固定が無いか読めない。{NEW_PIN}")
    if not os.path.isfile(os.path.join(home, "bin", "elan")):
        tmp = fetch(c, "elan")
        with tarfile.open(tmp, "r:gz") as tar:
            found = tar.getmembers()
            if [(m.name, m.isfile()) for m in found] != [("elan-init", True)]:
                raise Stop(f"elan の包みの中身が elan-init の 1 つでない。{NEW_PIN}")
            data = tar.extractfile(found[0]).read()
        unpack = tempfile.mkdtemp(prefix="elan.unpack-", dir=c.statedir)
        init = os.path.join(unpack, "elan-init")
        c.put(init, data, 0o700)
        print(f"== 残した一時の物（状態の置き場）：{os.path.basename(tmp)}、{os.path.basename(unpack)}", file=sys.stderr)
        c.must(init, "-y", "--no-modify-path", "--default-toolchain", "none", extra=env)
    c.must(c.python(), "-I", os.path.join(c.research(), "formal", "check.py"), "setup", cwd=c.research(), extra=env)
    c.note(lean=p["sha256"])


def do6(c: Ctx):
    if not os.path.lexists(c.research()):
        c.mkdir(c.common)
        c.git("clone", "-q", c.repo("research")[0], c.inside(c.research()))
    if not c.journal.get("venv_lock"):
        lock = lock_file(c)
        if not sha(lock):
            raise Stop("lock が無い")
        c.note(venv_ours=True)
        c.must(c.python(), "-m", "venv", c.inside(c.venv))
        c.must(os.path.join(c.venv, "bin", "pip"), "install", "--require-hashes", "-r", lock)
        c.note(venv_lock=sha(lock))
    if "lean" in c.a.extras and not c.journal.get("lean"):
        lean(c)


# ---- 段 7 体制 ----
def team(c: Ctx, *args: str) -> tuple[str, ...]:
    return (c.python(), "-I", os.path.join(c.tool_dir, "tools", "ops", "team.py"), *args)


def engine_dir(c: Ctx) -> str:
    """同じ正本（project.toml・engines.toml・CLAUDE.md・rules.md・役の札）から engine_profile.py が作る写し。版と深さは profile.json。"""
    return os.path.join(c.place, ".arh-engine")


def engine_build(c: Ctx) -> tuple[str, ...]:
    return (c.python(), "-I", os.path.join(c.tool_dir, "tools", "ops", "engine_profile.py"), engine_dir(c))


def agents(c: Ctx) -> list[tuple[str, str]]:
    """役ごとの (写しの元, 役の場所の AGENTS.md)。"""
    return [(os.path.join(engine_dir(c), "codex", r.upper(), "AGENTS.md"), os.path.join(c.place, f"session-{r}", "AGENTS.md"))
            for r in sorted(c.project()["roles"])]


def check_agents(c: Ctx) -> tuple[str, str]:
    pairs = [(read(src), read(dst)) for src, dst in agents(c)]
    if any(a is not None and b is not None and a != b for a, b in pairs):
        return DIFF, "AGENTS.md が、正本から作った物と違う（上書きしない）"
    return (TODO, "役の AGENTS.md が未") if any(a is None or b is None for a, b in pairs) else (DONE, "")


def check7(c: Ctx):
    if not os.path.lexists(c.place):
        return TODO, ""
    if c.run(*team(c, "check", c.place))[0]:
        return DIFF, "team.py check が通らない"
    return check_agents(c) if "codex" in c.engines else (DONE, "")


def do7(c: Ctx):
    if not os.path.lexists(c.place):
        c.mkdir(os.path.dirname(c.place))
        c.must(*team(c, "build", c.inside(c.place), "--host-file", os.path.join(c.statedir, "HOST.md"), "--clones", "--opt", c.opt))
    if "codex" in c.engines:
        c.inside(engine_dir(c))
        c.must(*engine_build(c))                     # 在って正本と違えば、engine_profile.py が断る
        for src, dst in agents(c):
            data = read(src)
            if data is None:
                raise Stop("engine_profile.py の出力に、役の AGENTS.md が無い")
            c.put(dst, data, 0o644)


# ---- 段 8 台帳 ----
def ledger(c: Ctx) -> str:
    return os.path.join(c.research(), "tools", "ops", "ledger.sh")


def meters(c: Ctx) -> int:
    found = {b"budget.py": 0, b"ledger.sh": 0}          # 入口の shell が残る形でも、2 本と数えない
    for pid in os.listdir(c.proc) if os.path.isdir(c.proc) else []:
        args = (read(os.path.join(c.proc, pid, "cmdline")) or b"").split(b"\0") if pid.isdigit() else []
        if b"meter" in args:
            for name in found:
                found[name] += any(a.endswith(name) for a in args)
    return found[b"budget.py"] or found[b"ledger.sh"]


def check8(c: Ctx):
    n = meters(c)
    return (TODO, "計器が動いていない") if not n else (DONE, "") if n == 1 else (DIFF, f"計器が {n} 本")


def do8(c: Ctx):
    out = c.inside(os.path.join(c.mkdir(os.path.join(c.common, "ledger"), 0o700), "meter.out"))
    with open(out, "a") as f:
        p = subprocess.Popen([c.tool(ledger(c)), "meter"], stdout=f, stderr=f, stdin=subprocess.DEVNULL, env=c.env(),
                             start_new_session=True)
    for _ in range(max(1, c.a.wait)):
        if meters(c) or p.poll() not in (None, 0):
            break
        time.sleep(1)
    if c.run(ledger(c), "show", timeout=60)[0]:
        raise Stop("台帳の show が通らない")


# ---- 段 9 起動 ----
def listed(c: Ctx) -> list[str]:
    try:
        return [r.lower() for r, _ in role_start.listing(c.tool("claude"), c.place)]
    except role_start.Refuse as e:
        raise Stop(str(e)) from None


def seen(c: Ctx, session: str) -> set[str]:
    folder = re.sub(r"[^A-Za-z0-9]", "-", c.place)
    return role_start.answered(os.path.join(c.home, ".claude", "projects", folder, f"{session}.jsonl"))


def check9(c: Ctx):
    if "claude" not in c.engines:
        return TODO, f"{MISSING}：{NO_LAUNCH}"
    if not c.which("claude") or not os.path.isdir(c.place):
        return TODO, ""
    now, sessions = listed(c), c.journal.get("sessions", {})
    for r in c.roles():
        if now.count(r) > 1:
            return DIFF, f"{r.upper()} の会話が複数"
        if r in now and r in sessions and seen(c, sessions[r]) != {c.project()["roles"][r]["model"]}:
            return DIFF, f"{r.upper()} の版が違うか読めない（人が見て止める）"
    lack = [r.upper() for r in c.roles() if r not in now]
    return (TODO, "起きていない役：" + " ".join(lack)) if lack else (DONE, "")


def again(c: Ctx, until: str | None = None) -> str:
    extra = f" --with {','.join(sorted(c.a.extras))}" if c.a.extras else ""
    extra += "".join(f" --{k} <同じ場所>" for k in ("place", "common") if getattr(c.a, k))
    return f"tools/ops/rebuild.sh up --engine {c.engine}" + (f" --until {until}" if until else "") + extra


def show(c: Ctx, rows: list[tuple[str, str]]) -> None:
    if not c.a.json:
        print("\n".join(f"{s}\t{n}" for n, s in rows))
    c.rows = [{"name": n, "state": s} for n, s in rows]


def do9(c: Ctx):
    if "claude" not in c.engines:                    # Codex だけ：起こさない。段 10 の表をここで出して止まる
        show(c, table(c, False))
        raise Stop(f"{MISSING}：{NO_LAUNCH}", 3)
    if not c.human.present():
        raise Stop(f"会話の起動は人が流す。端末に貼る 1 行：{again(c, c.a.until)}", 3)
    role_start.PROJECT = os.path.join(c.profile(), "project.toml")
    for r in c.roles():
        now = listed(c)
        if r in now:
            continue
        session = str(uuid.uuid4())
        a = types.SimpleNamespace(claude=c.tool("claude"), tmux=c.tool("tmux"), place=c.place)
        cmd = role_start.command(a, r.upper(), session)
        model = role_start.wanted(r.upper())[1]
        c.note(sessions={**c.journal.get("sessions", {}), r: session})
        if c.run(*cmd, cwd=c.place, timeout=60)[0]:
            raise Stop(f"{r.upper()} を起こせたか分からない（人が見る）")
        deadline = time.monotonic() + c.a.wait
        while not (r in listed(c) and seen(c, session)) and time.monotonic() < deadline:
            time.sleep(1)
        if listed(c).count(r) != 1 or seen(c, session) != {model}:
            raise Stop(f"{r.upper()} の本数か版が違う・読めない（止めていない。人が見る）")


# ---- 段 10 確かめ ----
def table(c: Ctx, readonly: bool) -> list[tuple[str, str]]:
    rows = []
    built = os.path.isdir(c.place)
    rows.append(("team.py check", DONE if built and c.run(*team(c, "check", c.place))[0] == 0 else DIFF if built else TODO))
    for r in sorted(c.project()["roles"]):
        top = os.path.join(c.place, f"session-{r}")
        clones = [os.path.join(top, n) for n in (os.listdir(top) if os.path.isdir(top) else [])]
        gates = [(d, os.path.join(d, ".git", "hooks", "pre-push")) for d in clones]
        gates = [(d, h) for d, h in gates if os.path.isfile(h)]
        if readonly:                                              # 門は流さない
            state = DONE if gates else TODO
        else:
            state = TODO if not gates else DONE if all(c.run(h, "origin", "x", cwd=d)[0] == 0 for d, h in gates) else DIFF
        rows.append((f"{r.upper()} の push の前の門" + ("（在るかだけ）" if readonly else ""), state))
    if "claude" in c.engines:
        rows.append(("会話と副のモデルの版", DONE if built and c.run(*team(c, "models", c.place, "--opt", c.opt, "--home", c.home))[0] == 0 else TODO))
        claude, p = os.path.join(c.bin, "claude"), pin(c, "claude_code")
        rows.append(("claude の SHA-256 が固定と同じ", TODO if not os.path.isfile(claude) else DONE if p and sha(claude) == p["sha256"] else DIFF))
    if "codex" in c.engines:
        state = check_agents(c)[0] if built else TODO
        if state == DONE and not readonly:           # 在る写しが今の正本と同じか（在れば書かない）
            state = DONE if c.run(*engine_build(c))[0] == 0 else DIFF
        rows.append(("役の AGENTS.md が正本と同じ" + ("（写しの間だけ）" if readonly else ""), state))
        rows.append(("codex と bwrap が固定の包みから入れた物と同じ", check2_codex(c)[0]))
        rows.append(("Codex の門の対応（#354）", MISSING))
        rows.append(("Codex の起動と復帰（#356）", MISSING))
        rows.append(("Codex の会話のモデルの版の照らし", MISSING))
    rows.append(("台帳の計器 1 本", check8(c)[0]))
    if not readonly:                                              # show は状態を書く
        rows.append(("台帳の show", DONE if c.run(ledger(c), "show", timeout=60)[0] == 0 else DIFF))
    rows += [("各役が docs/now.md と自分の列を読んだ", "人が見る"), ("台帳の ask と研究の pytest", "人が見る")]
    return rows


def check10(c: Ctx):
    if not c.journal.get("started"):
        return TODO, ""
    rows = table(c, True)
    bad = [f"{n}：{s}" for n, s in rows if s not in (DONE, "人が見る", MISSING)]
    gone = [f"{n}：{s}" for n, s in rows if s == MISSING]
    state = DIFF if any(b.endswith(DIFF) for b in bad) else TODO if bad or "claude" not in c.engines else DONE
    return state, "・".join(bad + gone)


def do10(c: Ctx):
    if "claude" in c.engines:
        print("== 注：Claude Code の自動の更新で、版が後から替わり得る（rebuild.sh check で固定と照らす）", file=sys.stderr)
    rows = table(c, False)
    show(c, rows)
    if any(s not in (DONE, "人が見る", MISSING) for _, s in rows):
        raise Stop("確かめに通らない行が在る（表）")


STEPS = (
    ("照らし", check0, do0, "OS・空き・GPU・網と、空のサーバかを照らす", "空の別のサーバで流す"),
    ("包み", check1, do1, "apt で git・gh・python・venv・tmux・curl ほかを入れる", "root と網を確かめて、同じ命令"),
    ("AI の道具", check2, do2, "--engine の道具（Claude Code・Codex CLI）を固定の版と SHA-256 で入れる",
     "出た訳のとおり（固定の替えは PR）か、log を見て同じ命令"),
    ("ログイン", check3, do3, "gh と --engine の道具の公式のログイン（人）、前のサーバの確認（人）", "端末で人が同じ命令"),
    ("共有の道具", check4, do4, "承認済みの最新のリリースを /opt に置き、pin・hook・git のひな型を書く", "log と、言われた物を人が見て、同じ命令"),
    ("非公開の設定", check5, do5, "HOST.md・leak-local.toml・ledger.conf を作る（人が数問）", "端末で人が答えて、同じ命令"),
    ("研究", check6, do6, "研究のクローンとハッシュつきの venv", "log を見て、同じ命令"),
    ("体制", check7, do7, "team.py build --clones と check。Codex は同じ正本から役の AGENTS.md と設定", "team.py check を見て、人が直す"),
    ("台帳", check8, do8, "計器を 1 本起こして show（前の走りは続けない）", "台帳の置き場の meter.out を見て、同じ命令"),
    ("起動", check9, do9, "Claude の役の会話を 1 つずつ tmux で起こし、版を照らす（人が流す）。Codex の起動は無い（#356）",
     "tmux の会話を人が見てから、同じ命令"),
    ("確かめ", check10, do10, "確かめを機械で流し、表にする", "表の違う行を直して、同じ命令"),
)


def status(c: Ctx, check) -> tuple[str, str]:
    try:
        return check(c)
    except (Stop, OSError, ValueError, KeyError) as e:
        return TODO, str(e) if isinstance(e, Stop) else f"照らせない（{type(e).__name__}）"


def parse(argv):
    ap = argparse.ArgumentParser(prog="rebuild.sh")
    ap.add_argument("verb", choices=("up", "plan", "check"))
    ap.add_argument("--engine", choices=("claude", "codex", "both"))
    ap.add_argument("--until", choices=("p",))
    ap.add_argument("--answers")
    ap.add_argument("--with", dest="extras", default="", help="gpu,lean")
    ap.add_argument("--place", help="体制の場所（既定 ~/team）")
    ap.add_argument("--common", help="共通の場所（既定 ~/work）")
    ap.add_argument("--wait", type=int, default=180)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--root", help="試験用：全部の道を移す")
    ap.add_argument("--profile", help="試験用（--root の時だけ）")
    a = ap.parse_args(argv)
    a.extras = {x for x in a.extras.split(",") if x}
    if a.extras - {"gpu", "lean"} or (a.verb == "up" and not a.engine):
        ap.error("--with は gpu,lean。up には --engine が要る")
    return a


def main(argv: list[str] | None = None, human: Human | None = None) -> int:
    a = parse(argv)
    os.umask(0o022)
    result, code = [], 0
    try:
        c = Ctx(a, human or Human())
        if a.verb == "plan":
            result = [{"step": i, "name": s[0], "do": s[3]} for i, s in enumerate(STEPS)]
        elif a.verb == "check":
            for i, s in enumerate(STEPS):
                state, note = status(c, s[1])
                result.append({"step": i, "name": s[0], "state": state, "note": note})
            states = {r["state"] for r in result}
            code = 1 if DIFF in states else 3 if TODO in states else 0
        else:
            for i, (name, check, do, _, hint) in enumerate(STEPS):
                if a.until and i == 10:
                    break
                row = {"step": i, "name": name}
                result.append(row)
                try:
                    state, note = status(c, check)
                    if state == DIFF and i != 10:
                        raise Stop(note)
                    if state != DONE or i == 10:
                        do(c)
                        if i != 10:
                            state, note = check(c)
                            if state != DONE:
                                raise Stop(note or "済みにならない", 1)
                    # both の時は、Codex を起こしていない事を行に残す
                    row.update(state=DONE, note=f"{MISSING}：{NO_LAUNCH}" if i == 9 and "codex" in c.engines else "")
                except (Stop, OSError, ValueError, KeyError, role_start.Refuse) as e:
                    why = str(e) if isinstance(e, (Stop, role_start.Refuse)) else type(e).__name__
                    code = e.code if isinstance(e, Stop) else 1
                    row.update(state=TODO if code == 3 else DIFF, note=why, next=hint)
                    if why.startswith(MISSING):
                        row["next"] = "#356 の道具が入るまで、Codex の役は起こせない"
                    break
                finally:
                    if i >= 9 and c.rows:
                        row["table"] = c.rows
    except (Stop, OSError, ValueError, KeyError) as e:
        why = str(e) if isinstance(e, Stop) else type(e).__name__
        code = e.code if isinstance(e, Stop) else 1
        result = [{"state": DIFF, "note": why}]
    if a.json:
        print(json.dumps({"exit": code, "steps": result, "lost": LOST}, ensure_ascii=False))
    else:
        for r in result:
            print(f"段 {r.get('step', '-')} {r.get('name', '')}：{r.get('state') or r.get('do')}" + (f"（{r['note']}）" if r.get("note") else ""))
            if r.get("next"):
                print(f"  次の 1 手：{r['next']}")
        if a.verb == "up" and a.until and not code:
            print(f"P 統括まで起きた。続きは人が貼る 1 行：{again(c)}")
        if a.verb != "check":
            print(LOST)
    return code


if __name__ == "__main__":
    sys.exit(main())
