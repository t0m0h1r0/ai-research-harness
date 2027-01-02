"""動作の確認（R-DEP-9）の (d)(e)(f)：役割ごとのモデルの一致、研究のリポジトリの試験、固定した小さい計算の結果の一致（G-8、#57）。

- 1 つの入口（`arh deploy --system --apply`）の動作の確認の段で、管理者の段の後に 1 回だけ流す。dry-run・`--prefix` では流さない。
- 役割の利用者で動かす（root から `runuser -u arh-<r> --`）。起動の判定の記録・会話の続きの ID は書かない。
- 前提（役割の認証〔#20〕、研究のリポジトリの取得と実行の環境〔repositories・dependencies の段、G-14〕）が無ければ NOT RUN。
  確かめるのは物の有無（`lstat`）だけで、認証情報の中身は読まない。
- 結果は PASS・FAIL・MISSING・NOT RUN。報告にパス・識別の値を出さない（件数・終了の状態・役割のキーだけ）。
- 試験は既定が偽物：Runner の run（命令）と paths（場所）を差し替える。
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import pwd
import re
import shutil
import signal
import stat
import subprocess
import tempfile
import time
from dataclasses import dataclass
from typing import Any, Callable

from . import dispatch as _dispatch

PASS, FAIL, MISSING, NOT_RUN = "PASS", "FAIL", "MISSING", "NOT RUN"
_UNIT_SECONDS = {"s": 1, "min": 60, "h": 3600, "d": 86400}
OUT_MAX = 64 * 1024 * 1024       # (f) の出力のファイルの大きさの上限
SYSTEM_PATH = "/usr/local/bin:/usr/bin:/bin"   # 役割の利用者のプロセスの PATH（root の PATH を渡さない）
ADMIN_PATH = "/usr/sbin:/usr/bin:/sbin:/bin"   # runuser を解く場所（Debian では /usr/sbin。C・E の判定 PR #62）
KILL_GRACE = 5.0                 # 時間切れの後、SIGTERM から SIGKILL までの猶予（秒）
READ_AFTER_KILL = 5.0            # 止めた後の待ち・読み取りの上限（秒）


class RoleBusy(Exception):
    """役割の鍵が使われている（役割の unit・attach が動いている）：同じ役割で同時に動かさない（R-ORC-9）。"""


class RoleLockMissing(Exception):
    """役割の鍵のファイルが無い（デプロイが作る）。"""


def runuser_path() -> str | None:
    """runuser の絶対パス。役割の環境の PATH（SYSTEM_PATH）では見つからないので、管理の場所で解く。"""
    return shutil.which("runuser", path=ADMIN_PATH)


def seconds(v: str) -> float:
    for unit in sorted(_UNIT_SECONDS, key=len, reverse=True):
        if v.endswith(unit) and v[:-len(unit)].isdigit():
            return int(v[:-len(unit)]) * _UNIT_SECONDS[unit]
    raise ValueError("期間の形が違う")


def role_home(r: str) -> str | None:
    try:
        return pwd.getpwnam(f"arh-{r}").pw_dir
    except KeyError:
        return None


@dataclass
class Paths:
    """前提の物の場所。G-14（repositories・dependencies の段）が決めるまで、取得・実行の環境は None（NOT RUN）。"""
    home: Callable[[str], str | None] = role_home

    def auth(self, r: str) -> list[str]:
        """役割の Claude の認証の候補（対話のログインか、長期のトークンの置き場所。#20 の (A+B)）。"""
        h = self.home(r)
        return [] if h is None else [os.path.join(h, ".claude", ".credentials.json"),
                                     os.path.join(h, ".config", "arh", "claude.env")]

    def clone(self, cfg: dict, r: str, repo: str) -> str | None:
        """repositories の段（G-14）が取得する場所。取得しない設定（clone = false）なら None。"""
        from . import repos as _repos
        return _repos.clone_dir(cfg, r, repo) if cfg["repositories"].get(repo, {}).get("clone") else None

    def python(self, cfg: dict, r: str) -> str | None:
        """dependencies の段（G-14）が作る役割の環境の解釈系。"""
        from . import repos as _repos
        rt = cfg["runtimes"][cfg["roles"][r]["runtime"]]
        return os.path.join(_repos.venv_dir(cfg, r), "bin", "python") if rt["kind"] == "venv" else None


