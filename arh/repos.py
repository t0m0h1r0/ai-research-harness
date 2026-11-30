"""デプロイの repositories・dependencies の段（G-14、#61）。1 つの入口（`arh deploy --system --apply`）で、管理者の段の後に
役割の利用者で行う（root から arh.verify.Runner：runuser は絶対パス、空の環境、役割の鍵を持つ、時間切れは group ごと止める）。

- repositories：`repositories.<key>.clone = true` の物を `<deploy.root>/<workdir>/<key>` に取得（一時の名前に取得してから
  名前を変える。途中で止まっても最終の場所に作りかけを残さない。一時の名前の残りは消さずに報告）。既にあるクローンは
  変えない（R-DEP-3：URL が同じなら「同じ」、違えば衝突で止める。fetch もしない）。コミットの作者（R-SEC-8：ローカルの
  上書きの `deploy.git_author_name`・`git_author_email`、email は noreply の形だけ）と、漏えいの検査の pre-push のフック。
- dependencies：役割ごとに別の環境 `<deploy.root>/<workdir>/.venv-<runtime>`（共有の書ける環境は作らない。F の判断）。
  ハッシュつきの固定の一覧（`runtimes.<name>.requirements`）だけを `--require-hashes` で導入。一覧の無い runtime は導入せず
  報告する（合格に数えない）。完成の印 `.arh-complete`（一覧の sha256）。印が無い・違う環境は消さずに名前を変えて作り直す。
  費用（時間・大きさ）を記録する。
- 認証情報に触れない（取得は役割の利用者の git の設定に任せる）。報告にパス・識別の値を出さない（役割のキー・リポジトリの
  キー・件数・終了の状態だけ）。dry-run は役割の利用者で何も動かさない。
"""

from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from typing import Any

from . import verify as _verify

from .config import NOREPLY_EMAIL as AUTHOR_EMAIL  # noqa: E402
CLONE_TIMEOUT = 30 * 60
INSTALL_TIMEOUT_DEFAULT = "30min"
MARK = ".arh-complete"


def workdir(cfg: dict, r: str) -> str:
    return os.path.join(cfg["deploy"]["root"], cfg["roles"][r]["workdir"])


def clone_dir(cfg: dict, r: str, key: str) -> str:
    return os.path.join(workdir(cfg, r), key)


def venv_dir(cfg: dict, r: str) -> str:
    return os.path.join(workdir(cfg, r), f".venv-{cfg['roles'][r]['runtime']}")


def _under(root: str, p: str) -> str:
    return os.path.join(root, p.lstrip("/"))


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


class StageError(Exception):
    pass


def _role(runner, r: str, argv: list[str], cwd: str | None, timeout: float, what: str):
    try:
        return runner.as_role(r, argv, cwd, timeout)
    except _verify.RoleBusy:
        raise StageError(f"{r}：役割が動いている（役割の鍵が使用中。動いている役割の場所を変えない）") from None
    except _verify.RoleLockMissing:
        raise StageError(f"{r}：役割の鍵が無い") from None
    except OSError:
        raise StageError(f"{r}：{what}を起動できない") from None
    except _verify.subprocess.TimeoutExpired:
        raise StageError(f"{r}：{what}が時間切れ") from None


def _author(cfg: dict) -> tuple[str, str]:
    dep = cfg["deploy"]
    name, email = dep.get("git_author_name"), dep.get("git_author_email")
    if not name or not email:
        raise StageError("コミットの作者（deploy.git_author_name・git_author_email）がローカルの上書きに無い（R-SEC-8）")
    if not AUTHOR_EMAIL.match(email):
        raise StageError("deploy.git_author_email が noreply の形（<数字>+<名前>@users.noreply.github.com）でない")
    return name, email


