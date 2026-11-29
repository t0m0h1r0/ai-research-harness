"""デプロイの骨格（#14）。今の段階は --prefix の下への展開だけ（管理者の権限の段は作らない）。

段（R-DEP-1 の一部）
  1 preflight  前提の検査（arh doctor）。FAIL・UNKNOWN があれば止める（R-DEP-6）
  2 prefix     展開先の検査：既存の作業の場所（生きているセッションの作業の場所、~/.claude、ホーム）と重ならない（R-DEP-8）
  3 plan       作る物の一覧（ディレクトリと、設定から生成するファイル）
  4 inspect    全ての物を、書く前に検査する：無い → 作る／同じ → 何もしない／違う → 衝突
               衝突が 1 つでもあれば、何も書かずに止めて報告する（R-DEP-2・3）
  5 apply      作るだけ（既存の物を上書き・削除しない）。ファイルは一時の名前に書いてから置き換える
  6 verify     もう一度検査して、全てが「同じ」であること
途中で止まった後の再実行は、4 の検査で、作り終えた物が「同じ」になるので、続きから完了する（R-DEP-4）。

まだ作らない段：OS の利用者の作成、リポジトリの取得、実行の環境、systemd の登録、研究の開始（#9 の後の別の Issue）。
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
from dataclasses import dataclass
from typing import Any, Callable

from . import config as _config
from . import doctor as _doctor
from . import sessionstate as _ss

CREATE, SAME, CONFLICT = "create", "same", "conflict"

# 役割の Claude Code の設定に入れる拒否の規則（要求仕様 R-JOB-3：名前の一致による停止を使わない）
DENY_BASH = ["Bash(pkill:*)", "Bash(killall:*)"]


@dataclass(frozen=True)
class Item:
    kind: str            # "dir" か "file"
    path: str            # 展開先の絶対パス
    mode: int
    content: bytes | None = None
    note: str = ""


class DeployError(Exception):
    def __init__(self, step: str, problems: list[str]):
        super().__init__(f"{step}: " + "；".join(problems))
        self.step, self.problems = step, problems


# ---------------------------------------------------------------- 2 展開先

def _real(p: str) -> str:
    return os.path.realpath(os.path.expanduser(p))


def _overlaps(a: str, b: str) -> bool:
    a, b = _real(a), _real(b)
    return a == b or a.startswith(b.rstrip("/") + "/") or b.startswith(a.rstrip("/") + "/")


def check_prefix(prefix: str, claude_home: str = "~/.claude", home: str = "~") -> list[str]:
    """展開先が、既存の作業の場所と重ならないか。問題の一覧（空なら良い）。"""
    problems = []
    if not os.path.isabs(prefix):
        problems.append("--prefix は絶対パスにする")
        return problems
    rp = _real(prefix)
    if rp == "/":
        problems.append("--prefix に / は使えない")
    protected = [("~/.claude（会話の履歴・記憶）", claude_home)]
    entries, _ = _ss.load_registry(_real(claude_home))
    for e in entries:
        if e.cwd and _ss.entry_alive(e) is True:
            protected.append(("生きているセッションの作業の場所", e.cwd))
    for label, p in protected:
        if _overlaps(rp, p):
            problems.append(f"{label}と重なる")
    if _real(home) == rp or _real(home).startswith(rp.rstrip("/") + "/"):
        problems.append("ホームディレクトリを含む")
    return sorted(set(problems))


# ---------------------------------------------------------------- 3 計画

def under(prefix: str, abs_path: str) -> str:
    return os.path.join(prefix, abs_path.lstrip("/"))


def role_settings(role: dict) -> dict[str, Any]:
    """役割の Claude Code の設定（--settings で渡す）。代替のモデルは入れない（R-ORC-7）。
    許可の一覧（allow）と推論の設定（--effort）は、役割の起動（M2）で渡す。ここは文書にある鍵（model・permissions）だけ。"""
    return {
        "model": role["model"],
        "permissions": {"deny": list(DENY_BASH)},
    }


def _json_bytes(d: Any) -> bytes:
    return (json.dumps(d, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def plan(cfg: dict, prefix: str, profile_path: str, local_path: str | None) -> list[Item]:
    dep = cfg["deploy"]
    conf = under(prefix, dep["config"])
    root = under(prefix, dep["root"])
    state = under(prefix, dep["state"])
    items: list[Item] = [
        Item("dir", conf, 0o755),
        Item("dir", os.path.join(conf, "roles"), 0o755),
        Item("dir", os.path.join(conf, "secrets"), 0o750, note="認証情報は運用者が置く（ここでは作らない）"),
        Item("dir", root, 0o755),
        Item("dir", state, 0o755),
        Item("dir", os.path.join(state, "locks"), 0o775),
    ]
    with open(profile_path, "rb") as f:
        items.append(Item("file", os.path.join(conf, "profile.toml"), 0o644, f.read(), "プロファイルの写し"))
    if local_path:
        with open(local_path, "rb") as f:
            items.append(Item("file", os.path.join(conf, "local.toml"), 0o640, f.read(), "ローカルの上書きの写し"))
    items.append(Item("file", os.path.join(conf, "project.json"), 0o644, _json_bytes(cfg), "検証済みの設定"))
    for r in sorted(cfg["roles"]):
        role = cfg["roles"][r]
        items += [
            Item("dir", os.path.join(conf, "roles", r), 0o755),
            Item("file", os.path.join(conf, "roles", r, "settings.json"), 0o644, _json_bytes(role_settings(role)),
                 "役割の Claude Code の設定"),
            Item("dir", os.path.join(root, role["workdir"]), 0o700, note="役割の作業の場所"),
            # 役割の利用者のホーム（自動の記憶・会話の履歴の場所）。実際の配置では OS の利用者のホーム
            Item("dir", os.path.join(prefix, "home", f"arh-{r}"), 0o700, note="役割の記憶の場所の親"),
            Item("dir", os.path.join(prefix, "home", f"arh-{r}", ".claude"), 0o700),
            Item("dir", os.path.join(state, r), 0o700),
        ]
    return items


# ---------------------------------------------------------------- 4〜6

def inspect(it: Item) -> tuple[str, str]:
    try:
        st = os.lstat(it.path)
    except FileNotFoundError:
        return CREATE, ""
    except OSError as e:
        return CONFLICT, f"検査できない（{type(e).__name__}）"
    if stat.S_ISLNK(st.st_mode):
        return CONFLICT, "シンボリックリンクがある（たどらない）"
    if it.kind == "dir":
        if not stat.S_ISDIR(st.st_mode):
            return CONFLICT, "ディレクトリでない物がある"
        if stat.S_IMODE(st.st_mode) != it.mode:
            return CONFLICT, f"権限が違う（{oct(stat.S_IMODE(st.st_mode))}、期待 {oct(it.mode)}）"
        return SAME, ""
    if not stat.S_ISREG(st.st_mode):
        return CONFLICT, "通常のファイルでない物がある"
    with open(it.path, "rb") as f:
        data = f.read()
    if data != it.content:
        return CONFLICT, (f"内容が違う（既存 {hashlib.sha256(data).hexdigest()[:12]}、"
                          f"生成 {hashlib.sha256(it.content or b'').hexdigest()[:12]}）")
    if stat.S_IMODE(st.st_mode) != it.mode:
        return CONFLICT, f"権限が違う（{oct(stat.S_IMODE(st.st_mode))}、期待 {oct(it.mode)}）"
    return SAME, ""


def stale_temps(path: str) -> list[str]:
    """強制終了で残った、自分の一時のファイル（作った pid が生きていないもの）。"""
    d, base = os.path.split(path)
    out = []
    try:
        names = os.listdir(d)
    except OSError:
        return out
    for n in names:
        if n.startswith(base + ".arh-tmp-"):
            pid = n.rsplit("-", 1)[-1]
            if pid.isdigit() and _ss.pid_alive(int(pid)) is False:
                out.append(os.path.join(d, n))
    return out


def _create(it: Item) -> None:
    if it.kind == "dir":
        os.mkdir(it.path, it.mode)
        os.chmod(it.path, it.mode)  # umask の影響を除く
        return
    tmp = f"{it.path}.arh-tmp-{os.getpid()}"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, it.mode)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(it.content or b"")
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, it.mode)
        # 作るだけ：検査の後に別の物ができていたら、置き換えずに止める
        try:
            os.link(tmp, it.path)
        except FileExistsError:
            raise DeployError("apply", [f"{it.path}：検査の後に別の物ができた（置き換えない）"]) from None
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass


def deploy(profile_path: str, local_path: str | None, prefix: str, dry_run: bool = False,
           claude_home: str = "~/.claude", home: str = "~", run_doctor: bool = True,
           doctor_fn: Callable[..., list] | None = None,
           create_fn: Callable[[Item], None] = _create) -> dict[str, Any]:
    report: dict[str, Any] = {"prefix": "<PREFIX>", "dry_run": dry_run, "steps": []}

    def step(name, ok, detail):
        report["steps"].append({"step": name, "ok": ok, "detail": detail})

    # 1 preflight
    if run_doctor:
        checks = (doctor_fn or _doctor.run_all)(profile_path, local_path, claude_home=claude_home, network=False)
        bad = [f"{c.name}：{c.detail}" for c in checks if c.result in (_doctor.FAIL, _doctor.UNKNOWN)]
        step("preflight", not bad, bad or "FAIL・UNKNOWN なし")
        if bad:
            raise DeployError("preflight", bad)
    cfg = _config.load(profile_path, local_path)
    # 2 prefix
    probs = check_prefix(prefix, claude_home, home)
    step("prefix", not probs, probs or "既存の作業の場所と重ならない")
    if probs:
        raise DeployError("prefix", probs)
    # 3 plan・4 inspect
    items = plan(cfg, prefix, profile_path, local_path)
    rel = lambda p: os.path.relpath(p, prefix)  # noqa: E731（報告は展開先からの相対のパス）
    states = [(it, *inspect(it)) for it in items]
    conflicts = [f"{rel(it.path)}：{why}" for it, s, why in states if s == CONFLICT]
    todo = [it for it, s, _ in states if s == CREATE]
    step("inspect", not conflicts, conflicts or f"作る {len(todo)}、同じ {len(items) - len(todo)}")
    report["plan"] = [{"path": rel(it.path), "kind": it.kind, "mode": oct(it.mode), "state": s}
                      for it, s, _ in states]
    if conflicts:
        raise DeployError("inspect", conflicts)
    if dry_run:
        return report
    # 5 apply（親から順に。plan の順は親が先）
    if not os.path.isdir(prefix):
        os.makedirs(prefix, 0o755)
    removed = 0
    for it in items:
        if it.kind == "file":
            for t in stale_temps(it.path):
                os.unlink(t)
                removed += 1
    for it in todo:
        parent = os.path.dirname(it.path)
        if not os.path.isdir(parent):
            os.makedirs(parent, 0o755)
        create_fn(it)
    step("apply", True, f"作った {len(todo)}" + (f"、残っていた一時のファイルを {removed} 個消した" if removed else ""))
    # 6 verify
    after = [f"{rel(it.path)}：{s} {why}" for it in items for s, why in [inspect(it)] if s != SAME]
    step("verify", not after, after or "全て一致")
    if after:
        raise DeployError("verify", after)
    return report