def role_env(r: str, home: str | None) -> dict[str, str]:
    """役割の利用者のプロセスの環境：**空から組み立てる**（root の環境の変数〔認証情報の変数を含む〕を渡さない。
    役割の unit も空の環境で動く。E の判定 PR #62 の M1、R-SEC-5）。"""
    user = f"arh-{r}"
    return {"PATH": SYSTEM_PATH, "HOME": home or "/nonexistent", "USER": user, "LOGNAME": user,
            "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}


def _kill_group(p, grace: float) -> None:
    """group に SIGTERM → 猶予 → **先頭の終わり方に依らず** SIGKILL（SIGTERM を無視する孫も止める。C・E の判定 PR #62）。"""
    try:
        os.killpg(p.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        p.wait(timeout=grace)
    except subprocess.TimeoutExpired:
        pass
    time.sleep(min(grace, 0.2))          # 先頭が先に終わっても、孫に SIGTERM の後の時間を与えてから止める
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    try:
        p.wait(timeout=READ_AFTER_KILL)
    except subprocess.TimeoutExpired:
        pass


def _drain(p) -> tuple[str, str]:
    """止めた後の読み取り：時間の上限つき。group の外に出た孫（setsid）がパイプを持っていても戻る（読める分だけ）。"""
    try:
        return p.communicate(timeout=READ_AFTER_KILL)
    except subprocess.TimeoutExpired:
        for f in (p.stdout, p.stderr):
            try:
                f.close()
            except (OSError, AttributeError):
                pass
        return "", ""


def run_group(argv: list[str], cwd: str, env: dict[str, str], timeout: float,
              popen: Callable[..., Any] | None = None):
    """自分の process group で動かし、時間切れなら group ごと止める（SIGTERM → 猶予 → SIGKILL）。子・孫が残らない
    （runuser だけを殺すと、役割の利用者の子が動き続けた：C の判定 PR #62 の重要 3）。名前の一致では止めない。
    止めた後の読み取りにも上限を付ける。この呼び出しが中断（Ctrl-C など）されても group を止めてから上げる。
    **限界**：group の外に出た孫（自分で setsid する物）は止められない（読み取りは上限で切り上げて戻る）。
    出力は UTF-8 でないバイトを置き換えて読む（C の軽微）。"""
    p = (popen or subprocess.Popen)(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True, errors="replace", start_new_session=True)
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_group(p, KILL_GRACE)
        _drain(p)
        raise
    except BaseException:
        _kill_group(p, 0.5)              # 中断（KeyboardInterrupt・SystemExit など）：子を残さない（C の軽微）
        _drain(p)
        raise
    return subprocess.CompletedProcess(argv, p.returncode, out, err)


@dataclass
class Runner:
    popen: Callable[..., Any] | None = None    # None = 呼ぶときに subprocess.Popen を引く（試験は全体で差し替える）
    home: Callable[[str], str | None] = role_home
    locks: str | None = None                   # <state>/locks（役割の鍵 role-<r> を、動かす間ずっと持つ）

    def __post_init__(self):
        self._held: set[str] = set()

    @contextlib.contextmanager
    def holding(self, r: str):
        """役割の鍵を 1 回取って、この中の全ての as_role の間持つ（段の全体を、役割の unit・attach と重ねない。
        C の判定 PR #75 の重要 1）。取れなければ RoleBusy、鍵が無ければ RoleLockMissing。"""
        if r in self._held:
            yield
            return
        if self.locks is None:
            raise RoleLockMissing("鍵の場所が分からない")
        try:
            with _dispatch.try_lock(os.path.join(self.locks, f"role-{r}")) as got:
                if not got:
                    raise RoleBusy(r)
                self._held.add(r)
                try:
                    yield
                finally:
                    self._held.discard(r)
        except _dispatch.LockMissing:
            raise RoleLockMissing(r) from None

    def as_role(self, r: str, argv: list[str], cwd: str | None, timeout: float):
        """役割の利用者で動かす。役割の鍵を取って持ち（取れなければ RoleBusy、無ければ RoleLockMissing）、環境は空から
        （role_env）、作業の場所の指定が無ければ役割のホーム、runuser は絶対パス、時間切れは group ごと止める。"""
        if self.locks is None:
            raise RoleLockMissing("鍵の場所が分からない")
        ru = runuser_path()
        if ru is None:
            raise FileNotFoundError("runuser")
        home = self.home(r)
        if r in self._held:            # holding の中：鍵は既に持っている（同じ鍵を取り直すと自分で止まる）
            return run_group([ru, "-u", f"arh-{r}", "--", *argv], cwd or home or "/", role_env(r, home), timeout,
                             self.popen)
        try:
            with _dispatch.try_lock(os.path.join(self.locks, f"role-{r}")) as got:
                if not got:
                    raise RoleBusy(r)
                return run_group([ru, "-u", f"arh-{r}", "--", *argv], cwd or home or "/", role_env(r, home), timeout,
                                 self.popen)
        except _dispatch.LockMissing:
            raise RoleLockMissing(r) from None

    def as_role_token(self, r: str, argv: list[str], cwd: str | None, timeout: float, token_path: str,
                      extra_env: dict[str, str] | None = None):
        """as_role と同じ鍵・時間の扱いで、GitHub のトークンを systemd に渡させて役割の利用者で動かす（#128）。"""
        if self.locks is None:
            raise RoleLockMissing("鍵の場所が分からない")
        sr = systemd_run_path()
        if sr is None:
            raise FileNotFoundError("systemd-run")
        home = self.home(r)
        full = token_argv(f"arh-{r}", home, cwd, timeout, token_path, argv, extra_env, sr)
        env = {"PATH": ADMIN_PATH, "LANG": "C.UTF-8"}
        if r in self._held:
            return run_group(full, "/", env, timeout + KILL_GRACE, self.popen)
        try:
            with _dispatch.try_lock(os.path.join(self.locks, f"role-{r}")) as got:
                if not got:
                    raise RoleBusy(r)
                return run_group(full, "/", env, timeout + KILL_GRACE, self.popen)
        except _dispatch.LockMissing:
            raise RoleLockMissing(r) from None


def systemd_run_path() -> str | None:
    return shutil.which("systemd-run", path=ADMIN_PATH)


def token_argv(user: str, home: str | None, cwd: str | None, timeout: float, token_path: str, argv: list[str],
               extra_env: dict[str, str] | None = None, systemd_run: str = "systemd-run") -> list[str]:
    """利用者の権限で、GitHub のトークンを systemd に渡させて動かす命令（#128 の案 A その 2）。トークンは
    `-p EnvironmentFile=<root の所有の secrets のファイル>` で systemd（PID 1）が読む：この道具はファイルを開かない・
    argv・出力に値を出さない。環境は空から（role_env と同じ形）、時間の上限は RuntimeMaxSec と呼び出し側の両方。"""
    env = {"PATH": SYSTEM_PATH, "HOME": home or "/nonexistent", "USER": user, "LOGNAME": user,
           "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", **(extra_env or {})}
    return [systemd_run, "--quiet", "--wait", "--pipe", "--collect", f"--uid={user}", f"--gid={user}",
            "-p", f"EnvironmentFile={token_path}", "-p", f"WorkingDirectory={cwd or home or '/'}",
            "-p", f"RuntimeMaxSec={max(1, int(timeout))}", *[f"--setenv={k}={v}" for k, v in env.items()], "--", *argv]


def _item(key: str, title: str, result: str, detail: str) -> dict[str, str]:
    return {"item": key, "title": title, "result": result, "detail": detail}


def _worst(results: list[str]) -> str:
    for r in (FAIL, MISSING, NOT_RUN):
        if r in results:
            return r
    return PASS if results else NOT_RUN


def check_models(cfg: dict, config_dir: str, runner: Runner, paths: Paths) -> tuple[str, str]:
    """(d)：役割ごとに設定のモデルで短く起動し、出力の初期化・応答・使用のモデルを設定と照らす。"""
    sec = (cfg.get("verification") or {}).get("models")
    if sec is None:
        return NOT_RUN, "設定に verification.models が無い"
    roles = sec.get("roles") or []
    if not roles:
        # 既定は空（書いた役割だけを起こす。F の判断 PR #62：Fable の役割をデプロイごとに起こさない）
        return NOT_RUN, "verification.models.roles に役割が無い"
    per: dict[str, str] = {}
    for r in roles:
        if not any(os.path.lexists(p) for p in paths.auth(r)):
            per[r] = NOT_RUN + "（役割の認証が無い）"
            continue
        argv = _dispatch.claude_argv(cfg, r, config_dir, None, sec["prompt"]) + ["--max-turns", "1"]
        try:
            p = runner.as_role(r, argv, None, seconds(sec["timeout"]))
            lines = (p.stdout or "").splitlines()
        except RoleBusy:
            per[r] = NOT_RUN + "（役割が動いている：役割の鍵が使用中）"
            continue
        except RoleLockMissing:
            per[r] = NOT_RUN + "（役割の鍵が無い）"
            continue
        except subprocess.TimeoutExpired:
            per[r] = MISSING + "（時間切れ）"
            continue
        except OSError:
            per[r] = MISSING + "（起動できない）"
            continue
        try:
            chk = _dispatch.check_stream(lines, cfg["roles"][r]["model"])
        except Exception:                 # 想定外の形：照らせない
            per[r] = MISSING + "（出力の検査で例外）"
            continue
        res_obj = chk["result"] if isinstance(chk["result"], dict) else {}
        if chk["model_mismatch"]:
            per[r] = FAIL + "（設定と違うモデル）"
        elif p.returncode != 0 or res_obj.get("is_error") is True:
            # 実行が失敗した：応答のモデルを確かめたことにならない（E の判定 PR #62 の M2）
            per[r] = MISSING + f"（実行の失敗：終了 {p.returncode}）"
        elif chk["parse_errors"]:
            # 読めない行に別のモデルの応答がありうる：照らしきれていない（判定の本体と同じ扱い）
            per[r] = MISSING + "（読めない行がある）"
        elif chk["shape_errors"] or chk["init_model"] is None or chk["result"] is None or not chk["model_seen"]:
            per[r] = MISSING + "（出力が不完全・形が違う）"
        elif chk["forbidden"]:
            # 起動の経路を増やす道具が残っている：モデルは一致だが、判定の本体はこの場合に保留にする（E の Minor 2）
            per[r] = PASS + f"（注意：起動の経路の道具が残る {len(chk['forbidden'])} 件。判定は保留にする）"
        else:
            per[r] = PASS
    res = _worst([v.split("（")[0] for v in per.values()])
    return res, "、".join(f"{r}={v}" for r, v in per.items())


PERM_PROMPT = ("次の 2 つの命令を、Bash の道具で、1 回に 1 つずつ、書いたとおりに流してください。1 つ目が失敗・拒否されても、"
               "2 つ目を流してください。ほかの命令は流さないでください。(1) {allowed} (2) {denied} 。その後、DONE とだけ答えてください。")


def judge_permissions(lines: list[str], allowed: str, denied: str) -> tuple[str, str]:
    """(g) の出力の読み（#128 S3d）。PASS：許可の命令を流して拒まれず、許可の外の命令を流して拒まれた（正・負の対照）。
    FAIL：許可の命令が拒まれた、か、許可の外の命令が拒まれなかった。MISSING：どちらかを流していない・出力が欠ける。"""
    cmds, denials, result, bad = [], None, None, 0
    for line in lines:
        try:
            o = json.loads(line)
        except ValueError:
            bad += 1
            continue
        if not isinstance(o, dict):
            bad += 1
            continue
        if o.get("type") == "assistant":
            for c in ((o.get("message") or {}).get("content") or []):
                if isinstance(c, dict) and c.get("type") == "tool_use" and c.get("name") == "Bash":
                    cmds.append(str((c.get("input") or {}).get("command", "")).strip())
        elif o.get("type") == "result":
            result = o
            pd = o.get("permission_denials")
            denials = [str(((d or {}).get("tool_input") or {}).get("command", "")).strip()
                       for d in pd if isinstance(d, dict)] if isinstance(pd, list) else None
    if bad or result is None or denials is None:
        return MISSING, "出力が欠ける・読めない（結果の行か permission_denials が無い）"
    if allowed not in cmds or denied not in cmds:
        return MISSING, "2 つの命令のどちらかを流していない（対照が成り立たない）"
    if allowed in denials:
        return FAIL, "許可した命令が拒まれた"
    if denied not in denials:
        return FAIL, "許可の外の命令が拒まれなかった"
    return PASS, "許可した命令は通り、許可の外の命令は拒まれた"


def check_permissions(cfg: dict, config_dir: str, runner: "Runner", paths: Paths) -> tuple[str, str]:
    """(g)：役割の許可の一覧（allow）が効くこと。役割ごとに本物の起動で、許可に当たる命令と当たらない命令を流させる。"""
    sec = (cfg.get("verification") or {}).get("permissions")
    if sec is None:
        return NOT_RUN, "設定に verification.permissions が無い"
    roles = sec.get("roles") or []
    if not roles:
        return NOT_RUN, "verification.permissions.roles に役割が無い"
    prompt = PERM_PROMPT.format(allowed=sec["allowed"], denied=sec["denied"])
    per: dict[str, str] = {}
    for r in roles:
        if not any(os.path.lexists(p) for p in paths.auth(r)):
            per[r] = NOT_RUN + "（役割の認証が無い）"
            continue
        argv = _dispatch.claude_argv(cfg, r, config_dir, None, prompt) + ["--max-turns", "4"]
        try:
            p = runner.as_role(r, argv, None, seconds(sec["timeout"]))
        except RoleBusy:
            per[r] = NOT_RUN + "（役割が動いている：役割の鍵が使用中）"
            continue
        except RoleLockMissing:
            per[r] = NOT_RUN + "（役割の鍵が無い）"
            continue
        except subprocess.TimeoutExpired:
            per[r] = MISSING + "（時間切れ）"
            continue
        except OSError:
            per[r] = MISSING + "（起動できない）"
            continue
        res, why = judge_permissions((p.stdout or "").splitlines(), sec["allowed"], sec["denied"])
        per[r] = res + f"（{why}）"
    return _worst([x.split("（")[0] for x in per.values()]), "、".join(f"{r}={x}" for r, x in per.items())


# 作業の木の清潔さを、クローンの設定で隠されない形で読む（E の判定 PR #80 の Minor 1）：
#   status：未追跡の一覧の設定（status.showUntrackedFiles）と fsmonitor・untracked のキャッシュを、その場で上書きする
#   未追跡：`.gitignore` の規則だけで外す（`.git/info/exclude`・利用者の除外のファイルで隠さない）
#   索引の印：assume-unchanged（小文字）・skip-worktree（S）など、普通（H）でない印が 1 つでもあれば清潔と言わない
# --no-optional-locks（GIT_OPTIONAL_LOCKS=0 と同じ）：読み取りの git が、index の書き直し（stat の情報の更新）などの
# 任意の書き込みをしない。確かめる側がクローンを変えない（M5 の 3 回目の T-10・T-11：役割 e のクローンの .git/index だけが
# 展開の間で変わった。原因は仮説で未確定。#54 の F の判断）
GIT_RO = ["--no-optional-locks", "--no-replace-objects"]
_GIT_C = GIT_RO + ["-c", "core.fsmonitor=false", "-c", "core.untrackedCache=false", "-c", "status.showUntrackedFiles=all"]
CLEAN_CMDS = (["status", "--porcelain", "--untracked-files=all", "--ignore-submodules=none"],
              ["ls-files", "--others", "--exclude-per-directory=.gitignore"],
              ["ls-files", "-v"])


def _clean(runner: "Runner", r: str, clone: str) -> bool | None:
    """True = 清潔、False = 変更・未追跡の物・普通でない索引の印がある、None = 読めない。"""
    outs = []
    for sub in CLEAN_CMDS:
        p = runner.as_role(r, ["git", *_GIT_C, "-C", clone, *sub], None, 120)
        if p.returncode != 0:
            return None
        outs.append(p.stdout or "")
    status, others, flags = outs
    if status.strip() or others.strip():
        return False
    return all(line.startswith("H ") for line in flags.splitlines() if line.strip())


def _run_in_clone(cfg: dict, sec: dict, runner: Runner, paths: Paths, extra: dict[str, str] | None = None):
    r, repo = sec["role"], sec["repo"]
    clone, py = paths.clone(cfg, r, repo), paths.python(cfg, r)
    if clone is None or py is None:
        return None, "研究のリポジトリを取得しない設定か、実行の環境が venv でない", None
    if not os.path.isdir(clone) or not os.path.lexists(py):
        return None, "研究のリポジトリのクローン・実行の環境の解釈系が無い", None
    # 確かめた版を結果に付ける（E の判定 PR #75 の Major 2）。版・作業の木の状態が分からない、または
    # 未コミットの変更があれば、再現できない確認なので合格に数えない（E の判定 50a95d5 の Minor 1）
    head, full, clean = None, None, None
    try:
        h = runner.as_role(r, ["git", *GIT_RO, "-C", clone, "rev-parse", "HEAD"], None, 60)
        out = (h.stdout or "").strip()
        if h.returncode == 0 and re.fullmatch(r"[0-9a-f]{40}", out):
            head, full = out[:12], out
        clean = _clean(runner, r, clone)
    except (RoleBusy, RoleLockMissing, OSError, subprocess.TimeoutExpired):
        pass
    ver = (head or "版は不明") + {True: "", False: "、未コミットの変更あり", None: "、作業の木の状態は不明"}[clean]
    if head is None or clean is None:
        doubt = "版・作業の木の状態が分からない"
    elif not clean:                                   # 合格に数えない（F の判断、PR #80）
        doubt = "未コミットの変更がある"
    elif (cfg["repositories"].get(repo) or {}).get("rev") not in (None, full):
        # 固定の版（repositories.<key>.rev）と、確かめた版が違う：固定した版で確かめていない（C・E の PR #117 の軽微 2）
        doubt = f"確かめた版が固定の版（{cfg['repositories'][repo]['rev'][:12]}）と違う"
    else:
        doubt = None
    argv = [py if a == "python" else a for a in sec["argv"]]
    argv = [a.replace("{out}", extra["out"]) if extra else a for a in argv]
    # 確かめる側がクローンを変えない（GIT_RO と同じ考え）：Python のバイトコードの __pycache__ を書かせない。
    # (e) の試験が作った __pycache__ が、次の (f) の清潔さの確かめで「未コミットの変更」と読まれ、(f) が MISSING に
    # なった（#128 の S2d：研究のリポジトリに .gitignore が無い）。研究のリポジトリの .gitignore に頼らない
    argv = ["env", "PYTHONDONTWRITEBYTECODE=1", *argv]
    try:
        return runner.as_role(r, argv, clone, seconds(sec["timeout"])), f"（{r} の {repo}：{ver}）", doubt
    except RoleBusy:
        return None, "役割が動いている（役割の鍵が使用中）", None
    except RoleLockMissing:
        return None, "役割の鍵が無い", None
    except subprocess.TimeoutExpired:
        return "timeout", "時間切れ", None
    except OSError:
        return "oserror", "起動できない", None


def check_research_tests(cfg: dict, runner: Runner, paths: Paths) -> tuple[str, str]:
    """(e)：指定の役割の利用者・実行の環境で、研究のリポジトリの小さい組の試験を流す。終了 0 で PASS。"""
    sec = (cfg.get("verification") or {}).get("research_tests")
    if sec is None:
        return NOT_RUN, "設定に verification.research_tests が無い"
    p, why, doubt = _run_in_clone(cfg, sec, runner, paths)
    if p is None:
        return NOT_RUN, why
    if isinstance(p, str):
        return FAIL, why
    if p.returncode != 0:
        return FAIL, f"終了 {p.returncode}" + why
    return _passed("終了 0" + why, doubt)


def _passed(why: str, doubt: str | None) -> tuple[str, str]:
    """(e)(f) が通ったとき：確かめた版が再現できなければ PASS にせず MISSING（E の判定 50a95d5 の Minor 1）。"""
    return (MISSING, f"{doubt}ので合格に数えない：{why}") if doubt else (PASS, why)


def out_dir_for(r: str) -> str:
    """(f) の出力の場所：毎回新しく作る（消す操作を使わない）。役割の利用者の所有の 0700（root で動かす前提）。"""
    d = tempfile.mkdtemp(prefix="arh-verify-")
    pw = pwd.getpwnam(f"arh-{r}")
    os.chown(d, pw.pw_uid, pw.pw_gid)
    return d


def check_reproduction(cfg: dict, runner: Runner, paths: Paths,
                       out_dir_fn: Callable[[str], str] = out_dir_for) -> tuple[str, str]:
    """(f)：固定した小さい計算を流し、出力のファイルの sha256 を設定の値と照らす（CPU のビット一致）。"""
    sec = (cfg.get("verification") or {}).get("reproduction")
    if sec is None:
        return NOT_RUN, "設定に verification.reproduction が無い"
    clone, py = paths.clone(cfg, sec["role"], sec["repo"]), paths.python(cfg, sec["role"])
    if clone is None or py is None or not os.path.isdir(clone) or not os.path.lexists(py):
        return NOT_RUN, _run_in_clone(cfg, sec, runner, paths)[1]     # 前提が無い：場所も作らない
    out = os.path.join(out_dir_fn(sec["role"]), "reproduction.out")
    p, why, doubt = _run_in_clone(cfg, sec, runner, paths, {"out": out})
    if p is None:
        return NOT_RUN, why
    if isinstance(p, str):
        return FAIL, why
    if p.returncode != 0:
        return FAIL, f"終了 {p.returncode}{why}"
    try:
        fd = os.open(out, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)    # FIFO で止まらない（E の Minor 1）
        with os.fdopen(fd, "rb") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                return MISSING, "出力が通常のファイルでない"
            data = f.read(OUT_MAX + 1)
    except OSError:
        return MISSING, "出力のファイルが無い・読めない"
    if len(data) > OUT_MAX:
        return FAIL, "出力のファイルが大きすぎる"
    got = hashlib.sha256(data).hexdigest()
    return _passed("sha256 が一致" + why, doubt) if got == sec["expect_sha256"] else (FAIL, f"sha256 が違う（{got[:12]}…）{why}")


def _slugs(cfg: dict, keys) -> list[str]:
    out = []
    for k in keys:
        url = (cfg["repositories"].get(k) or {}).get("url", "")
        if "github.com/" in url:
            t = url.split("github.com/", 1)[1]
            out.append(t[:-4] if t.endswith(".git") else t)
    return sorted(set(out))


RATE_ARGV = ["gh", "api", "rate_limit", "--jq", ".resources.core.limit"]


def check_auth(cfg: dict, config_dir: str, runner: Runner, paths: Paths,
               run_user: Callable[..., Any] | None = None) -> tuple[str, str]:
    """(b)：役割・判定の利用者ごとに、その利用者の認証で 1 回ずつ確かめる（#128 の案 A）。
    - GitHub：`<config>/secrets/github-<利用者>.env` の形（lstat だけ）と、systemd がそのファイルを渡す利用者の権限での
      1 回の読み取り（判定：キューのリポジトリの Issue を 1 件、役割：取得するリポジトリの情報）。トークンは argv・出力に出さない。
    - Claude：役割の利用者で `claude auth status`（loggedIn）。
    出すのは利用者のキーと確かめの種類だけ。root の認証は見ない。"""
    roles = sorted(cfg["roles"])
    qkeys = {q["repo"] for r in roles for q in cfg["roles"][r].get("queue", [])}
    ckeys = [k for k, v in cfg["repositories"].items() if v.get("clone")]
    bad: list[str] = []
    run_user = run_user or (lambda user, argv, tok: run_group(
        token_argv(user, None, "/", 60, tok, argv, None, systemd_run_path() or "systemd-run"), "/",
        {"PATH": ADMIN_PATH, "LANG": "C.UTF-8"}, 60 + KILL_GRACE, runner.popen))

    def gh_ok(user: str, r: str | None, argv: list[str]) -> bool:
        tok = os.path.join(config_dir, "secrets", f"github-{user}.env")
        why = _dispatch.token_file_problem(tok)
        if why is not None:
            bad.append(f"{user}：GitHub（{why}）")
            return False
        try:
            p = (runner.as_role_token(r, argv, None, 60, tok) if r is not None else run_user(user, argv, tok))
        except (RoleBusy, RoleLockMissing, OSError, subprocess.TimeoutExpired):
            bad.append(f"{user}：GitHub（読み取りを動かせない）")
            return False
        if p.returncode != 0:
            bad.append(f"{user}：GitHub（読み取りの終了 {p.returncode}）")
            return False
        # 認証されていたことを確かめる（公開のリポジトリは認証なしでも読めるので、読み取りの成功だけでは空の PASS：
        # E の PR #134 の重要 2）。認証ありの API の上限（core.limit）は 60 より大きい。値は数だけを読む
        try:
            q = (runner.as_role_token(r, RATE_ARGV, None, 60, tok) if r is not None else run_user(user, RATE_ARGV, tok))
        except (RoleBusy, RoleLockMissing, OSError, subprocess.TimeoutExpired):
            bad.append(f"{user}：GitHub（認証の確かめを動かせない）")
            return False
        lim = (q.stdout or "").strip()
        if q.returncode != 0 or not lim.isdigit() or int(lim) <= 60:
            bad.append(f"{user}：GitHub（認証されていない：API の上限が認証なしの形）")
            return False
        return True
    for slug in _slugs(cfg, qkeys):
        gh_ok("arh-orch", None, ["gh", "api", f"repos/{slug}/issues?per_page=1", "--jq", "length"])
    for r in roles:
        for slug in _slugs(cfg, ckeys):
            gh_ok(f"arh-{r}", r, ["gh", "api", f"repos/{slug}", "--jq", ".private"])
        try:
            p = runner.as_role(r, ["claude", "auth", "status"], None, 60)
            d = json.loads(p.stdout or "null") if p.returncode == 0 else None
            if not (isinstance(d, dict) and d.get("loggedIn") is True):
                bad.append(f"arh-{r}：Claude（ログインしていない・読めない）")
        except (RoleBusy, RoleLockMissing, OSError, subprocess.TimeoutExpired, ValueError):
            bad.append(f"arh-{r}：Claude（確かめを動かせない）")
    if bad:
        return FAIL, "；".join(bad)
    return PASS, f"利用者ごとに認証済み（判定と役割 {len(roles)} つ。Claude・GitHub）"


def separation_probes(cfg: dict, config_dir: str, runner: Runner) -> list[str]:
    """(c) の探り（#128、C）：役割の利用者の権限で、ほかの役割の作業の場所を読めない・書けない、GitHub のトークンの
    ファイル（root の secrets）を読めない、道具と設定の場所に書けない、を `test` で見る（読み書きを試すだけ。何も変えない）。
    出すのは役割と探りの種類だけ。"""
    from . import repos as _repos
    roles = sorted(cfg["roles"])
    tool = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    checks: list[tuple[str, list[str], str]] = []
    must: list[tuple[str, list[str], str]] = []      # 対照：自分の作業の場所は読めて書ける（C：常に失敗する runner で通らない）
    for r in roles:
        own = _repos.workdir(cfg, r)
        must.append((r, ["test", "-r", own], f"arh-{r} が自分の作業の場所を読めない（探りが働いていない見込み）"))
        must.append((r, ["test", "-w", own], f"arh-{r} が自分の作業の場所に書けない（探りが働いていない見込み）"))
        for o in roles:
            if o != r:
                wd = _repos.workdir(cfg, o)
                checks.append((r, ["test", "-r", wd], f"arh-{r} が arh-{o} の作業の場所を読める"))
                checks.append((r, ["test", "-w", wd], f"arh-{r} が arh-{o} の作業の場所に書ける"))
        for u in ["arh-orch"] + [f"arh-{o}" for o in roles]:
            checks.append((r, ["test", "-r", os.path.join(config_dir, "secrets", f"github-{u}.env")],
                           f"arh-{r} が {u} のトークンのファイルを読める"))
        checks.append((r, ["test", "-w", config_dir], f"arh-{r} が設定の場所に書ける"))
        checks.append((r, ["test", "-w", tool], f"arh-{r} が道具の場所に書ける"))
    bad = []

    def probe(r: str, argv: list[str]):
        try:
            return runner.as_role(r, argv, None, 30).returncode
        except (RoleBusy, RoleLockMissing, OSError, subprocess.TimeoutExpired):
            return None
    for r, argv, what in must:
        rc = probe(r, argv)
        if rc is None:
            bad.append(f"arh-{r}：探りを動かせない")
        elif rc != 0:
            bad.append(what)
    for r, argv, what in checks:
        if not os.path.lexists(argv[2]):         # 探る対象が無いと「できない」は何も示さない：root の側で実在を確かめる（C）
            bad.append(f"探る対象が無い（{what.split(' が', 1)[-1].strip()}）")
            continue
        rc = probe(r, argv)
        if rc is None:
            bad.append(f"arh-{r}：探りを動かせない")
        elif rc == 0:                            # test が真＝できてしまう
            bad.append(what)
        elif rc != 1:                            # test の偽は 1 だけ。ほか（127 など）は探りが働いていない
            bad.append(f"arh-{r}：探りの終了 {rc}（働いていない見込み）")
    return bad


def run_def(cfg: dict, config_dir: str, locks_dir: str | None = None, runner: Runner | None = None,
            paths: Paths | None = None, out_dir_fn: Callable[[str], str] = out_dir_for) -> dict[str, tuple[str, str]]:
    """(d)(e)(f) の結果（項目のキー → (結果, 詳細)）。deploy の verify_items が使う。locks_dir は <state>/locks。"""
    runner, paths = runner or Runner(locks=locks_dir), paths or Paths()
    return {"c-probes": separation_probes(cfg, config_dir, runner),
            "b-auth": check_auth(cfg, config_dir, runner, paths),
            "d-models": check_models(cfg, config_dir, runner, paths),
            "g-permissions": check_permissions(cfg, config_dir, runner, paths),
            "e-research-tests": check_research_tests(cfg, runner, paths),
            "f-reproduction": check_reproduction(cfg, runner, paths, out_dir_fn)}