def stage_repositories(cfg: dict, root: str, runner, dry: bool, tool: str) -> dict[str, Any]:
    """役割ごとに、取得・作者・フック。止める問題があれば status=failed（その役割の後は続けない）。"""
    rep: dict[str, Any] = {"stage": "repositories", "status": "planned" if dry else "done", "actions": [],
                           "same": 0, "stray": [], "problems": []}
    keys = [k for k, v in cfg["repositories"].items() if v.get("clone")]
    hook_src = os.path.join(tool, "arh", "hooks", "pre-push")
    try:
        author = None if dry else _author(cfg)
        for r in sorted(cfg["roles"]):
            wd = _under(root, workdir(cfg, r))
            for key in keys:
                url, branch = cfg["repositories"][key]["url"], cfg["repositories"][key]["default_branch"]
                dest = os.path.join(wd, key)
                if os.path.isdir(wd):
                    rep["stray"] += [f"{r}/{n}" for n in sorted(os.listdir(wd)) if n.startswith(f".{key}.tmp-")]
                if os.path.lexists(dest):
                    if os.path.islink(dest) or not os.path.isdir(dest):
                        raise StageError(f"{r}/{key}：取得の場所にディレクトリでない物がある（上書きしない）")
                    if dry:
                        rep["actions"].append(f"{r}/{key}：既にある（dry-run では中身を確かめない）")
                        continue
                    p = _role(runner, r, ["git", "-C", dest, "config", "--get", "remote.origin.url"], None, 60, "git")
                    if p.returncode != 0:
                        raise StageError(f"{r}/{key}：既にある物が git のリポジトリでない（上書きしない）")
                    if p.stdout.strip() != url:
                        raise StageError(f"{r}/{key}：既にあるクローンの URL が設定と違う（上書きしない）")
                    rep["same"] += 1
                else:
                    if dry:
                        rep["actions"].append(f"{r}/{key}：取得する")
                        continue
                    tmp = os.path.join(wd, f".{key}.tmp-{os.urandom(6).hex()}")
                    p = _role(runner, r, ["git", "clone", "--quiet", "--branch", branch, url, tmp], wd, CLONE_TIMEOUT,
                              "git clone")
                    if p.returncode != 0:
                        raise StageError(f"{r}/{key}：取得に失敗（終了 {p.returncode}。認証か通信。一時の名前は消さずに残す）")
                    if os.path.lexists(dest):
                        raise StageError(f"{r}/{key}：取得の間に別の物ができた（置き換えない）")
                    os.rename(tmp, dest)
                    rep["actions"].append(f"{r}/{key}：取得した")
                # 作者（R-SEC-8）
                got = _role(runner, r, ["git", "-C", dest, "config", "--get", "user.email"], None, 60, "git")
                if got.returncode == 0 and got.stdout.strip() not in ("", author[1]):
                    raise StageError(f"{r}/{key}：既にあるクローンの作者の email が設定と違う（上書きしない）")
                if got.returncode != 0 or got.stdout.strip() != author[1]:
                    for k, v in (("user.name", author[0]), ("user.email", author[1])):
                        q = _role(runner, r, ["git", "-C", dest, "config", k, v], None, 60, "git")
                        if q.returncode != 0:
                            raise StageError(f"{r}/{key}：作者を設定できない")
                    rep["actions"].append(f"{r}/{key}：作者を設定した")
                # pre-push のフック（同じなら何もしない、別の物があれば止める）
                hook = os.path.join(dest, ".git", "hooks", "pre-push")
                c = _role(runner, r, ["cmp", "-s", hook_src, hook], None, 60, "cmp")
                if c.returncode == 1:
                    raise StageError(f"{r}/{key}：既にある pre-push のフックが別の物（上書きしない）")
                if c.returncode != 0:
                    q = _role(runner, r, ["install", "-m", "0755", hook_src, hook], None, 60, "install")
                    if q.returncode != 0:
                        raise StageError(f"{r}/{key}：pre-push のフックを置けない")
                    rep["actions"].append(f"{r}/{key}：pre-push のフックを置いた")
    except StageError as e:
        rep["status"], rep["problems"] = "failed", [str(e)]
    return rep


def stage_dependencies(cfg: dict, root: str, runner, dry: bool) -> dict[str, Any]:
    """役割ごとの環境。一覧の無い runtime は導入せず not_installed に出す（合格に数えない）。"""
    rep: dict[str, Any] = {"stage": "dependencies", "status": "planned" if dry else "done", "actions": [],
                           "same": 0, "not_installed": [], "cost": {}, "problems": []}
    dep = cfg["dependencies"]
    timeout = _verify.seconds(dep.get("install_timeout") or INSTALL_TIMEOUT_DEFAULT)
    repo = cfg["project"]["rules_repo"]
    try:
        for r in sorted(cfg["roles"]):
            name = cfg["roles"][r]["runtime"]
            rt = cfg["runtimes"][name]
            if rt["kind"] != "venv":
                continue
            if not rt.get("requirements"):
                rep["not_installed"].append(f"{r}：runtimes.{name}.requirements が無い（固定の一覧が無いので導入しない）")
                continue
            venv = _under(root, venv_dir(cfg, r))
            clone = _under(root, clone_dir(cfg, r, repo))
            req = os.path.join(clone, rt["requirements"])
            if dry:
                rep["actions"].append(f"{r}：環境を{'確かめる' if os.path.lexists(venv) else '作る'}（{name}）")
                continue
            t0 = time.monotonic()
            p = _role(runner, r, ["sha256sum", req], None, 60, "sha256sum")
            if p.returncode != 0 or not p.stdout.split():
                raise StageError(f"{r}：固定の一覧を読めない（{name}）")
            sha = p.stdout.split()[0]
            if os.path.lexists(venv):
                m = _role(runner, r, ["cat", os.path.join(venv, MARK)], None, 60, "cat")
                if m.returncode == 0 and m.stdout.strip() == sha:
                    rep["same"] += 1
                    continue
                if os.path.islink(venv):
                    raise StageError(f"{r}：環境の場所がリンク（たどらない）")
                old = f"{venv}.incomplete-{_stamp()}-{os.urandom(3).hex()}"
                os.rename(venv, old)       # 消さずに名前を変えて残す（途中で止まった・一覧が変わった環境）
                rep["actions"].append(f"{r}：前の環境を名前を変えて残した（{os.path.basename(old)}）")
            py = f"python{dep['python']}"
            steps = [([py, "-m", "venv", venv], "venv"),
                     ([os.path.join(venv, "bin", "pip"), "install", "--no-input", "--require-hashes", "-r", req], "pip")]
            if rt.get("extras"):
                steps.append(([os.path.join(venv, "bin", "pip"), "install", "--no-input", "--no-deps", "-e",
                               f"{clone}[{','.join(rt['extras'])}]"], "pip"))
            steps.append(([os.path.join(venv, "bin", "python"), "-c",
                           "import sys;open(sys.argv[2],'w').write(sys.argv[1])", sha, os.path.join(venv, MARK)], "印"))
            for argv, what in steps:
                q = _role(runner, r, argv, clone, timeout, what)
                if q.returncode != 0:
                    raise StageError(f"{r}：{what}が失敗（終了 {q.returncode}、{name}）")
            size = _role(runner, r, ["du", "-sk", venv], None, 300, "du")
            kb = int(size.stdout.split()[0]) if size.returncode == 0 and size.stdout.split()[:1] != [] \
                and size.stdout.split()[0].isdigit() else None
            rep["cost"][r] = {"seconds": round(time.monotonic() - t0, 1), "kib": kb}
            rep["actions"].append(f"{r}：環境を作った（{name}）")
    except StageError as e:
        rep["status"], rep["problems"] = "failed", [str(e)]
    return rep
