"""前提の検査（読み取りだけ）。R-DEP-1 (1)(3)、R-DEP-5、R-DEP-8、R-OPS-2

各検査は {名前, 結果（PASS・WARN・FAIL・UNKNOWN）, 詳細} を返す。何も書き込まず、プロセスに信号を送らない。
識別の情報（メール・組織の ID・トークン・ホスト名）は出さない：外部のコマンドの出力からは、決めた欄だけを取り出す。
"""

from __future__ import annotations

import json
import os
import tomllib
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from typing import Any, Callable

PASS, WARN, FAIL, UNKNOWN = "PASS", "WARN", "FAIL", "UNKNOWN"
Runner = Callable[..., subprocess.CompletedProcess]


@dataclass
class Check:
    name: str
    result: str
    detail: str

    def to_dict(self) -> dict[str, str]:
        return {"name": self.name, "result": self.result, "detail": self.detail}


def _run(run: Runner, argv: list[str], timeout: int = 20) -> subprocess.CompletedProcess | None:
    try:
        return run(argv, capture_output=True, text=True, errors="replace", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None


def _version(text: str) -> str | None:
    m = re.search(r"\d+\.\d+(\.\d+)?", text or "")
    return m.group(0) if m else None


# ---------------------------------------------------------------- 個別の検査

def check_python() -> Check:
    v = sys.version_info
    ok = v >= (3, 11)
    return Check("python", PASS if ok else FAIL, f"{v.major}.{v.minor}.{v.micro}（3.11 以上が要る：tomllib）")


def check_os(read: Callable[[str], str | None], run: Runner) -> Check:
    rel = read("/etc/os-release") or ""
    kv = dict(re.findall(r'^(\w+)="?([^"\n]*)"?$', rel, re.M))
    p = _run(run, ["systemd-detect-virt"])
    virt = p.stdout.strip() if p and p.stdout else "不明"
    if not kv:
        return Check("os", UNKNOWN, f"/etc/os-release を読めない（仮想化：{virt}）")
    return Check("os", PASS, f"{kv.get('ID', '?')} {kv.get('VERSION_ID', '?')}、カーネル {os.uname().release}、仮想化：{virt}")


def check_command(name: str, run: Runner, version_args: list[str], required: bool = True) -> Check:
    if shutil.which(name) is None:
        return Check(f"command:{name}", FAIL if required else WARN, "見つからない")
    p = _run(run, [name, *version_args])
    if p is None:
        return Check(f"command:{name}", UNKNOWN, "実行できない・時間切れ")
    if p.returncode != 0:
        return Check(f"command:{name}", FAIL, f"実行の失敗（終了の状態 {p.returncode}）")
    v = _version(p.stdout + p.stderr)  # 版は成功したときだけ読む
    return Check(f"command:{name}", PASS, f"版 {v or '不明'}")


def check_claude_version(run: Runner, pinned: str | None) -> Check:
    if shutil.which("claude") is None:
        return Check("claude:version", FAIL, "Claude Code が見つからない（利用者の操作 U-1）")
    p = _run(run, ["claude", "--version"])
    if p is None:
        return Check("claude:version", UNKNOWN, "実行できない・時間切れ")
    if p.returncode != 0:
        return Check("claude:version", FAIL, f"実行の失敗（終了の状態 {p.returncode}）")
    v = _version(p.stdout)
    if v is None:
        return Check("claude:version", UNKNOWN, "版を読めない")
    if not pinned or pinned in ("unpinned", "latest"):
        return Check("claude:version", WARN, f"{v}（設定の版が未固定）")
    if v != pinned:
        return Check("claude:version", FAIL, f"{v}（設定は {pinned}。`claude install {pinned}` で合わせる）")
    return Check("claude:version", PASS, v)


def check_claude_auth(run: Runner) -> Check:
    """`claude auth status` の JSON から、loggedIn・authMethod・loginExpiresAt だけを読む。"""
    p = _run(run, ["claude", "auth", "status"])
    if p is None:
        return Check("claude:auth", UNKNOWN, "実行できない")
    if p.returncode != 0:   # ほかの道具とそろえる：終了の状態が 0 でなければ PASS にしない（E の Minor 3）
        return Check("claude:auth", FAIL, f"認証の確認の失敗（終了の状態 {p.returncode}）")
    try:
        d = json.loads(p.stdout)
    except ValueError:
        return Check("claude:auth", UNKNOWN, "出力を読めない（形式が違う）")
    if not isinstance(d, dict):
        return Check("claude:auth", UNKNOWN, "出力の形が違う")
    logged = d.get("loggedIn")
    am = d.get("authMethod")
    method = am if isinstance(am, str) and re.fullmatch(r"[A-Za-z0-9._-]{1,30}", am) else "未知の値"
    exp = d.get("loginExpiresAt")
    exp_s = exp if isinstance(exp, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT[\d:.]+Z?", exp) else "記録なし・未知の形"
    if logged is True:
        return Check("claude:auth", PASS, f"認証済み（方式 {method}、期限 {exp_s}）")
    if logged is False:
        return Check("claude:auth", FAIL, "未認証（利用者の操作 U-1：`claude auth login` か長期のトークン）")
    return Check("claude:auth", UNKNOWN, "認証の状態の欄が無い")


_SCOPES = re.compile(r"Token scopes:\s*(.*)")
_SCOPE_NAME = re.compile(r"^[a-z:_]+$")


def check_gh_auth(run: Runner) -> Check:
    """認証の有無と、トークンの範囲（scope の名前）だけを読む。アカウント名・トークンの一部は出さない。"""
    if shutil.which("gh") is None:
        return Check("github:auth", FAIL, "gh が見つからない")
    p = _run(run, ["gh", "auth", "status"])
    if p is None:
        return Check("github:auth", UNKNOWN, "実行できない")
    if p.returncode != 0:
        return Check("github:auth", FAIL, "未認証（利用者の操作 U-2）")
    m = _SCOPES.search((p.stdout or "") + (p.stderr or ""))
    scopes = []
    if m:
        scopes = [x.strip(" '\"") for x in m.group(1).split(",")]
        scopes = [x for x in scopes if _SCOPE_NAME.match(x)]
    if not scopes:
        return Check("github:auth", PASS, "認証済み（範囲は読めない：細かい権限のトークンなど）")
    wide = [x for x in scopes if x in ("admin:org", "delete_repo", "admin:repo_hook", "admin:public_key", "workflow")]
    detail = f"認証済み（範囲：{', '.join(scopes)}）"
    if wide:
        return Check("github:auth", WARN, detail + f"。研究に要らない広い範囲：{', '.join(wide)}（R-SEC-5）")
    return Check("github:auth", PASS, detail)


def check_repo_access(run: Runner, slug: str, key: str) -> Check:
    p = _run(run, ["gh", "api", f"repos/{slug}", "--jq", ".permissions.push"])
    if p is None or p.returncode != 0:
        return Check(f"github:repo:{key}", FAIL, "読めない（アクセス権：利用者の操作 U-2）")
    push = p.stdout.strip() == "true"
    return Check(f"github:repo:{key}", PASS if push else WARN, "読み書きできる" if push else "読めるが書けない")


def check_gpu(run: Runner, want: int) -> Check:
    if want == 0:
        return Check("gpu", PASS, "設定は GPU なし")
    if shutil.which("nvidia-smi") is None:
        return Check("gpu", FAIL, f"nvidia-smi が無い（設定は {want} 枚。利用者の操作 U-3）")
    p = _run(run, ["nvidia-smi", "-L"])
    if p is None:
        return Check("gpu", UNKNOWN, "nvidia-smi を実行できない・時間切れ")
    if p.returncode != 0:
        return Check("gpu", FAIL, f"nvidia-smi の失敗（終了の状態 {p.returncode}。ドライバ・受け渡し：U-3）")
    n = len([l for l in p.stdout.splitlines() if l.startswith("GPU ")])
    if n < want:
        return Check("gpu", FAIL, f"{n} 枚（設定は {want} 枚）")
    return Check("gpu", PASS, f"{n} 枚（設定は {want} 枚）")


def check_cpu(want: int) -> Check:
    n = os.cpu_count() or 0
    if want > n:
        return Check("cpu", WARN, f"論理 CPU {n}（設定の上限 {want} が多い。ローカルの上書きで合わせる）")
    return Check("cpu", PASS, f"論理 CPU {n}（設定の上限 {want}）")


def check_disk(path: str, label: str, warn_gb: float = 20.0, fail_gb: float = 2.0) -> Check:
    p = path
    while p and not os.path.exists(p):
        p = os.path.dirname(p.rstrip("/")) or "/"
        if p == "/":
            break
    try:
        free = shutil.disk_usage(p or "/").free / 1e9
    except OSError:
        return Check("disk", UNKNOWN, f"{label} の空きを読めない")
    res = FAIL if free < fail_gb else WARN if free < warn_gb else PASS
    return Check("disk", res, f"{label}：空き {free:.0f} GB（警告 {warn_gb:.0f} GB 未満、不合格 {fail_gb:.0f} GB 未満）")


def check_workdirs(root: str, roles: list[str], label: str) -> Check:
    """設定のデプロイ先に、既に中身のある役割の作業の場所があるか（R-DEP-3、R-DEP-8）。"""
    found = []
    for r in roles:
        d = os.path.join(root, r)
        try:
            if os.path.isdir(d) and os.listdir(d):
                found.append(r)
        except OSError:
            found.append(r)
    if found:
        return Check("workdirs", WARN, f"{label} に既存の作業の場所（役割 {', '.join(found)}）。deploy は上書きしない")
    return Check("workdirs", PASS, f"{label} に既存の作業の場所は無い")


def check_triggers() -> Check:
    return Check("cloud-triggers", WARN, "クラウドの定期の起動はホストから見えない。"
                 "Claude のセッションの中（scheduled tasks の一覧）で、残っていないことを確かめる（要求仕様 6.1 節）")


def check_systemd(read: Callable[[str], str | None]) -> Check:
    comm = (read("/proc/1/comm") or "").strip()
    if comm == "systemd":
        return Check("systemd", PASS, "PID 1 は systemd")
    return Check("systemd", FAIL if comm else UNKNOWN, f"PID 1 は {comm or '不明'}（timer・ユニットが使えない）")


def check_polkit(exists: Callable[[str], bool] = os.path.exists) -> Check:
    """polkit の本体と D-Bus（判定の利用者が役割の unit を始めるのに要る。M5 の 4 回目）。無ければ、apt の系では
    デプロイの管理者の段が入れる（WARN）。apt でない系は先に入れる（FAIL：プリフライトで止める）。"""
    need = []
    if not exists("/usr/bin/pkaction"):
        need.append("polkitd")
    if not (exists("/usr/bin/dbus-daemon") or exists("/usr/bin/dbus-broker")):
        need.append("dbus")
    if not need:
        return Check("polkit", PASS, "polkit の本体と D-Bus がある")
    names = "・".join(need)
    if exists("/usr/bin/apt-get"):
        return Check("polkit", WARN, f"{names} が無い。デプロイの管理者の段が apt で入れる")
    return Check("polkit", FAIL, f"{names} が無い。apt でない系なので、先に入れてからデプロイする"
                                 "（判定の利用者が役割の unit を始めるのに要る）")


def scan_processes(proc_root: str = "/proc") -> list[list[str]]:
    out = []
    try:
        names = os.listdir(proc_root)
    except OSError:
        return out
    for pid in names:
        if not pid.isdigit():
            continue
        try:
            with open(os.path.join(proc_root, pid, "cmdline"), "rb") as f:
                argv = [a.decode("utf-8", "replace") for a in f.read().split(b"\0") if a]
        except OSError:
            continue
        if argv:
            out.append(argv)
    return out


def is_rc_server(argv: list[str]) -> bool:
    """Remote Control のサーバのプロセスか（`claude remote-control` / `claude rc`）。"""
    if not argv:
        return False
    exe = os.path.basename(argv[0])
    args = argv[1:]
    if exe in ("node", "bun") and args:
        exe, args = os.path.basename(args[0]), args[1:]
    if not exe.startswith("claude"):
        return False
    return bool(args) and args[0] in ("remote-control", "rc")


def count_rc_servers(proc_root: str = "/proc") -> int:
    """動いている Remote Control のサーバの数。プロセスの一覧を読めなければ -1（0 と区別する。判定の R-SAFE-1）。"""
    try:
        os.listdir(proc_root)
    except OSError:
        return -1
    return sum(1 for a in scan_processes(proc_root) if is_rc_server(a))


def check_existing_env(procs: list[list[str]], claude_home: str, explicit_home: bool = False) -> Check:
    """既に動いている研究の環境（R-DEP-8）。あれば WARN：deploy は明示の指示なしに変更しない。
    確かめられないとき（登録を読めない、生存が不明、指定の場所が無い）は UNKNOWN。"""
    from . import sessionstate
    rc = sum(1 for a in procs if is_rc_server(a))

    def kind(path: str) -> str:
        try:
            st = os.stat(path)
        except FileNotFoundError:
            return "missing"
        except OSError:
            return "denied"
        return "dir" if os.path.isdir(path) else "other"
    k_home, k_sess = kind(claude_home), kind(os.path.join(claude_home, "sessions"))
    if "denied" in (k_home, k_sess):
        return Check("existing-environment", UNKNOWN, "セッションの登録の場所を確かめられない（権限が無い）")
    if k_sess == "dir":
        try:
            os.listdir(os.path.join(claude_home, "sessions"))
        except OSError:
            return Check("existing-environment", UNKNOWN, "セッションの登録の一覧を読めない（権限が無い）")
    if k_home != "dir":
        if explicit_home:
            return Check("existing-environment", UNKNOWN, "指定の --claude-home が無い（指定の誤りの可能性）")
        if rc:
            return Check("existing-environment", WARN, f"Remote Control のサーバ {rc} 個（~/.claude は無い）")
        return Check("existing-environment", PASS, "~/.claude が無い（新規のホスト）")
    if k_sess != "dir":
        if rc:
            return Check("existing-environment", WARN, f"Remote Control のサーバ {rc} 個（セッションの登録の場所は無い）")
        return Check("existing-environment", PASS, "セッションの登録の場所が無い（セッションを使ったことのない利用者）")
    entries, errors = sessionstate.load_registry(claude_home)
    unknown = sum(1 for e in entries if e.pid is None or sessionstate.entry_alive(e) is None)
    if errors or unknown:
        return Check("existing-environment", UNKNOWN,
                     f"セッションの登録を確かめられない（読めない登録 {len(errors)} 個、生存が不明 {unknown} 個）")
    live = sum(1 for e in entries if sessionstate.entry_alive(e) is True)
    if rc or live:
        return Check("existing-environment", WARN,
                     f"Remote Control のサーバ {rc} 個、生きているセッション {live} 個（登録 {len(entries)} 個）。"
                     "既存の環境：deploy は明示の指示なしに止めない・書き換えない")
    return Check("existing-environment", PASS, f"動いている Claude Code の環境は無い（登録 {len(entries)} 個）")


def check_config(profile: str | None, local: str | None) -> tuple[Check, dict | None, list[Check]]:
    from . import config
    if not profile:
        return Check("config", UNKNOWN, "プロファイルの指定が無い"), None, []
    try:
        d = config.load(profile, local)
    except config.ConfigError as e:
        # 誤りの文はファイルの絶対パスや鍵・値を含みうるので、出力には件数と、どちらのファイルかだけを出す（E の M1）
        n_prof = sum(1 for x in e.errors if x.startswith(f"{profile}: "))
        n_local = len(e.errors) - n_prof
        return Check("config", FAIL, f"誤り {len(e.errors)} 件（プロファイル {n_prof} 件、ローカルの上書き {n_local} 件。"
                                     "内容は手元で `arh config-check` で確かめる）"), None, []
    except tomllib.TOMLDecodeError:
        return Check("config", FAIL, "TOML の形が違う（プロファイルかローカルの上書き）"), None, []
    except OSError as e:
        return Check("config", FAIL, f"読めない（{type(e).__name__}）"), None, []
    pins = [Check(f"pin:{k}", WARN, "未固定") for k in config.unpinned(d)]
    return Check("config", PASS, f"正しい（役割 {', '.join(sorted(d['roles']))}）"), d, pins


# ---------------------------------------------------------------- まとめ

def _read(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def run_all(profile: str | None = None, local: str | None = None, run: Runner = subprocess.run,
            read: Callable[[str], str | None] = _read, claude_home: str = "~/.claude",
            procs: list[list[str]] | None = None, network: bool = True) -> list[Check]:
    checks = [check_python(), check_os(read, run), check_systemd(read), _guard("polkit", check_polkit)]
    for name, args in (("git", ["--version"]), ("gh", ["--version"]), ("systemctl", ["--version"]),
                       ("flock", ["--version"])):
        checks.append(check_command(name, run, args))
    cfg_check, cfg, pins = check_config(profile, local)
    checks.append(cfg_check)
    checks += pins
    pinned = cfg["dependencies"]["claude_code"] if cfg else None
    checks += [_guard("claude:version", lambda: check_claude_version(run, pinned)),
               _guard("claude:auth", lambda: check_claude_auth(run))]
    if network:
        checks.append(_guard("github:auth", lambda: check_gh_auth(run)))
        if cfg:
            for key, repo in sorted(cfg["repositories"].items()):
                m = re.match(r"^https://github\.com/([\w.-]+)/([\w.-]+?)(\.git)?$", repo["url"])
                checks.append(check_repo_access(run, f"{m.group(1)}/{m.group(2)}", key) if m
                              else Check(f"github:repo:{key}", FAIL, "URL の形が違う"))
    if cfg:
        checks += [check_gpu(run, cfg["resources"]["gpus"]), check_cpu(cfg["resources"]["cpu_cores_max"]),
                   check_disk(cfg["deploy"]["root"], "deploy.root"),
                   check_workdirs(cfg["deploy"]["root"], [cfg["roles"][r]["workdir"] for r in sorted(cfg["roles"])],
                                  "deploy.root")]
    else:
        checks.append(check_disk(os.path.expanduser("~"), "ホームディレクトリ"))
    checks.append(check_triggers())
    checks.append(_guard("existing-environment", lambda: check_existing_env(
        scan_processes() if procs is None else procs, os.path.expanduser(claude_home),
        explicit_home=claude_home != "~/.claude")))
    return checks


def _guard(name: str, fn: Callable[[], Check]) -> Check:
    """1 つの検査の想定外の誤りで、ほかの報告を失わない（E の Minor 2）。例外の中身は出さない。"""
    try:
        return fn()
    except Exception as e:  # noqa: BLE001
        return Check(name, UNKNOWN, f"検査の中の想定外の誤り（{type(e).__name__}）")


def summary(checks: list[Check]) -> dict[str, Any]:
    counts = {k: sum(1 for c in checks if c.result == k) for k in (PASS, WARN, FAIL, UNKNOWN)}
    return {"ok": counts[FAIL] == 0 and counts[UNKNOWN] == 0, "counts": counts}
