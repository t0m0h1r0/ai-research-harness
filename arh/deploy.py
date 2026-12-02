"""デプロイの単一の入口（#14、R-DEP-10）。今の段階は --prefix の下への展開だけ（管理者の権限の段は作らない）。

全ての段（stages）を順に報告する：preflight → dependencies → os-users → repositories → layout → auth →
scheduling → verification → start。**未実装の段は status=not-implemented と出し、黙って飛ばさない。**
動作の確認（verification、R-DEP-9）は (a)〜(f) を PASS・FAIL・MISSING・NOT RUN で記録し、
全てが PASS のときだけ研究を開始できる（R-DEP-6）。今の版では研究を開始しない（start は未実装）。

以下は layout の段の中の手順（steps）：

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
from . import progress as _progress
from . import sessionstate as _ss

CREATE, SAME, CONFLICT = "create", "same", "conflict"
DEPLOYED_MARK = ".arh-deployed"   # 展開が最後まで終わった印（<state> の下）。これがあるのに記録が無い = 記録が失われた

# 役割の Claude Code の設定に入れる拒否の規則（要求仕様 R-JOB-3：名前の一致による停止を使わない）
DENY_BASH = ["Bash(pkill:*)", "Bash(killall:*)"]
# 起動の経路を増やす道具（設計 1 節の 6）。判定が初期化の記録で残りを検出する一覧（arh/dispatch.py）と同じ物を拒む。
# MCP のサーバは名前（mcp__<サーバ>）で、そのサーバの全ての道具を拒む。deny が Skill・初期化の一覧に効くかは未確認（V-10）
DENY_LAUNCH_TOOLS = ["CronCreate", "CronDelete", "ScheduleWakeup", "RemoteTrigger", "SendMessage", "PushNotification",
                     "mcp__claude-code-remote"]
DENY_SKILLS = ["Skill(loop)", "Skill(schedule)"]


@dataclass(frozen=True)
class Item:
    kind: str            # "dir"・"file"・"init"（無ければ作る。あれば中身を問わない：役割が動くと変わる記録）
    path: str            # 展開先の絶対パス
    mode: int
    content: bytes | None = None
    note: str = ""


class DeployError(Exception):
    def __init__(self, step: str, problems: list[str], report: dict | None = None):
        super().__init__(f"{step}: " + "；".join(problems))
        self.step, self.problems = step, problems
        self.report = report      # 途中まで進んだ段の報告（管理者の段が途中で止まったときの済んだ操作・timer の状態）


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
    entries, errors = _ss.load_registry(_real(claude_home))

    def alive(e):
        try:
            return _ss.entry_alive(e)
        except (OverflowError, ValueError):   # 巨大な pid など（E の Minor 3）
            return None
    if os.path.isdir(_real(claude_home)) and os.path.isdir(os.path.join(_real(claude_home), "sessions")):
        unknown = [e for e in entries if e.pid is None or alive(e) is None]
        if errors or unknown:
            problems.append(f"セッションの登録を確かめられない（読めない {len(errors)} 個、生存が不明 {len(unknown)} 個）。"
                            "生きている作業の場所と重ならないことを確かめられないので止める")
    for e in entries:
        if alive(e) is True:
            if not e.cwd:
                problems.append("作業の場所の分からない生きているセッションがある（重ならないことを確かめられないので止める）")
                continue
            protected.append(("生きているセッションの作業の場所", e.cwd))
    for label, p in protected:
        if _overlaps(rp, p):
            problems.append(f"{label}と重なる")
    if _real(home) == rp or _real(home).startswith(rp.rstrip("/") + "/"):
        problems.append("ホームディレクトリを含む")
    return sorted(set(problems))


def system_overlaps(items: list[Item], root: str, claude_home: str, homes: list[str]) -> list[str]:
    """本物の計算機への展開で、計画の物が、利用者のホーム・~/.claude・生きている作業の場所に触れないか
    （同じ・その中・それを含む。F の条件 #37）。確かめられなければ止める。"""
    problems = []
    protected = []
    for h in homes:
        if h and h not in ("/", "/nonexistent"):
            protected.append(("利用者のホーム", h))
            if _real(h) != h:   # ホームがリンク（展開先を指しうる）なら、実体でも比べる（E の判定 PR #44 の Minor 3）
                protected.append(("利用者のホーム（リンクの先）", _real(h)))
    if not os.path.isdir(_real(claude_home)):
        # 起動した利用者と違う利用者（sudo で HOME が変わるなど）のセッションを守れないので止める（E の判定 PR #44 の Minor 3）
        problems.append("~/.claude が無い（起動した利用者が違う可能性。研究のセッションの ~/.claude を --claude-home で指定する）")
    protected.append(("~/.claude（会話の履歴・記憶）", _real(claude_home)))
    entries, errors = _ss.load_registry(_real(claude_home))
    if os.path.isdir(os.path.join(_real(claude_home), "sessions")):
        unknown = [e for e in entries if e.pid is None or _ss.entry_alive(e) is None]
        if errors or unknown:
            problems.append("セッションの登録を確かめられない（生きている作業の場所と触れないことを確かめられないので止める）")
    for e in entries:
        if _ss.entry_alive(e) is True:
            if not e.cwd:
                problems.append("作業の場所の分からない生きているセッションがある（止める）")
            else:
                protected.append(("生きているセッションの作業の場所", e.cwd))
    for it in items:
        real = it.path if root == "/" else os.path.join("/", os.path.relpath(it.path, root))
        for label, q in protected:
            q = q.rstrip("/") or "/"
            if real == q or real.startswith(q + "/") or q.startswith(real.rstrip("/") + "/"):
                problems.append(f"{label}に触れる計画（{real}）")
    return sorted(set(problems))


# ---------------------------------------------------------------- 3 計画

def under(prefix: str, abs_path: str) -> str:
    return os.path.join(prefix, abs_path.lstrip("/"))


