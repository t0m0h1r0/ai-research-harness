"""デプロイの管理者の権限の段（#37。設計 docs/architecture.md の 8.1 節）。標準ライブラリだけ。

段（全て冪等。確かめてから変える。既にある物は信じない）
  os-users   役割の利用者 arh-<r> と判定の利用者 arh-orch。既にあれば、管理者の群に無いことを確かめる（無ければ作る）。
             役割の利用者の linger を有効にする（利用者の systemd。ジョブ）。役割の利用者の記憶の場所 ~/.claude を、その利用者の
             所有・0700 のディレクトリにする（無ければ作る。権限・所有が違えば直す。リンク・ディレクトリでなければ止める）。
             確かめの (c) の条件と同じ（K4-1 R2：展開の中の Claude Code が既定の 755 で作り、(c) が FAIL した。#20 7453269390）。
  ownership  状態の場所の所有と権限を設計 0.6 の表にする。<state> とその上の階層は root の所有で、ほかの利用者が書けないこと
             を確かめる（書ければ止める：名前の付け替えで下の場所を置き換えられるため。PR #36 の E の Minor 1）。
  units      役割の unit（arh-role@.service）と、役割ごとの drop-in（作業の場所）を置く。変われば daemon-reload。
  scheduling 判定の unit（arh-dispatch.service、判定の利用者で動く）と timer（dispatch.interval ごと）、polkit の規則
             （判定の利用者に arh-role@<役割>.service の start だけを許す。V-11）を置く。timer は --enable-timer の明示だけで有効に。
             polkit の本体（polkitd）と D-Bus（dbus）が無ければ、apt の系では入れる（規則は本体が無いと効かない：
             M5 の 4 回目で、判定の利用者の systemctl start が Access denied になった。段 16b で確かめた）。

`--prefix` の下の展開（layout の段）の後に行う。root で動かす（それ以外は拒む）。dry-run は確かめて、行う操作を出すだけ。
操作は Runner（命令を動かす）と Sys（利用者・所有の読み書き）を通すので、試験では偽物に差し替える。
"""

from __future__ import annotations

import grp
import os
import pwd
import re
import stat
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Any, Callable

from . import progress as _progress

ADMIN_GROUPS = {"root", "sudo", "adm", "wheel", "admin", "lxd", "docker", "systemd-journal", "disk", "shadow"}
JUDGE_USER = "arh-orch"
UNIT_DIR = "/etc/systemd/system"
TOOL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATE = os.path.join(TOOL, "arh", "units", "arh-role@.service")
UNITS = os.path.join(TOOL, "arh", "units")
POLKIT_RULE = "/etc/polkit-1/rules.d/50-arh.rules"


def role_user(r: str) -> str:
    return f"arh-{r}"


class AdminError(Exception):
    def __init__(self, problems: list[str]):
        super().__init__("；".join(problems))
        self.problems = problems


CMD_TIMEOUT = 120.0     # 管理者の段の命令の時間の上限（秒）
APT_TIMEOUT = 900.0     # パッケージの導入の時間の上限（秒）
POLKIT_BIN = "/usr/bin/pkaction"                                # polkitd の包みが置く（Debian 13 の polkitd 126）
DBUS_BINS = ("/usr/bin/dbus-daemon", "/usr/bin/dbus-broker")
APT_GET = "/usr/bin/apt-get"
MANAGE_UNITS = "org.freedesktop.systemd1.manage-units"


@dataclass
class Sys:
    """利用者と所有の読み書き。試験では差し替える。root は実際の / の代わりの根（試験用の一時の場所）。"""
    root: str = "/"
    run: Callable[..., Any] | None = None   # None = 呼ぶときに subprocess.run を引く（試験は全体で差し替えられる）
    fake: bool = False          # 命令も利用者も偽物（試験）。偽物でないのに根が / でなければ、dry-run だけ

    def call(self, argv: list[str], **kw):
        # 命令の時間の上限（systemctl・useradd などが戻らないと、デプロイも戻らない：#70 の 3）
        kw.setdefault("timeout", CMD_TIMEOUT)
        return (self.run or subprocess.run)(argv, **kw)

    def path(self, p: str) -> str:
        return os.path.join(self.root, p.lstrip("/"))

    def user(self, name: str):
        try:
            return pwd.getpwnam(name)
        except KeyError:
            return None

    def groups_of(self, name: str) -> set[str]:
        u = self.user(name)
        if u is None:
            return set()
        out = {g.gr_name for g in grp.getgrall() if name in g.gr_mem}
        try:
            out.add(grp.getgrgid(u.pw_gid).gr_name)
        except KeyError:
            pass
        return out

    def uid_gid(self, name: str) -> tuple[int, int]:
        u = self.user(name)
        if u is None:
            raise AdminError([f"利用者 {name} が無い"])
        return u.pw_uid, u.pw_gid

    def chown(self, p: str, uid: int, gid: int) -> None:
        os.chown(p, uid, gid, follow_symlinks=False)

    def root_ids(self) -> tuple[int, int]:
        return 0, 0


@dataclass
class Plan:
    actions: list[str] = field(default_factory=list)     # 行った（dry-run では行う）操作
    ok: list[str] = field(default_factory=list)          # 既に設計どおり
    problems: list[str] = field(default_factory=list)    # 止める理由
    timer: str | None = None                             # 判定の timer の今の状態（scheduling の段）
    timer_active: str | None = None                      # 判定の timer の動作の状態（is-active。start の段が読む）


def _cmd(sysx: Sys, argv: list[str], dry: bool, plan: Plan, what: str, timeout: float = CMD_TIMEOUT) -> None:
    plan.actions.append(what)
    if dry:
        return
    try:
        p = sysx.call(argv, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise AdminError([f"{what}：時間切れ（{int(timeout)} 秒）"]) from None
    except OSError:
        raise AdminError([f"{what}：命令を動かせない"]) from None
    if p.returncode != 0:
        raise AdminError([f"{what}：失敗（終了 {p.returncode}）"])


# ---------------------------------------------------------------- os-users

def stage_users(cfg: dict, sysx: Sys, dry: bool, plan: Plan) -> None:
    names = [JUDGE_USER] + [role_user(r) for r in sorted(cfg["roles"])]
    missing = []
    for name in names:          # 先に全員を確かめる（拒むときは何も変えない）
        if sysx.user(name) is None:
            missing.append(name)
            continue
        bad = sysx.groups_of(name) & ADMIN_GROUPS
        if sysx.user(name).pw_uid == 0:   # uid 0 の別名（E の判定 PR #40 の Minor）
            plan.problems.append(f"利用者 {name} の uid が 0（使わない）")
        elif bad:   # 既にある利用者を信じない（#23 の段 1 で既にある利用者がいた）
            plan.problems.append(f"利用者 {name} が管理者の群（{', '.join(sorted(bad))}）にいる（使わない）")
        else:
            plan.ok.append(f"利用者 {name}")
    if plan.problems:
        raise AdminError(plan.problems)
    for name in missing:
        _cmd(sysx, ["useradd", "-m", "-s", "/bin/bash", "-U", name], dry, plan, f"利用者 {name} を作る")
    for r in sorted(cfg["roles"]):
        name = role_user(r)
        linger = sysx.path(f"/var/lib/systemd/linger/{name}")
        if os.path.exists(linger):
            plan.ok.append(f"linger {name}")
        else:
            _cmd(sysx, ["loginctl", "enable-linger", name], dry, plan, f"linger {name} を有効にする")
    for r in sorted(cfg["roles"]):
        _claude_dir(sysx, role_user(r), dry, plan)


def _claude_dir(sysx: Sys, name: str, dry: bool, plan: Plan) -> None:
    """役割の利用者の ~/.claude を、その利用者の所有・0700 にする。ホームは利用者が書ける場所なので、リンクはたどらない
    （作る時は mkdir、直す時は O_NOFOLLOW で開いた記述子に fchown・fchmod。差し替えられても root がリンクの先を変えない）。"""
    u = sysx.user(name)
    if u is None:
        if not dry:
            raise AdminError([f"利用者 {name} が無い（~/.claude を作れない）"])
        plan.actions.append(f"{name} の ~/.claude を 0700 で作る（利用者は上で作る）")
        return
    home = getattr(u, "pw_dir", "") or ""
    if not home.startswith("/"):
        raise AdminError([f"利用者 {name} のホームが絶対パスでない"])
    p = sysx.path(os.path.join(home, ".claude"))
    uid, gid = sysx.uid_gid(name)
    try:
        s = os.lstat(p)
    except FileNotFoundError:
        plan.actions.append(f"{name} の ~/.claude を 0700 で作る")
        if not dry:
            os.mkdir(p, 0o700)                 # 在れば（リンクでも）FileExistsError で止まる
            _fix_dir(p, uid, gid, name)
        return
    if stat.S_ISLNK(s.st_mode) or not stat.S_ISDIR(s.st_mode):
        plan.problems.append(f"{name} の ~/.claude がリンクかディレクトリでない（たどらない・変えない）")
        raise AdminError(plan.problems)
    if (s.st_uid, s.st_gid, stat.S_IMODE(s.st_mode)) == (uid, gid, 0o700):
        plan.ok.append(f"{name} の ~/.claude")
        return
    plan.actions.append(f"{name} の ~/.claude を {name} の 0700 にする（今は uid {s.st_uid}・{oct(stat.S_IMODE(s.st_mode))}）")
    if not dry:
        _fix_dir(p, uid, gid, name)


def _fix_dir(p: str, uid: int, gid: int, name: str) -> None:
    try:
        fd = os.open(p, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        raise AdminError([f"{name} の ~/.claude を開けない（リンク・ディレクトリでない）"]) from None
    try:
        os.fchown(fd, uid, gid)
        os.fchmod(fd, 0o700)
    finally:
        os.close(fd)


# ---------------------------------------------------------------- ownership

def wanted(cfg: dict) -> list[tuple[str, str, str, int]]:
    """(実際のパス, 種類, 持ち主, 権限)。設計 0.6 の 8.1 節の表。"""
    st = cfg["deploy"]["state"]
    out = [(st, "dir", "root", 0o755), (f"{st}/locks", "dir", "root", 0o755),
           (f"{st}/locks/dispatch", "file", "root", 0o644), (f"{st}/locks/gpu", "file", "root", 0o644),
           (f"{st}/dispatch", "dir", JUDGE_USER, 0o755)]
    for r in sorted(cfg["roles"]):
        out += [(f"{st}/locks/role-{r}", "file", "root", 0o644), (f"{st}/{r}", "dir", "root", 0o755),
                (f"{st}/{r}/out", "dir", "root", 0o700), (f"{st}/{r}/record.json", "file", "root", 0o644),
                (f"{st}/{r}/jobs", "dir", role_user(r), 0o755)]
    # 役割の作業の場所（unit の WorkingDirectory）は役割の利用者の 0700。親の <deploy.root> は root の 0755
    # （展開は root の所有で置くので、付け替えないと役割の unit が作業の場所に入れない。C の判定 PR #44 の軽微 2）
    wr = cfg["deploy"]["root"]
    out.append((wr, "dir", "root", 0o755))
    for r in sorted(cfg["roles"]):
        out.append((os.path.join(wr, cfg["roles"][r]["workdir"]), "dir", role_user(r), 0o700))
    return out


def _parents_safe(sysx: Sys, path: str) -> list[str]:
    """path の上の全ての階層が root の所有で、ほかの利用者・群が書けないこと（PR #36 の E の Minor 1）。"""
    bad = []
    cur = os.path.dirname(path.rstrip("/"))
    while True:
        p = sysx.path(cur)
        try:
            s = os.lstat(p)
        except FileNotFoundError:
            bad.append(f"{cur}：無い")
            break
        if stat.S_ISLNK(s.st_mode):
            bad.append(f"{cur}：シンボリックリンク（たどらない）")
        elif s.st_uid != sysx.root_ids()[0] or s.st_mode & 0o022:
            bad.append(f"{cur}：root の所有でない、または群・ほかの利用者が書ける")
        if cur in ("/", ""):
            break
        cur = os.path.dirname(cur)
    return bad


def stage_ownership(cfg: dict, sysx: Sys, dry: bool, plan: Plan) -> None:
    st = cfg["deploy"]["state"]
    bad = _parents_safe(sysx, st) + _parents_safe(sysx, cfg["deploy"]["root"])
    for real, kind, owner, mode in wanted(cfg):
        p = sysx.path(real)
        try:
            s = os.lstat(p)
        except FileNotFoundError:
            bad.append(f"{real}：無い（先に layout の段）")
            continue
        if stat.S_ISLNK(s.st_mode) or (kind == "dir") != stat.S_ISDIR(s.st_mode) or \
                (kind == "file" and not stat.S_ISREG(s.st_mode)):
            bad.append(f"{real}：種類が違う（リンク・別の種類。たどらない）")
    if bad:
        plan.problems += bad
        raise AdminError(plan.problems)
    for real, kind, owner, mode in wanted(cfg):
        p = sysx.path(real)
        s = os.lstat(p)
        if owner != "root" and sysx.user(owner) is None:
            if not dry:
                raise AdminError([f"利用者 {owner} が無い（os-users の段の後に行う）"])
            plan.actions.append(f"{real}：{owner} の {oct(mode)} にする（利用者は os-users の段で作る）")
            continue
        uid, gid = sysx.root_ids() if owner == "root" else sysx.uid_gid(owner)
        if (s.st_uid, s.st_gid, stat.S_IMODE(s.st_mode)) == (uid, gid, mode):
            plan.ok.append(f"{real}")
            continue
        plan.actions.append(f"{real}：{owner} の {oct(mode)} にする")
        if not dry:
            sysx.chown(p, uid, gid)        # 種類は上で確かめた（リンクでない）
            os.chmod(p, mode)


# ---------------------------------------------------------------- trust（root が動かす・読む物）

def _tree_bad(top: str, label: str, root_uid: int) -> list[str]:
    """top の木の全体が root の所有で、群・ほかの利用者が書けないこと。**リンクはたどらずに拒む**（リンクを経ると、
    書ける場所の物を root が動かす・読む。C・E の判定 PR #40）。道具・設定の木にリンクは要らない。"""
    bad = []
    try:
        if stat.S_ISLNK(os.lstat(top).st_mode):
            return [f"{label}の場所がリンク（たどらない）"]
    except OSError:
        return [f"{label}の場所が無い"]
    for d, dirs, files in os.walk(top, followlinks=False):
        for n in [""] + dirs + files:
            p = os.path.join(d, n) if n else d
            try:
                s = os.lstat(p)
            except OSError:
                continue
            if stat.S_ISLNK(s.st_mode):
                bad.append(f"{label}の {os.path.relpath(p, top)}：リンクがある（たどらない）")
                continue
            if s.st_uid != root_uid or s.st_mode & 0o022:
                bad.append(f"{label}の {os.path.relpath(p, top)}：root の所有でない、または群・ほかの利用者が書ける")
                if len(bad) >= 5:
                    return bad + [f"{label}：ほかにもある（最初の 5 件だけ）"]
    return bad


def stage_trust(cfg: dict, sysx: Sys, dry: bool, plan: Plan, python: str = "/usr/bin/python3", tool: str = TOOL,
                python_given: str | None = None, **_) -> None:
    """unit の + の段は root で <道具>/bin/arh を解釈系で動かし、<config> を読む。道具の木の全体・解釈系・<config> の全体と、
    それぞれの上の階層が root の所有で、群・ほかの利用者が書けないことを確かめる（違えば止める：書ければ root への経路。
    C・E の判定 PR #40）。読むだけなので dry-run でも同じ。"""
    uid = sysx.root_ids()[0]
    bad = []
    if os.path.realpath(tool) != os.path.abspath(tool):
        bad.append("道具の場所がリンクを経る（たどらない）")
    bad += _tree_bad(tool, "道具", uid) + [f"道具の上の階層 {x}" for x in _parents_real(tool, uid)]
    # 解釈系は実体の絶対パスに解き、unit にはその実体を書く（途中のリンク・ディレクトリのリンクを張り替えられても、
    # unit が指すのは確かめた実体：C・E の判定 PR #40）。実体とその上の全ての階層（リンクでないこと）を確かめる
    exe = python      # run_admin の入口で 1 回だけ解いた実体（C・E の判定 PR #43：解き直すと確かめた後の張り替えが入る）
    try:
        st_ = os.lstat(exe)
        if st_.st_uid != uid or st_.st_mode & 0o022:
            bad.append(f"解釈系 {exe}：root の所有でない、または書ける")
    except OSError:
        bad.append(f"解釈系 {exe}：無い")
    bad += [f"解釈系の上の階層 {x}" for x in _parents_real(exe, uid)]
    dirs = _interp_dirs(exe)
    if not dirs:   # 版を割り出せない解釈系は、標準ライブラリと site-packages を確かめられない：使わない（E の判定 PR #44 の Minor 2）
        bad.append(f"解釈系 {exe}：版の番号を割り出せない（python3.N の実体を指定する）")
    else:
        bad += _stdlib_bad(dirs[0], uid)
        # 標準ライブラリの場所の上の階層（<prefix>/lib が書ければ木ごと差し替えられる）と、sys.path で標準ライブラリより前の
        # zip（<prefix>/lib/pythonXY.zip）も確かめる（E の判定 PR #46 の Minor）
        bad += [f"解釈系の標準ライブラリの上の階層 {x}" for x in _parents_real(dirs[0], uid)]
        m = re.match(r"^python(\d+)\.(\d+)$", os.path.basename(exe))
        zp = os.path.join(os.path.dirname(dirs[0]), f"python{m.group(1)}{m.group(2)}.zip")
        try:
            zs = os.lstat(zp)
            if stat.S_ISLNK(zs.st_mode) or zs.st_uid != uid or zs.st_mode & 0o022:
                bad.append(f"解釈系の {zp}：root の所有でない、書ける、またはリンク")
        except FileNotFoundError:
            pass
    for d in dirs:   # 標準ライブラリと site-packages（.pth は root の実行に入る。E の判定 PR #43 の Minor 1）
        try:
            ds = os.lstat(d)
        except OSError:
            continue
        if stat.S_ISLNK(ds.st_mode) or ds.st_uid != uid or ds.st_mode & 0o022:
            bad.append(f"解釈系の {d}：root の所有でない、書ける、またはリンク")
        for n in (os.listdir(d) if os.path.isdir(d) and not stat.S_ISLNK(ds.st_mode) else []):
            if n.endswith(".pth"):
                fs = os.lstat(os.path.join(d, n))
                if stat.S_ISLNK(fs.st_mode) or fs.st_uid != uid or fs.st_mode & 0o022:
                    bad.append(f"解釈系の {os.path.join(d, n)}：root の所有でない、書ける、またはリンク")
    if _is_venv_python(python_given or python):
        # 仮想環境の python は実体にすると環境が変わり、site-packages（.pth）も root の実行に入る：使わない
        bad.append(f"解釈系 {python}：仮想環境の python は使わない（系の python を指定する）")
    conf = cfg["deploy"]["config"]
    bad += _tree_bad(sysx.path(conf), "設定", uid) + _parents_safe(sysx, conf + "/x")
    if bad:
        plan.problems += bad
        raise AdminError(plan.problems)
    plan.ok.append("道具・解釈系・設定は root の所有で書けない")


def real_python(python: str) -> str:
    """unit に書く解釈系：実体の絶対パス。"""
    return os.path.realpath(python)


LINK_HOPS_MAX = 40


def _link_dirs(path: str) -> list[str] | None:
    """path を 1 つずつ解く間に通る全てのリンク（途中の部分・多段の途中を含む）の、置かれた場所（解いた実体の
    ディレクトリ）。解けない・多すぎれば None。途中のリンクが書ける場所にあると、確かめた後に張り替えられる
    （C の軽微・E の Minor 1、PR #46）。系の python にも多段のリンクがある（libpython の .so）ので、拒まずに場所を確かめる。"""
    dirs: list[str] = []
    parts = os.path.abspath(path).split("/")[::-1]
    cur, hops = "/", 0
    while parts:
        n = parts.pop()
        if n in ("", "."):
            continue
        if n == "..":
            cur = os.path.dirname(cur)
            continue
        nxt = os.path.join(cur, n)
        try:
            st_ = os.lstat(nxt)
        except OSError:
            return None
        if stat.S_ISLNK(st_.st_mode):
            hops += 1
            if hops > LINK_HOPS_MAX:
                return None
            if cur not in dirs:
                dirs.append(cur)
            t = os.readlink(nxt)
            if t.startswith("/"):
                cur = "/"
            parts.extend(t.split("/")[::-1])
        else:
            cur = nxt
    return dirs


def _stdlib_bad(top: str, uid: int) -> list[str]:
    """標準ライブラリの木（site-packages・dist-packages の下を除く）の全ての物が root の所有で書けないこと。
    リンク（Debian の sitecustomize.py → /etc/… など）は、リンク先とその場所を確かめる（E の判定 PR #44 の Minor 2）。"""
    bad = []
    if not os.path.isdir(top):
        return [f"解釈系の標準ライブラリ {top}：無い"]
    for d, dirs, files in os.walk(top, followlinks=False):
        dirs[:] = [x for x in dirs if x not in ("site-packages", "dist-packages")]
        for n in [""] + dirs + files:
            p = os.path.join(d, n) if n else d
            try:
                s_ = os.lstat(p)
                if stat.S_ISLNK(s_.st_mode):
                    t = os.path.realpath(p)
                    s_ = os.stat(t)
                    if stat.S_ISDIR(s_.st_mode):   # ディレクトリへのリンクは中を確かめられない：拒む（系の python には無い）
                        bad.append(f"解釈系の標準ライブラリの {os.path.relpath(p, top)}：ディレクトリへのリンク")
                        continue
                    ps = os.stat(os.path.dirname(t))
                    if ps.st_uid != uid or ps.st_mode & 0o022:
                        bad.append(f"解釈系の標準ライブラリの {os.path.relpath(p, top)}：リンク先の場所が書ける")
                    # リンク先の上の階層と、解く間に通る全てのリンクの置き場所（多段の途中・途中のディレクトリのリンク）
                    hops = _link_dirs(p)
                    if hops is None:
                        bad.append(f"解釈系の標準ライブラリの {os.path.relpath(p, top)}：リンクを解けない")
                        continue
                    for x in [os.path.dirname(t)] + hops:
                        if x == top or x.startswith(top.rstrip("/") + "/"):
                            continue     # 標準ライブラリの木の中は、木の歩きで確かめる
                        try:
                            xs = os.lstat(x)
                        except OSError:
                            bad.append(f"解釈系の標準ライブラリの {os.path.relpath(p, top)}：リンクの途中の場所 {x} が無い")
                            continue
                        if stat.S_ISLNK(xs.st_mode) or xs.st_uid != uid or xs.st_mode & 0o022 or _parents_real(x + "/.", uid):
                            bad.append(f"解釈系の標準ライブラリの {os.path.relpath(p, top)}：リンクの途中の場所 {x} か"
                                       "その上が、root の所有でない・書ける・リンク")
            except OSError:
                bad.append(f"解釈系の標準ライブラリの {os.path.relpath(p, top)}：確かめられない")
                continue
            if s_.st_uid != uid or s_.st_mode & 0o022:
                bad.append(f"解釈系の標準ライブラリの {os.path.relpath(p, top)}：root の所有でない、または書ける")
            if len(bad) >= 5:
                return bad + ["解釈系の標準ライブラリ：ほかにもある（最初の 5 件だけ）"]
    return bad


def _interp_dirs(exe: str) -> list[str]:
    """解釈系の実体から割り出す、標準ライブラリと site-packages の場所（実行せずに）。"""
    m = re.match(r"^python(\d+)\.(\d+)$", os.path.basename(exe))
    if not m:
        return []
    ver = f"python{m.group(1)}.{m.group(2)}"
    prefix = os.path.dirname(os.path.dirname(exe))
    return [os.path.join(prefix, "lib", ver), os.path.join(prefix, "lib", ver, "site-packages"),
            os.path.join(prefix, "lib", f"python{m.group(1)}", "dist-packages"),
            os.path.join(prefix, "local", "lib", ver, "dist-packages")]


def _is_venv_python(python: str) -> bool:
    d = os.path.dirname(os.path.abspath(python))
    return any(os.path.isfile(os.path.join(c, "pyvenv.cfg")) for c in (d, os.path.dirname(d)))


def _parents_real(path: str, root_uid: int) -> list[str]:
    bad = []
    cur = os.path.dirname(os.path.abspath(path))
    while True:
        try:
            s = os.lstat(cur)
            if stat.S_ISLNK(s.st_mode):
                bad.append(f"{cur}：リンク（実体の上の階層にリンクは無いはず）")
            elif (s.st_uid != root_uid or s.st_mode & 0o022) and not (s.st_mode & stat.S_ISVTX and cur == "/tmp"):
                bad.append(f"{cur}：root の所有でない、または群・ほかの利用者が書ける")
        except OSError:
            bad.append(f"{cur}：無い")
        if cur == "/":
            break
        cur = os.path.dirname(cur)
    return bad


# ---------------------------------------------------------------- units

def unit_text(cfg: dict, python: str | None = None, tool: str = TOOL, runtime_max: str = "6h") -> str:
    """python は run_admin が 1 回だけ解いた実体（指定が無ければ既定の /usr/bin/python3 をここで解く）。"""
    dep = cfg["deploy"]
    conf = dep["config"]
    with open(TEMPLATE, encoding="utf-8") as f:
        t = f.read()
    local = os.path.join(conf, "local.toml")
    t = t.replace("User=@ROLE_USER@", "User=arh-%i").replace("--owner @ROLE_USER@", "--owner arh-%i")
    t = t.replace("WorkingDirectory=@ROLE_WORKDIR@\n", "")         # 役割ごとの drop-in に書く
    reps = {"@PYTHON@": python or real_python("/usr/bin/python3"), "@TOOL@": tool, "@PROFILE@": os.path.join(conf, "profile.toml"),
            "@LOCAL@": local, "@STATE@": dep["state"], "@CONFIG@": conf, "@RUNTIME_MAX@": runtime_max}
    for k, v in reps.items():
        t = t.replace(k, v)
    body = [ln for ln in t.splitlines() if not ln.startswith("#")]
    if any("@" in ln.replace("arh-role@", "") for ln in body):
        raise AdminError(["unit の雛形に埋まっていない @…@ がある"])
    return t


def _fill(text: str, reps: dict[str, str]) -> str:
    for k, v in reps.items():
        text = text.replace(k, v)
    if any("@" in ln.replace("arh-role@", "") for ln in text.splitlines()
           if not ln.lstrip().startswith(("#", "//"))):
        raise AdminError(["雛形に埋まっていない @…@ がある"])
    return text


def scheduling_texts(cfg: dict, python: str | None = None, tool: str = TOOL, no_lease: bool = False,
                     **_) -> dict[str, str]:
    """判定の unit・timer と polkit の規則（scheduling の段）。"""
    dep = cfg["deploy"]
    conf = dep["config"]
    reps = {"@PYTHON@": python or real_python("/usr/bin/python3"), "@TOOL@": tool, "@PROFILE@": os.path.join(conf, "profile.toml"),
            "@LOCAL@": os.path.join(conf, "local.toml"), "@STATE@": dep["state"], "@CONFIG@": conf,
            "@INTERVAL@": cfg["dispatch"]["interval"],
            # 稼働の権利（M4）は未実装：単一のホストの試験であることの明示（--no-lease）が無ければ、判定は拒む
            "@EXTRA@": " --no-lease" if no_lease else ""}
    out = {}
    for name in ("arh-dispatch.service", "arh-dispatch.timer"):
        with open(os.path.join(UNITS, name), encoding="utf-8") as f:
            out[f"{UNIT_DIR}/{name}"] = _fill(f.read(), reps)
    with open(os.path.join(UNITS, "50-arh.rules"), encoding="utf-8") as f:
        out[POLKIT_RULE] = f.read()
    return out


def stage_scheduling(cfg: dict, sysx: Sys, dry: bool, plan: Plan, enable_timer: bool = False,
                     disable_timer: bool = False, **kw) -> None:
    """判定の unit・timer と polkit の規則を置く。timer は置くだけで、--enable-timer の明示のときだけ有効にする
    （有効にすると自動の起動が始まる）。"""
    ensure_polkit(sysx, dry, plan)
    for real, text in scheduling_texts(cfg, **kw).items():
        _put(sysx, real, text, dry, plan)
    # 役割の unit・判定の unit の両方を置いた後に、毎回 1 回（C の判定 PR #40・#41 の軽微）
    _cmd(sysx, ["systemctl", "daemon-reload"], dry, plan, "systemctl daemon-reload")
    # polkit に問い合わせられること（本体が D-Bus で起動し、unit の管理の操作を知っている）。判定の利用者が実際に
    # 許されるかは、規則の中身と本体の両方に依るので、ここでは本体に届くことまで（C の 4 回目の重要 1 の (b) の範囲）
    if not dry:
        try:
            q = sysx.call(["pkaction", "--action-id", MANAGE_UNITS], capture_output=True, text=True)
            rc = q.returncode
        except (OSError, subprocess.SubprocessError):
            rc = None
        if rc != 0:
            raise AdminError([f"polkit に問い合わせられない（pkaction の終了 {rc}。本体が D-Bus で起動しない見込み）"])
        plan.ok.append("polkit に問い合わせられる（unit の管理の操作）")
    if enable_timer and disable_timer:
        raise AdminError(["--enable-timer と --disable-timer は同時に指定できない"])
    if enable_timer:
        _cmd(sysx, ["systemctl", "enable", "--now", "arh-dispatch.timer"], dry, plan, "判定の timer を有効にする")
    elif disable_timer:
        _cmd(sysx, ["systemctl", "disable", "--now", "arh-dispatch.timer"], dry, plan, "判定の timer を止める")
    # 今の状態を報告する（前に有効にした timer は、明示が無ければそのまま。E の判定 PR #41 の Minor）
    if sysx.root != "/" and not sysx.fake:
        now = act = "unknown（代わりの根：本物の計算機の状態は聞かない。E の判定 PR #41 の Minor 2）"
    else:
        def ask(verb: str) -> str:
            try:
                p = sysx.call(["systemctl", verb, "arh-dispatch.timer"], capture_output=True, text=True)
                return (p.stdout or "").strip() or "unknown"
            except (OSError, subprocess.SubprocessError):
                return "unknown"
        now, act = ask("is-enabled"), ask("is-active")     # 動作の状態も読む（start の段が確かめる。#128）
    plan.ok.append(f"判定の timer の今の状態：{now}・{act}")
    plan.timer, plan.timer_active = now, act


def ensure_polkit(sysx: Sys, dry: bool, plan: Plan) -> None:
    """polkit の本体と D-Bus が無ければ、apt の系では入れる（冪等。入れた物を報告の操作に書く）。apt でない系は止める
    （入れる物の名を示す）。判定の利用者に役割の unit の start を許す規則は、本体が無いと効かない（M5 の 4 回目）。"""
    need = []
    if not os.path.exists(sysx.path(POLKIT_BIN)):
        need.append("polkitd")
    if not any(os.path.exists(sysx.path(b)) for b in DBUS_BINS):
        need.append("dbus")
    if not need:
        plan.ok.append("polkit の本体と D-Bus がある")
        return
    if not os.path.exists(sysx.path(APT_GET)):
        raise AdminError([f"{'・'.join(need)} が無い（判定の利用者が役割の unit を始めるのに要る）。apt でない系なので、"
                          f"先に入れてからデプロイする"])
    what = f"{'・'.join(need)} を入れる（apt。判定の利用者が役割の unit を始めるのに要る）"
    plan.actions.append(what)
    if dry:
        return
    try:
        p = sysx.call(["env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "install", "-y", "--no-install-recommends",
                       *need], capture_output=True, text=True, timeout=APT_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise AdminError([f"{what}：時間切れ（{int(APT_TIMEOUT)} 秒）"]) from None
    except OSError:
        raise AdminError([f"{what}：命令を動かせない"]) from None
    if p.returncode != 0:
        raise AdminError([f"{what}：失敗（終了 {p.returncode}）"])
    # 入った包みと版（依存を含む）を残す（版の固定と、後で原因を調べるため。PR #103 の E の軽微 1）
    got = re.findall(r"^Setting up ([a-z0-9][a-z0-9.+:-]*) \(([0-9A-Za-z.+~:-]+)\)", p.stdout or "", re.M)
    # 報告の操作の文に足す（段の報告は ok を数でしか出さないため）
    plan.actions[-1] = f"{what}：入った包み " + ("、".join(f"{a} {b}" for a, b in got) if got else "（apt の出力から読めない）")
    if not os.path.exists(sysx.path(POLKIT_BIN)):
        raise AdminError(["polkitd を入れたが、本体が見つからない"])


STOPPED_TIMER_STATES = ("disabled", "not-found", "masked")


def stop_timer(sysx: Sys) -> dict[str, Any]:
    """判定の timer だけを止めて無効にする（5 段を流し直さない：前の段の失敗で届かなくならないように。C の判定 PR #63）。
    止めた後に有効・動作の状態を読み直し、止まったと確かめられたときだけ ok（E の判定 PR #63 の Minor 1）。
    状態が何であっても流す（無効の timer に流しても害が無い。`enabled-runtime`・start だけの timer も止める）。"""
    if sysx.root != "/" and not sysx.fake:
        return {"ok": False, "state": "unknown", "active": "unknown",
                "detail": "代わりの根では本物の計算機の timer を止めない"}
    problems = []
    try:
        p = sysx.call(["systemctl", "disable", "--now", "arh-dispatch.timer"], capture_output=True, text=True)
        if p.returncode != 0:
            problems.append(f"systemctl disable --now の終了 {p.returncode}")
    except subprocess.TimeoutExpired:
        problems.append("systemctl disable --now が時間切れ")
    except OSError:
        problems.append("systemctl を動かせない")

    def ask(verb: str) -> str:
        try:
            q = sysx.call(["systemctl", verb, "arh-dispatch.timer"], capture_output=True, text=True)
        except (OSError, subprocess.SubprocessError):
            return "unknown"
        out = (q.stdout or "").strip()
        if not out and "No such file" in (q.stderr or ""):
            return "not-found"
        return out or "unknown"
    state, active = ask("is-enabled"), ask("is-active")
    ok = state in STOPPED_TIMER_STATES and active not in ("active", "activating", "reloading", "unknown")
    if ok:
        detail = f"判定の timer を止めた（{state}・{active}）"
    else:
        detail = f"判定の timer を止められたと確かめられない（{state}・{active}" + (f"、{'、'.join(problems)}" if problems else "") + "）"
    return {"ok": ok, "state": state, "active": active, "detail": detail}


def token_file(cfg: dict, user: str) -> str:
    """GitHub のトークンの置き場所（#128）：root の所有・0600 の <config>/secrets/github-<利用者>.env（人が置く）。
    利用者が書けない場所にする（利用者のホームだと、リンクの差し替えで systemd に別の役割のトークンを読ませられる：C）。"""
    return os.path.join(cfg["deploy"]["config"], "secrets", f"github-{user}.env")


def dropin_text(cfg: dict, r: str) -> str:
    wd = os.path.join(cfg["deploy"]["root"], cfg["roles"][r]["workdir"])
    return (f"# arh：役割 {r} の作業の場所と GitHub のトークン（デプロイの管理者の段が置く。トークンは systemd が読む：#128）\n"
            f"[Service]\nWorkingDirectory={wd}\nEnvironmentFile=-{token_file(cfg, f'arh-{r}')}\n")


def _put(sysx: Sys, real: str, text: str, dry: bool, plan: Plan) -> bool:
    p = sysx.path(real)
    try:
        with open(p, encoding="utf-8") as f:
            same = f.read() == text
        if same and stat.S_IMODE(os.lstat(p).st_mode) == 0o644:
            plan.ok.append(real)
            return False
    except FileNotFoundError:
        pass
    plan.actions.append(f"{real} を置く")
    if not dry:
        d = os.path.dirname(p)
        if not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)
            os.chmod(d, 0o755)          # umask に依らない（C の判定 PR #41 の軽微 1）
        tmp = f"{p}.arh-tmp-{os.getpid()}"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            os.fchmod(f.fileno(), 0o644)
            f.write(text)
        os.replace(tmp, p)
    return True


def stage_units(cfg: dict, sysx: Sys, dry: bool, plan: Plan, python: str | None = None, tool: str = TOOL,
                runtime_max: str = "6h", **_) -> None:
    changed = _put(sysx, f"{UNIT_DIR}/arh-role@.service", unit_text(cfg, python, tool, runtime_max), dry, plan)
    for r in sorted(cfg["roles"]):
        changed |= _put(sysx, f"{UNIT_DIR}/arh-role@{r}.service.d/10-arh.conf", dropin_text(cfg, r), dry, plan)
    # daemon-reload は scheduling の段で、毎回 1 回（前の実行の reload の失敗の後に、同じ内容のまま成功を報告しない）


# ---------------------------------------------------------------- 入口

def run_admin(cfg: dict, dry_run: bool = False, sysx: Sys | None = None, require_root: bool = True,
              **unit_kw) -> dict[str, Any]:
    """管理者の段を順に行う。報告は段ごとの操作・設計どおりの物・止めた理由。"""
    sysx = sysx or Sys()
    if require_root and os.geteuid() != 0 and not dry_run:
        raise AdminError(["管理者の段は root で動かす（dry-run は誰でも）"])
    if sysx.root != "/" and not sysx.fake and not dry_run:
        # 代わりの根はパスだけを置き換える。命令（useradd など）は本物の計算機に走るので、dry-run だけ（E の判定 PR #40）
        raise AdminError(["--root が / でないときは --dry-run だけ（命令は本物の計算機に対して動くため）"])
    # 解釈系は入口で 1 回だけ実体に解き、その値を全ての段に渡す（確かめた物と unit に書く物を同じにする。C・E の判定 PR #43）
    given = unit_kw.get("python") or "/usr/bin/python3"
    unit_kw = {**unit_kw, "python": real_python(given), "python_given": given}
    report: dict[str, Any] = {"dry_run": dry_run, "stages": []}
    stages = (("os-users", stage_users), ("ownership", stage_ownership), ("trust", stage_trust), ("units", stage_units),
              ("scheduling", stage_scheduling))
    for name, fn in stages:
        plan = Plan()
        if not dry_run:                                # dry-run では印を書かない（C の判定 PR #96 の重要 1）
            _progress.mark(name, "start")
        try:
            fn(cfg, sysx, dry_run, plan, **(unit_kw if name in ("trust", "units", "scheduling") else {}))
            status = "done" if not dry_run else "planned"
        except AdminError as e:
            plan.problems = e.problems
            status = "failed"
        entry = {"stage": name, "status": status, "actions": plan.actions, "ok": len(plan.ok), "problems": plan.problems}
        if plan.timer is not None:
            entry["timer"] = plan.timer
            entry["timer_active"] = plan.timer_active
        report["stages"].append(entry)
        if not dry_run:
            _progress.mark(name, status)
        if status == "failed":
            break
    report["ok"] = all(s["status"] != "failed" for s in report["stages"]) and len(report["stages"]) == len(stages)
    return report


if __name__ == "__main__":
    sys.exit("python3 -m arh deploy-admin を使う")