def role_settings(role: dict) -> dict[str, Any]:
    """役割の Claude Code の設定（--settings で渡す）。代替のモデルは入れない（R-ORC-7）。
    許可の一覧（allow）はプロファイルの役割の allow から書く（#128 S3d。前の版の「起動で渡す」は作られていなかった）。
    推論の設定（--effort）は役割の起動で渡す。ここは文書にある鍵（model・permissions）だけ。"""
    perms: dict[str, Any] = {"deny": DENY_BASH + DENY_LAUNCH_TOOLS + DENY_SKILLS}
    if role.get("allow"):      # 許可の一覧（#128 S3d）。無い役割の生成物は前と同じ（鍵を書かない）
        perms["allow"] = list(role["allow"])
    return {"model": role["model"], "permissions": perms}


def _json_bytes(d: Any) -> bytes:
    return (json.dumps(d, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def plan(cfg: dict, prefix: str, profile_path: str, local_path: str | None, system: bool = False) -> list[Item]:
    """展開する物の一覧。system（本物の計算機への展開）では、役割のホームを計画に入れず（os-users の段の useradd -m）、
    既にあるディレクトリを途中の親として計画に入れない（系の /etc・/var/lib などの権限を扱わない）。"""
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
        # 鍵のディレクトリは root の 0755（誰も鍵のファイルを作れない・消せない）。鍵のファイルは全てデプロイが作る（設計 0.6）
        Item("dir", os.path.join(state, "locks"), 0o755),
        Item("file", os.path.join(state, "locks", "dispatch"), 0o644, b"", "判定の排他"),
        Item("file", os.path.join(state, "locks", "gpu"), 0o644, b"", "GPU の排他"),
        Item("dir", os.path.join(state, "dispatch"), 0o755, note="判定の場所（判定の利用者の所有）"),
    ]
    with open(profile_path, "rb") as f:
        items.append(Item("file", os.path.join(conf, "profile.toml"), 0o644, f.read(), "プロファイルの写し"))
    # ローカルの上書きの写しは、指定が無くても空のファイルを置く（unit はいつも --local を渡す。C・E の判定 PR #40）。
    # 判定・役割の利用者が読むので 0644（秘密は入れない：秘密は <config>/secrets/。E の判定 PR #41）
    local_bytes = b""
    if local_path:
        with open(local_path, "rb") as f:
            local_bytes = f.read()
    items.append(Item("file", os.path.join(conf, "local.toml"), 0o644, local_bytes, "ローカルの上書きの写し（無ければ空）"))
    items.append(Item("file", os.path.join(conf, "project.json"), 0o644, _json_bytes(cfg), "検証済みの設定"))
    for r in sorted(cfg["roles"]):
        role = cfg["roles"][r]
        items += [
            Item("dir", os.path.join(conf, "roles", r), 0o755),
            Item("file", os.path.join(conf, "roles", r, "settings.json"), 0o644, _json_bytes(role_settings(role)),
                 "役割の Claude Code の設定"),
            Item("dir", os.path.join(root, role["workdir"]), 0o700, note="役割の作業の場所"),
            # 役割の利用者のホーム（自動の記憶・会話の履歴の場所）。実際の配置では OS の利用者のホーム
        ]
        if not system:   # 本物の計算機では、役割のホームは os-users の段が作る
            items += [
                Item("dir", os.path.join(prefix, "home", f"arh-{r}"), 0o700, note="役割の記憶の場所の親"),
                Item("dir", os.path.join(prefix, "home", f"arh-{r}", ".claude"), 0o700),
            ]
        items += [
            # 役割ごとの記録の場所は root の 0755（管理者の段だけが書く）。出力は 0700、ジョブは役割の利用者の 0700（設計 0.6）
            Item("dir", os.path.join(state, r), 0o755),
            Item("dir", os.path.join(state, r, "out"), 0o700, note="本体の出力（unit の StandardOutput=append:）"),
            Item("dir", os.path.join(state, r, "jobs"), 0o755, note="ジョブの記録（役割の利用者の所有。判定も読む）"),
            Item("init", os.path.join(state, r, "record.json"), 0o644,
                 _json_bytes({"status": "initial"}), "デプロイの直後の初期の記録（記録が無ければ判定は不明）"),
            Item("file", os.path.join(state, "locks", f"role-{r}"), 0o644, b"", "役割の排他"),
        ]
    # 途中の親も計画に入れて権限を固定する（umask に依らない。E の Minor 1）
    planned = {it.path for it in items}
    parents: list[Item] = []
    for it in list(items):
        p = os.path.dirname(it.path)
        chain = []
        top = prefix.rstrip("/") or "/"
        while p != top and p.startswith(top.rstrip("/") + "/") and p not in planned:
            if system and os.path.isdir(p):
                break       # 既にある系のディレクトリは扱わない
            chain.append(p)
            planned.add(p)
            p = os.path.dirname(p)
        parents += [Item("dir", q, 0o755, note="途中の親") for q in reversed(chain)]
    items = sorted(parents + items, key=lambda it: it.path.count("/"))
    return items


def plan_conflicts(items: list[Item], prefix: str) -> list[str]:
    """計画の中の重複と、役割の場所どうしの包含（E の M1）。書く前に止める。"""
    out = []
    seen: dict[str, Item] = {}
    for it in items:
        n = os.path.normpath(it.path)
        if not n.startswith(prefix.rstrip("/") + "/"):
            out.append(f"{os.path.relpath(n, prefix)}：展開先の外を指す")
        if n in seen:
            out.append(f"{os.path.relpath(n, prefix)}：計画の中で、同じ場所を 2 回作る（役割の場所の重複など）")
        seen[n] = it
    role_dirs = [os.path.normpath(it.path) for it in items if it.note == "役割の作業の場所"]
    for a in role_dirs:
        for b in role_dirs:
            if a != b and a.startswith(b + "/"):
                out.append(f"{os.path.relpath(a, prefix)}：ほかの役割の作業の場所の中にある")
    return sorted(set(out))


# ---------------------------------------------------------------- 4〜6

def link_in_path(prefix: str, path: str) -> str | None:
    """prefix から path までの途中の要素（path 自身を含む）に、シンボリックリンクがあればその相対のパス。"""
    rel = os.path.relpath(path, prefix)
    if rel.startswith(".."):
        return rel
    cur = prefix
    if os.path.islink(cur):
        return "."
    for part in rel.split(os.sep):
        cur = os.path.join(cur, part)
        if os.path.islink(cur):
            return os.path.relpath(cur, prefix)
        if not os.path.exists(cur):
            return None
    return None


def inspect(it: Item, prefix: str | None = None) -> tuple[str, str]:
    if prefix is not None:
        bad = link_in_path(prefix, os.path.dirname(it.path))
        if bad is not None:
            return CONFLICT, f"途中の要素がシンボリックリンク（{bad}。たどらない）"
    try:
        st = os.lstat(it.path)
    except FileNotFoundError:
        if it.kind == "init" and os.path.isdir(os.path.dirname(it.path)) and \
                os.path.exists(os.path.join(os.path.dirname(os.path.dirname(it.path)), DEPLOYED_MARK)):
            # 役割の場所があるのに記録が無い = 失われた。役割の場所が無ければ新しい役割（作る。C の判定 PR #39 の軽微）
            # 展開済みの場所で記録が失われた：作り直さない（設計 8.1：失った記録は不明。C の判定 PR #39）
            return CONFLICT, "前回の実行の記録が失われている（作り直さない。運用者が確かめて role-record init で作る）"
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
    if it.kind == "init":
        # 既にある記録は役割が動いて変わる：中身は問わない（上書きしない）。種類と権限は確かめる（E の判定 PR #39）
        if stat.S_IMODE(st.st_mode) != it.mode:
            return CONFLICT, f"権限が違う（{oct(stat.S_IMODE(st.st_mode))}、期待 {oct(it.mode)}）"
        return SAME, ""
    with open(it.path, "rb") as f:
        data = f.read()
    if data != it.content:
        return CONFLICT, (f"内容が違う（既存 {hashlib.sha256(data).hexdigest()[:12]}、"
                          f"生成 {hashlib.sha256(it.content or b'').hexdigest()[:12]}）")
    if stat.S_IMODE(st.st_mode) != it.mode:
        return CONFLICT, f"権限が違う（{oct(stat.S_IMODE(st.st_mode))}、期待 {oct(it.mode)}）"
    return SAME, ""


def stale_temps(path: str) -> list[str]:
    """強制終了で残った、自分の一時のファイル・空のディレクトリ（作った pid が生きていないもの）。"""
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
        # 一時の名前で作って権限を直してから置く（mkdir と chmod の間で止まっても、目的の名前に半端な物が残らない）
        tmp = f"{it.path}.arh-tmp-{os.getpid()}"
        os.mkdir(tmp, 0o700)
        try:
            os.chmod(tmp, it.mode)
            if os.path.lexists(it.path):
                raise DeployError("apply", [f"{os.path.basename(it.path)}：検査の後に別の物ができた（置き換えない）"])
            os.rename(tmp, it.path)
        finally:
            if os.path.isdir(tmp):
                os.rmdir(tmp)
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
            raise DeployError("apply", [f"{os.path.basename(it.path)}：検査の後に別の物ができた（置き換えない）"]) from None
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass


DONE, FAILED_S, NOT_IMPL, SKIPPED, PARTIAL = "done", "failed", "not-implemented", "skipped", "partial"
PASS_V, FAIL_V, MISSING_V, NOT_RUN_V = "PASS", "FAIL", "MISSING", "NOT RUN"

STAGES = [
    ("preflight", "前提の確認（arh doctor）"),
    ("dependencies", "依存の導入（版を固定）"),
    ("os-users", "役割ごとの OS の利用者（管理者の権限。#20）"),
    ("repositories", "研究のリポジトリの取得と、コミットの作者の設定（R-SEC-8）"),
    ("layout", "作業の場所・記憶の場所・役割の設定の展開"),
    ("auth", "認証の確認（Claude・GitHub）"),
    ("scheduling", "起動の判定の登録（systemd の timer）"),
    ("verification", "動作の確認（R-DEP-9）"),
    ("start", "研究の開始・再開"),
]
VERIFY_ITEMS = [
    ("a-versions", "版の一致・固定（R-DEP-5）"),
    ("b-auth", "認証（Claude・GitHub）"),
    ("c-separation", "権限の分離（役割の利用者・作業の場所・記憶の場所）"),
    ("d-models", "役割ごとのモデルの一致（短い起動で応答のモデルを照合）"),
    ("e-research-tests", "研究のリポジトリの試験（小さい組）"),
    ("f-reproduction", "固定した小さい計算の結果の一致"),
    ("g-permissions", "役割の許可の一覧（許可した命令は通り、許可の外は拒まれる。#128 S3d）"),
]


def verify_items(cfg: dict, checks: list | None, live: dict | None = None,
                 live_why: str = "流していない") -> list[dict[str, str]]:
    """R-DEP-9 の (a)〜(f)。checks は preflight の doctor の結果（None = 実行していない）。
    live は (d)(e)(f) の結果（arh.verify.run_def。None = 流していない：live_why の理由で NOT RUN）。"""
    out = []
    by = {c.name: c for c in checks} if checks is not None else None
    for key, title in VERIFY_ITEMS:
        res, detail = NOT_RUN_V, "未実装"
        if key in ("c-separation", "d-models", "e-research-tests", "f-reproduction", "g-permissions"):
            res, detail = (live[key] if live is not None and key in live else (NOT_RUN_V, live_why))
        if key == "a-versions":
            if by is None:
                res, detail = NOT_RUN_V, "前提の確認を実行していない"
            else:
                exc = cfg["dependencies"].get("pin_exceptions", {})
                left = [u for u in _config.unpinned(cfg) if u not in exc]
                cv = by.get("claude:version")
                if cv is None:
                    res, detail = MISSING_V, "Claude Code の版の検査の結果が無い"
                elif left or cv.result != _doctor.PASS:
                    res = FAIL_V
                    detail = "未固定：" + "、".join(left) if left else f"Claude Code の版：{cv.detail}"
                else:
                    res, detail = PASS_V, "全て固定" + (f"（例外 {len(exc)} 件）" if exc else "")
        elif key == "b-auth":
            # 役割・判定の利用者ごとに、その利用者の認証で見る（#128 の案 A、F の条件 3）。root の doctor の認証は使わない
            res, detail = (live[key] if live is not None and key in live else (NOT_RUN_V, live_why))
        out.append({"item": key, "title": title, "result": res, "detail": detail})
    return out


def _role_home(user: str) -> str | None:
    import pwd
    try:
        return pwd.getpwnam(user).pw_dir
    except KeyError:
        return None


def separation_result(arep: dict, cfg: dict, home_fn=None, probes: list | None = None) -> tuple[str, str]:
    """(c) 権限の分離（#128）：管理者の段の dry-run の報告で、os-users（利用者がいる・uid 0 でない・管理者の群にいない）と
    ownership（状態・作業の場所・記憶の場所などが設計の所有・権限）の 2 段が、問題 0・必要な操作 0 なら設計どおり。
    加えて、役割の ~/.claude があれば、リンクでなく、その役割の利用者の所有（記憶の場所を共有しない）。"""
    home_fn = home_fn or _role_home
    by = {st.get("stage"): st for st in arep.get("stages", [])}
    bad = []
    for k in ("os-users", "ownership"):
        st = by.get(k)
        if st is None or st.get("status") == "failed":
            bad.append(f"{k}：確かめられない（" + "；".join((st or {}).get("problems") or ["段が無い"]) + "）")
        elif st.get("problems") or st.get("actions"):
            bad.append(f"{k}：設計と違う（問題 {len(st.get('problems') or [])}、要る操作 {len(st.get('actions') or [])}）")
    import pwd
    for r in sorted(cfg["roles"]):
        user = f"arh-{r}"
        h = home_fn(user)
        if not h:
            bad.append(f"{user}：ホームが無い")
            continue
        p = os.path.join(h, ".claude")
        try:
            st_ = os.lstat(p)
        except FileNotFoundError:
            continue
        try:
            uid = pwd.getpwnam(user).pw_uid
        except KeyError:
            uid = None
        if stat.S_ISLNK(st_.st_mode) or not stat.S_ISDIR(st_.st_mode) or st_.st_uid != uid or st_.st_mode & 0o077:
            bad.append(f"{user}：記憶の場所（~/.claude）がリンク・ディレクトリでない・本人の所有でない・0700 でない")
            continue
        cred = os.path.join(p, ".credentials.json")       # ログインの実体（あれば）：本人の所有・0600。中身は読まない（C）
        try:
            sc = os.lstat(cred)
            if stat.S_ISLNK(sc.st_mode) or not stat.S_ISREG(sc.st_mode) or sc.st_uid != uid or stat.S_IMODE(sc.st_mode) != 0o600:
                bad.append(f"{user}：ログインのファイルがリンク・本人の所有でない・0600 でない")
        except FileNotFoundError:
            pass
    if probes is None:
        bad.append("役割の権限での探りを流していない")
    else:
        bad += probes                                      # 役割の利用者の権限での読み書きの探り（C：自己照合にしない）
    if bad:
        return FAIL_V, "；".join(bad)
    return PASS_V, f"利用者と所有が設計どおり（役割 {len(cfg['roles'])} つ、記憶の場所は役割ごと）"


def _mkdirs(p: str) -> None:
    os.makedirs(p, 0o755)


def _touch(p: str) -> None:
    with open(p, "w"):
        pass


def _run_repos(cfg: dict, root: str, dry: bool, locks_dir: str) -> list[dict]:
    """repositories・dependencies の段（役割の利用者で、役割の鍵を持って）。試験は全体で差し替える（本物の git・pip に届かせない）。"""
    from . import repos as _repos
    from . import verify as _verify
    runner = _verify.Runner(locks=locks_dir)
    tool = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = [_repos.stage_repositories(cfg, root, runner, dry, tool)]
    if out[0]["status"] != "failed":
        out.append(_repos.stage_dependencies(cfg, root, runner, dry))
    return out


def _repos_stage(report: dict, stage: Callable, reps: list[dict]) -> None:
    report["repos"] = reps
    for r in reps:
        st = r["stage"]
        if r["status"] == "failed":
            stage(st, FAILED_S, "；".join(r["problems"]))
        elif r["status"] == "planned":
            stage(st, SKIPPED, f"dry-run：計画 {len(r['actions'])} 件")
        elif r["status"] == "partial":
            # 導入しなかった runtime がある：開始の条件を満たさない（_finish の ready_to_start で数える）
            stage(st, PARTIAL, f"導入しなかった {len(r['not_installed'])}（固定の一覧が無い。開始の条件を満たさない）")
        else:
            extra = f"、導入しなかった {len(r['not_installed'])}" if r.get("not_installed") else ""
            stage(st, DONE, f"操作 {len(r['actions'])}、同じ {r['same']}{extra}")


def _run_def(cfg: dict, config_dir: str, locks_dir: str | None = None) -> dict:
    """動作の確認の (d)(e)(f)（役割の利用者で、役割の鍵を持って動かす）。試験は全体で差し替える（本物の命令に届かせない）。"""
    from . import verify as _verify
    return _verify.run_def(cfg, config_dir, locks_dir)


def _run_admin(cfg: dict, dry_run: bool, system_root: str, **kw) -> dict[str, Any]:
    """管理者の段（arh deploy-admin と同じ 5 段）。試験は全体で差し替える（本物の命令に届かせない）。"""
    from . import admin as _admin
    return _admin.run_admin(cfg, dry_run=dry_run, sysx=_admin.Sys(root=system_root), **kw)


def _admin_problems(rep: dict) -> list[str]:
    out = [f"{st['stage']}：{p}" for st in rep.get("stages", []) for p in st.get("problems", [])]
    return out or list(rep.get("problems") or ["管理者の段が止まった"])


def _deploy_once(profile_path: str, local_path: str | None, prefix: str | None, dry_run: bool = False,
           claude_home: str = "~/.claude", home: str = "~", run_doctor: bool = True,
           doctor_fn: Callable[..., list] | None = None,
           create_fn: Callable[[Item], None] | None = None, network: bool = True,
           system: bool = False, apply: bool = False, system_root: str = "/",
           homes_fn: Callable[[], list[str]] | None = None,
           admin_fn: Callable[..., dict] | None = None, admin_kw: dict | None = None,
           home_fn: Callable[[str], str | None] | None = None,
           enable_timer: bool = False, report_box: dict | None = None,
           verify_fn: Callable[..., dict] | None = None,
           repos_fn: Callable[..., list] | None = None) -> dict[str, Any]:
    """単一の入口の中身（deploy が包む）。段の失敗は DeployError（何も書かずに止まる段は、書く前に止まる）。
    返す報告の decision が「研究を開始しない」なら、呼び出し側は終了の状態 3 にする。
    system では、展開 → 管理者の段（deploy-admin の 5 段）→ 動作の確認（R-DEP-9）→ 開始の条件 の順に 1 回で行う
    （R-DEP-10 の 1 つの入口。F の判断、PR #55・#37）。前の段が成功した同じ実行の中でだけ、次の段に進む。"""
    create_fn = create_fn or _create     # 呼ぶときに引く（試験は全体で差し替えて、一時の場所の外に書かせない）
    admin_fn = admin_fn or _run_admin    # 同じく呼ぶときに引く
    verify_fn = verify_fn or _run_def
    repos_fn = repos_fn or _run_repos
    admin_kw = dict(admin_kw or {})
    if enable_timer and not system:
        raise DeployError("system", ["--enable-timer は --system と一緒だけ"])
    if system:
        # 本物の計算機への展開（R-DEP-10）：既定は dry-run と同じ表示だけ。変更は --apply の明示だけ（F の条件 #37）
        prefix = system_root
        dry_run = dry_run or not apply
        if apply and system_root == "/" and os.geteuid() != 0:
            raise DeployError("system", ["本物の計算機への展開は root で動かす"])
    report: dict[str, Any] = {"prefix": "<SYSTEM>" if system else "<PREFIX>", "dry_run": dry_run, "steps": [],
                              "stages": [{"stage": k, "title": t, "status": NOT_IMPL, "detail": "未実装"}
                                         for k, t in STAGES]}
    if report_box is not None:
        report_box["report"] = report        # 途中で失敗したときに、包む側が timer の停止を報告に足す

    def stage(key, status, detail):
        st = next(x for x in report["stages"] if x["stage"] == key)
        st["status"], st["detail"] = status, detail

    def step(name, ok, detail):
        report["steps"].append({"step": name, "ok": ok, "detail": detail})

    # preflight
    checks = None
    if system and apply and not dry_run:              # 印は本当に変える実行だけ（C の判定 PR #96 の重要 1）
        _progress.mark("preflight", "start")
    if run_doctor:
        checks = (doctor_fn or _doctor.run_all)(profile_path, local_path, claude_home=claude_home, network=network)
        bad = [f"{c.name}：{c.detail}" for c in checks if c.result in (_doctor.FAIL, _doctor.UNKNOWN)]
        step("preflight", not bad, bad or "FAIL・UNKNOWN なし")
        if bad:
            stage("preflight", FAILED_S, "FAIL・UNKNOWN がある")
            raise DeployError("preflight", bad)
        stage("preflight", DONE, f"検査 {len(checks)} 件。FAIL・UNKNOWN なし")
    else:
        stage("preflight", SKIPPED, "省いた（試験用の指定）")
    cfg = _config.load(profile_path, local_path)
    # 2 prefix（system では、計画の物が利用者のホーム・~/.claude・生きている作業の場所に触れないこと）
    if system:
        import pwd as _pwd
        items = plan(cfg, prefix, profile_path, local_path, system=True)
        homes = (homes_fn or (lambda: [pw.pw_dir for pw in _pwd.getpwall()]))()
        probs = system_overlaps(items, prefix, claude_home, homes)
        step("prefix", not probs, probs or "利用者のホーム・~/.claude・生きている作業の場所に触れない")
        if probs:
            raise DeployError("prefix", probs)
    else:
        probs = check_prefix(prefix, claude_home, home)
        step("prefix", not probs, probs or "既存の作業の場所と重ならない")
        if probs:
            raise DeployError("prefix", probs)
        items = plan(cfg, prefix, profile_path, local_path)
    # 3 plan・4 inspect
    rel = lambda p: os.path.relpath(p, prefix)  # noqa: E731（報告は展開先からの相対のパス）
    pc = plan_conflicts(items, prefix)
    if pc:
        step("plan", False, pc)
        raise DeployError("plan", pc)
    states = [(it, *inspect(it, prefix)) for it in items]
    conflicts = [f"{rel(it.path)}：{why}" for it, s, why in states if s == CONFLICT]
    todo = [it for it, s, _ in states if s == CREATE]
    step("inspect", not conflicts, conflicts or f"作る {len(todo)}、同じ {len(items) - len(todo)}")
    report["plan"] = [{"path": rel(it.path), "kind": it.kind, "mode": oct(it.mode), "state": s}
                      for it, s, _ in states]
    if conflicts:
        raise DeployError("inspect", conflicts)
    if dry_run:
        stage("layout", SKIPPED, "dry-run（検査と計画だけ）")
        if system:
            if todo:
                # 展開がまだ無いと、管理者の段の計画（所有・権限・信頼）は正しく出せない：展開の後に計画する
                for k in ("os-users", "scheduling"):
                    stage(k, SKIPPED, "dry-run：展開がまだ無いので、管理者の段は展開の後に計画する")
                report["admin"] = {"dry_run": True, "skipped": "展開の後に計画する（作る物が残っている）"}
            else:
                _admin_stage(report, stage, admin_fn(cfg, True, system_root, **admin_kw), dry=True)
                _repos_stage(report, stage, repos_fn(cfg, system_root, True,
                                                     os.path.join(under(prefix, cfg["deploy"]["state"]), "locks")))
        return _finish(report, cfg, checks, dry_run=True, live_why="dry-run では流さない")
    # 5 apply（親から順に。plan の順は親が先）
    if not os.path.isdir(prefix):
        _mkdirs(prefix)
    removed = 0
    for it in items:
        for t in stale_temps(it.path):
            if os.path.isdir(t) and not os.path.islink(t):
                os.rmdir(t)  # 空でなければ失敗して止まる（中身のある物は消さない）
            else:
                os.unlink(t)
            removed += 1
    for it in todo:
        parent = os.path.dirname(it.path)
        bad = link_in_path(prefix, parent)
        if bad is not None:
            raise DeployError("apply", [f"{rel(parent)}：途中の要素がシンボリックリンク（{bad}）"])
        if not os.path.isdir(parent):
            _mkdirs(parent)
        try:
            create_fn(it)
        except FileExistsError:
            raise DeployError("apply", [f"{rel(it.path)}：検査の後に別の物ができた（置き換えない）"]) from None
        except DeployError as e:
            raise DeployError("apply", [f"{rel(it.path)}：検査の後に別の物ができた（置き換えない）"]) from None
        except OSError as e:   # ディスクの枯渇など：報告に絶対パスを出さない（E の Minor 2）
            import errno as _errno
            raise DeployError("apply", [f"{rel(it.path)}：書き込みの失敗（{_errno.errorcode.get(e.errno, 'OSError')}）"]) from None
    step("apply", True, f"作った {len(todo)}" + (f"、残っていた一時のファイルを {removed} 個消した" if removed else ""))
    # 6 verify
    after = [f"{rel(it.path)}：{s} {why}" for it in items for s, why in [inspect(it, prefix)] if s != SAME]
    step("verify", not after, after or "全て一致")
    if after:
        stage("layout", FAILED_S, "展開の後の検査が一致しない")
        raise DeployError("verify", after)
    mark = os.path.join(under(prefix, cfg["deploy"]["state"]), DEPLOYED_MARK)
    if not os.path.exists(mark):   # 最後まで終わったときだけ（途中で止まった後の再実行は、記録の無さを衝突にしない）
        _touch(mark)
    stage("layout", DONE, f"作った {len(todo)}、同じ {len(items) - len(todo)}")
    if system:
        # 管理者の段：展開が成功したこの実行の中でだけ呼ぶ。timer は、ここでは有効にしない（開始の条件の後）
        _progress.mark("admin", "start")
        arep = admin_fn(cfg, False, system_root, **{**admin_kw, "enable_timer": False})
        _admin_stage(report, stage, arep, dry=False)
        if not arep.get("ok"):
            raise DeployError("admin", _admin_problems(arep), report)
        # 研究のリポジトリの取得と依存の導入（G-14、#61）：管理者の段（役割の利用者・作業の場所の所有）の後
        locks = os.path.join(under(prefix, cfg["deploy"]["state"]), "locks")
        _progress.mark("repositories", "start")
        rreps = repos_fn(cfg, system_root, False, locks)
        _repos_stage(report, stage, rreps)
        bad = [r for r in rreps if r["status"] == "failed"]
        if bad:
            raise DeployError(bad[0]["stage"], bad[0]["problems"], report)
        # 動作の確認の (d)(e)(f)：管理者の段（役割の利用者・作業の場所・unit）の後に 1 回だけ（G-8、#57）
        _progress.mark("verification", "start")
        live = dict(verify_fn(cfg, under(prefix, cfg["deploy"]["config"]),
                              os.path.join(under(prefix, cfg["deploy"]["state"]), "locks")))
        # (c) 権限の分離（#128）：管理者の段を当てた後に、同じ段を書かない形（dry-run）で流し直し、利用者と所有が設計どおりか
        live["c-separation"] = separation_result(admin_fn(cfg, True, system_root, **{**admin_kw, "enable_timer": False}),
                                                 cfg, home_fn, probes=live.pop("c-probes", None))
        out = _finish(report, cfg, checks, live=live)
    else:
        out = _finish(report, cfg, checks, live_why="--prefix の展開では流さない（--system の 1 つの入口で流す）")
        st = next(x for x in out["stages"] if x["stage"] == "start")
        st["status"], st["detail"] = SKIPPED, "--prefix の展開では研究を開始しない"
    if system and enable_timer:
        # 開始の条件（R-DEP-6）：動作の確認が全て PASS で、未実装の段が無いときだけ、timer を有効にする
        if out["ready_to_start"]:
            start = next(x for x in out["stages"] if x["stage"] == "start")
            arep = admin_fn(cfg, False, system_root, **{**admin_kw, "enable_timer": True})
            out["timer_enabled"] = bool(arep.get("ok"))
            if not arep.get("ok"):
                start["status"], start["detail"] = FAILED_S, "判定の timer を有効にする管理者の段が失敗した"
                raise DeployError("admin", _admin_problems(arep), report)
            # 状態は、有効にした呼び出しの後の物を使う（1 回目の報告の disabled を出さない。C の判定 PR #63 の重要 2）
            sch = next((st for st in arep.get("stages", []) if st["stage"] == "scheduling"), None)
            out["timer_state"] = sch.get("timer") if sch else None
            out["timer_active"] = sch.get("timer_active") if sch else None
            # 開始の段（#128）：有効にした後に読み直した状態が enabled・active のときだけ開始とする。違えば開始の段の
            # 失敗として上げる（包み〔_deploy_guarded〕が、失敗の道で timer を止めて報告に入れる：R-DEP-6 の安全の側）
            if out["timer_state"] == "enabled" and out["timer_active"] == "active":
                start["status"] = DONE
                start["detail"] = "判定の timer を有効にした（enabled・active）。以後の判定は timer が起こす"
                out["research_started"] = True
                out["decision"] = "研究を開始した（動作の確認が全て PASS の上で、判定の timer を有効にした）"
            else:
                start["status"] = FAILED_S
                start["detail"] = (f"有効にした後の timer の状態が enabled・active でない"
                                   f"（{out['timer_state']}・{out['timer_active']}）")
                out["timer_enabled"] = False
                raise DeployError("start", [start["detail"]], report)
        else:
            out["timer_enabled"] = False
            out["timer_refused"] = "動作の確認が全て PASS でない、または未実装の段がある（R-DEP-6）：timer を有効にしない"
    return out


def _stop_timer(system_root: str) -> dict[str, Any]:
    """判定の timer だけを止める（arh.admin.stop_timer）。試験は全体で差し替える（本物の systemctl に届かせない）。"""
    from . import admin as _admin
    return _admin.stop_timer(_admin.Sys(root=system_root))


TIMER_DISABLED = "動作の確認が全て PASS でない・展開が失敗で終わったので、判定の timer を止めて無効にした（R-DEP-6）"


def _shielded(fn, *a):
    """SIGINT・SIGTERM・SIGHUP を受け流しながら fn を呼ぶ（主の流れの中だけ。ほかでは普通に呼ぶ）。"""
    import signal as _signal
    import threading as _threading
    if _threading.current_thread() is not _threading.main_thread():
        return fn(*a)
    sigs = (_signal.SIGINT, _signal.SIGTERM, _signal.SIGHUP)
    old = [_signal.signal(sg, _signal.SIG_IGN) for sg in sigs]
    try:
        return fn(*a)
    finally:
        for sg, h in zip(sigs, old):
            _signal.signal(sg, h)


DISPATCH_WAIT = 300.0      # 動いている判定の 1 回の終わりを待つ上限（秒）
AFTER_PRE = "（判定の timer は始める前に止めて無効にした。ほかは変えていない）"   # 鍵は停止の後に取る（C の判定 PR #78）


def _hold_dispatch_lock(root: str, profile_path: str, local_path: str | None) -> int | None:
    """判定の鍵（<state>/locks/dispatch）を取って fd を返す。鍵のファイルがまだ無い（初めての展開）なら None。
    上限まで待っても取れなければ、何も変えずに失敗にする。"""
    import fcntl as _fcntl
    import time as _time
    try:
        cfg = _config.load(profile_path, local_path)
    except (_config.ConfigError, OSError):
        return None                       # 設定の誤りは後の段で報告する
    path = os.path.join(under(root, cfg["deploy"]["state"]), "locks", "dispatch")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except (FileNotFoundError, NotADirectoryError):
        return None                       # まだ無い（初めての展開）か、上の階層が衝突（展開の検査が報告する）
    except OSError:
        raise DeployError("dispatch", ["判定の鍵を開けない（リンクなど）" + AFTER_PRE]) from None
    end = _time.monotonic() + DISPATCH_WAIT
    while True:
        try:
            _fcntl.flock(fd, _fcntl.LOCK_EX | _fcntl.LOCK_NB)
            return fd
        except BlockingIOError:
            if _time.monotonic() >= end:
                os.close(fd)
                raise DeployError("dispatch", ["動いている判定の 1 回が上限の時間までに終わらない" + AFTER_PRE]) from None
            _time.sleep(0.5)


TIMER_PRE = "展開を始める前に判定の timer を止めて無効にした（流し直しの間に判定が役割を起こさないため。#70）"


def deploy(profile_path: str, local_path: str | None, prefix: str | None, *args,
           timer_stop_fn: Callable[[str], dict] | None = None, **kw) -> dict[str, Any]:
    """単一の入口。`--system --apply` では：
    1. **展開を始める前に、判定の timer を止めて無効にする**（流し直しの間に判定が役割を起こさない。途中で SIGKILL されても
       止まったまま。#70 の 1・2）。止められたと確かめられなければ、何も変えずに失敗にする。
    2. **どの段で失敗しても**（preflight・展開の検査・書き込み・管理者の段・動作の確認・想定外の誤り）、**中断
       （Ctrl-C・SIGTERM）されても**、timer を止めて無効にし報告する（R-DEP-6 の安全側。F の判断 PR #63、#70 の 1）。
    3. 確認が全て PASS でなく開始の条件を満たさずに終わっても止める。有効に戻すのは、確認が全て PASS で `--enable-timer`
       の明示があるときだけ（流し直すと、明示が無ければ timer は止まったまま）。
    止められたと確かめられなければ、そのことを報告して終了を失敗にする。dry-run・--prefix・root でない場合の拒否では止めない。
    **限界**：SIGKILL そのものは受けられない（1 のとおり、始める前に止めてあるので、timer は止まったまま残る）。"""
    live = kw.get("system") and kw.get("apply") and not (args[0] if args else kw.get("dry_run", False))
    stop = timer_stop_fn or _stop_timer
    root = kw.get("system_root", "/")
    box: dict = {}
    pre = None
    lock_fd = None
    if live and (root != "/" or os.geteuid() == 0):
        pre = stop(root)
        if not pre["ok"]:
            raise DeployError("timer", ["展開を始める前に判定の timer を止められたと確かめられない（何も変えていない）",
                                        pre["detail"]], {"timer": pre})
        # 動いている判定の 1 回（arh-dispatch.service）の終わりを待ち、展開の間は判定の鍵を持つ（判定は鍵が取れなければ
        # 「ほかの判定が動いている」で拒む）。timer を止めても、動いている 1 回は止まらない（C・E の判定 PR #74）
        # 鍵の待ちで失敗・中断しても、始める前の停止の結果を報告に入れる（timer は止まったまま。C の重要・E の Minor 1、PR #78）
        try:
            lock_fd = _hold_dispatch_lock(root, profile_path, local_path)
        except DeployError as e:
            e.report = {"timer": pre, "timer_pre": pre}
            raise
        except BaseException as e:
            e.arh_timer = pre
            raise
    try:
        return _deploy_guarded(profile_path, local_path, prefix, args, kw, live, stop, root, box, pre)
    finally:
        if lock_fd is not None:
            os.close(lock_fd)


def _deploy_guarded(profile_path, local_path, prefix, args, kw, live, stop, root, box, pre):
    try:
        out = _deploy_once(profile_path, local_path, prefix, *args, report_box=box, **kw)
    except BaseException as e:      # 中断（KeyboardInterrupt・SIGTERM で上げる SystemExit）も含む
        if not live or (isinstance(e, DeployError) and e.step == "system"):
            raise                     # 何も始めていない（root でない・引数の誤り）：止めない
        info = _shielded(stop, root)  # 停止の最中のもう一度の中断で、停止そのものを止めない（E の判定 PR #74 の Minor 1）
        part = box.get("report") or {}
        part["timer"] = info
        if pre is not None:
            part["timer_pre"] = pre
        if isinstance(e, DeployError):
            if e.report is None:
                e.report = part
            else:
                e.report["timer"] = info
            if not info["ok"]:
                e.problems = list(e.problems) + [info["detail"]]
            raise
        if isinstance(e, (_config.ConfigError, OSError, AssertionError, KeyboardInterrupt, SystemExit)):
            e.arh_timer = info        # 呼び出し側（CLI）が報告に足す（AssertionError は試験の網、中断は形を変えずに上げる）
            raise
        raise DeployError("exception", [f"想定外の誤り（{type(e).__name__}）"]
                          + ([] if info["ok"] else [info["detail"]]), part) from e
    if pre is not None:
        out["timer_pre"] = pre
        out["timer_pre_detail"] = TIMER_PRE
    if live and not out["ready_to_start"]:
        info = stop(root)
        out["timer"] = info
        out["timer_state"] = info["state"]
        if not info["ok"]:
            raise DeployError("timer", [info["detail"]], out)
        out["timer_disabled"] = TIMER_DISABLED
    return out


def _admin_stage(report: dict, stage: Callable, arep: dict, dry: bool) -> None:
    """管理者の段の報告を、入口の報告に入れる（os-users と scheduling の段の状態、全体は report["admin"]）。"""
    report["admin"] = arep
    by = {st["stage"]: st for st in arep.get("stages", [])}
    for k in ("os-users", "scheduling"):
        st = by.get(k)
        if st is None:
            stage(k, FAILED_S if not arep.get("ok") else NOT_IMPL, "管理者の段がこの段の前で止まった")
        elif st["status"] == "failed":
            stage(k, FAILED_S, "；".join(st.get("problems") or ["止まった"]))
        elif dry:
            stage(k, SKIPPED, f"dry-run：計画 {len(st.get('actions') or [])} 件")
        else:
            stage(k, DONE, f"操作 {len(st.get('actions') or [])} 件" + (f"、timer {st['timer']}" if st.get("timer") else ""))


def _finish(report: dict, cfg: dict, checks: list | None, dry_run: bool = False, live: dict | None = None,
            live_why: str = "流していない") -> dict:
    v = verify_items(cfg, checks, live, live_why)
    report["verification"] = v
    auth = next(x for x in v if x["item"] == "b-auth")
    st = next(x for x in report["stages"] if x["stage"] == "auth")
    st["status"], st["detail"] = (DONE if auth["result"] == PASS_V else
                                  SKIPPED if auth["result"] == NOT_RUN_V else FAILED_S), auth["detail"]
    vs = next(x for x in report["stages"] if x["stage"] == "verification")
    all_pass = all(x["result"] == PASS_V for x in v)
    vs["status"] = DONE if all_pass else FAILED_S
    vs["detail"] = "全て PASS" if all_pass else "PASS でない項目：" + "、".join(
        f"{x['item']}={x['result']}" for x in v if x["result"] != PASS_V)
    # 開始の段（研究の開始・再開。#128）：開始の条件（R-DEP-6）を、開始の段より前の全ての段で見る。開始の段そのものは
    # 条件の結果なので数えない。ここでは「開始しない」まで決め、開始（timer の有効化と読み直し）は deploy が行う
    before = [x for x in report["stages"] if x["stage"] != "start"]
    report["not_implemented"] = [x["stage"] for x in before if x["status"] == NOT_IMPL]
    report["partial"] = [x["stage"] for x in before if x["status"] == PARTIAL]
    report["ready_to_start"] = all_pass and not dry_run and not report["not_implemented"] and not report["partial"]
    report["research_started"] = False
    start = next(x for x in report["stages"] if x["stage"] == "start")
    if dry_run:
        start["status"], start["detail"] = SKIPPED, "dry-run では開始しない"
    elif report["ready_to_start"]:
        start["status"], start["detail"] = SKIPPED, "開始の条件を満たす。--enable-timer の明示が無ければ開始しない（U-T）"
    else:
        why = "動作の確認が全て PASS でない" if not all_pass else \
            "未実装・一部だけの段がある（" + "、".join(report["not_implemented"] + report["partial"]) + "）"
        start["status"], start["detail"] = SKIPPED, f"開始しない（R-DEP-6：{why}）"
    report["decision"] = ("開始の条件を満たす（動作の確認が全て PASS、未実装の段なし）" if report["ready_to_start"]
                          else "研究を開始しない（R-DEP-6：" + ("動作の確認が全て PASS でない" if not all_pass else
                                                                "未実装・一部だけの段がある") + "）")
    return report
