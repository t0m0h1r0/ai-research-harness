"""宣言的な設定（TOML）の読み込みと検証。#6、R-CFG-1〜5

- 形式は TOML（標準ライブラリ tomllib。追加の依存なし。R-CFG-2）。
- プロファイル（public。一般化した値）に、ホストのローカルの上書き（リポジトリの外。.gitignore）を重ねる。
- 未知の項目・必須の欠け・型の誤り・モデルの別名・代替のモデル・秘密らしい値は誤り（R-CFG-3、5）。
- 体制の正本はプロファイルのディレクトリに 1 つ（R-CFG-6）。project.toml に書くのは機械が読む値だけで、責務の文章は roles/<ID>.md。
"""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass
from typing import Any

SCHEMA_VERSION = 1

# 完全なモデルの ID（例 claude-opus-5-5、claude-sonnet-5-5-20261001）。別名は不可。
MODEL_ID = re.compile(r"^claude-[a-z]+-\d+(-\d+)*$")
MODEL_ALIASES = {"opus", "sonnet", "haiku", "fable", "default", "best", "opusplan"}
EFFORTS = {"low", "medium", "high", "xhigh", "max"}
DURATION = re.compile(r"^\d+(s|min|h|d)$")
ROLE_KEY = re.compile(r"^[a-z]$")
LABEL = re.compile(r"^[A-Za-z0-9:._/-]+$")
WAKE_EVENTS = {"queue", "job_done", "resume_after_limit", "heartbeat", "manual"}
AUDIT_TRIGGERS = {"phase_transition", "adoption", "candidate_limit", "p0_stalled", "daily_dashboard"}
QUEUE_KINDS = {"issue", "pr"}

# 公開してはならない値の型（R-SEC-7）。設定のどの文字列にも現れてはならない。
LEAK_PATTERNS = [
    (re.compile(r"(ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}"), "GitHub のトークン"),
    (re.compile(r"github_pat_[A-Za-z0-9_]{20,}"), "GitHub のトークン"),
    (re.compile(r"sk-ant-[A-Za-z0-9_-]{10,}"), "Anthropic の鍵"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "秘密鍵"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "メールアドレス"),
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), "IP アドレス"),
    (re.compile(r"session_[0-9A-Za-z]{16,}"), "セッションの ID"),
    (re.compile(r"trig_[0-9A-Za-z]{16,}"), "定期の起動の ID"),
    (re.compile(r"env_[0-9A-Za-z]{16,}"), "環境の ID"),
    (re.compile(r"(?<![A-Za-z0-9.])/(root|home/[^/\s]+)(?![A-Za-z0-9])"), "利用者のホームの絶対パス"),
]


class ConfigError(ValueError):
    def __init__(self, errors: list[str]):
        super().__init__("\n".join(errors))
        self.errors = errors


# ---------------------------------------------------------------- 小さいスキーマ

@dataclass(frozen=True)
class F:
    """項目の定義。type は Python の型か、検査の関数。"""
    type: Any
    required: bool = False
    check: Any = None  # (値) -> 誤りの文 か None


def _str(pattern: re.Pattern | None = None, what: str = ""):
    def c(v):
        if pattern is not None and not pattern.search(v):
            return f"形が違う（{what}）: {v!r}"
        return None
    return c


def _enum(values: set[str]):
    return lambda v: None if v in values else f"{sorted(values)} のどれか: {v!r}"


def _model(v: str):
    if v.lower() in MODEL_ALIASES or "[" in v:
        return f"別名・修飾つきのモデルは使えない（完全な ID を書く）: {v!r}"
    if not MODEL_ID.match(v):
        return f"完全なモデルの ID の形でない: {v!r}"
    return None


def _list_of(item_type, check=None):
    def c(v):
        for i, x in enumerate(v):
            if not isinstance(x, item_type):
                return f"[{i}] の型が {item_type.__name__} でない"
            if check:
                e = check(x)
                if e:
                    return f"[{i}] {e}"
        return None
    return c


QUEUE_RULE = {
    "repo": F(str, True),
    "kind": F(list, False, _list_of(str, _enum(QUEUE_KINDS))),
    "labels_all": F(list, True, _list_of(str, _str(LABEL, "ラベル"))),
}

ALLOW_RULE = re.compile(r"^Bash\([a-z][a-z0-9-]*(?: [a-z][a-z0-9-]*)+:\*\)\Z")   # 2 語以上の頭の規則だけ
PLAIN_CMD = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._/:=,-]*\Z")     # (g) の命令：シェルの記号（;&|$`<>"'改行）を含まない
ROLE = {
    "title": F(str, True),
    "model": F(str, True, _model),
    "effort": F(str, True, _enum(EFFORTS)),
    "fallback": F(str, True, _enum({"none"})),        # 代替のモデルは使わない（R-ORC-7）
    "workdir": F(str, True, _str(re.compile(r"^[a-z0-9][a-z0-9_-]{0,30}$"), "単一の名前（英小文字・数字・_・-）")),
    "memory": F(str, True, _enum({"per-role"})),       # 記憶は役割ごと（R-SEC-2）
    "runtime": F(str, True),                           # 使う実行の環境の名前（[runtimes] のキー）
    "write": F(list, True, _list_of(str)),
    "queue": F(list, True),                            # QUEUE_RULE の一覧
    "wake": F(list, True, _list_of(str, _enum(WAKE_EVENTS))),
    "heartbeat": F(str, False, _str(DURATION, "期間 例 1h")),
    "priority": F(int, True),
    "gpu": F(bool, False),
    "session_name": F(str, False),                     # 現行の環境のセッションの名前（ローカルの上書きで。#4 の対応づけ）
    # 役割の今の段の追加の指示（K4-1 の影：「GitHub に書かない・判定の語を含めない」など。harness #20）。起動の文の最後に付く
    "prompt_note": F(str, False, lambda v: None if v.strip() and len(v) <= 1000 else "空でなく 1000 字まで"),
    # 役割の設定の permissions.allow（#128 S3d：dontAsk では、許可に無い gh などは全て拒まれる）。形は Bash の命令の頭の
    # 規則だけ（`Bash(gh issue view:*)`）。シェルの記号は受けない。複合の命令（&&・;・|・$()・>）は、頭が当たっても
    # Claude Code が拒む（2.1.332 の実機で確かめた）。書き込みの最後の境界は、役割のトークンの権限（細かい権限）
    "allow": F(list, False, _list_of(str, _str(ALLOW_RULE, "Bash(<語> <語>…:*)"))),
}

# 受け持ち（#294 の【11】）。運用の道具（tools/ops/roles.py）は、役割の文字を決め打ちせず、ここから読む
DUTIES = {"direct", "user", "merge", "tools", "compute", "theory", "review_math", "review_quality"}
WEIGHTS = ("重・定理", "重・測り", "中", "軽")       # 判定の重さ（重は 2 つに分ける：定理が、測りの行の組で通らないように）
_duties = _list_of(str, _enum(DUTIES))
_count = lambda v: None if not isinstance(v, bool) and v >= 0 else "0 以上の数"
ROLE["former"] = F(list, False, _list_of(str, _str(ROLE_KEY, "役割の 1 字")))   # 前の役（[former.roles] のキー）
ROLE["duties"] = F(list, False, _duties)
ROLE["subagents"] = F(dict, False, lambda v: None if set(v) <= {"opus", "sonnet", "fable"} and all(
    isinstance(x, int) and _count(x) is None for x in v.values()) else "opus・sonnet・fable の 0 以上の数")   # 同時の副の数

RUNTIME = {
    "kind": F(str, True, _enum({"venv", "none"})),
    "requirements": F(str, False),                     # 版を固定した依存の一覧（研究のリポジトリの中のパス）
    "extras": F(list, False, _list_of(str)),
}

SHA256 = re.compile(r"^[0-9a-f]{64}$")
NOREPLY_EMAIL = re.compile(r"^\d+\+[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})@users\.noreply\.github\.com$")
# 動作の確認（R-DEP-9）の (d)(e)(f) の設定（G-8、#57）。秘密・識別の値を入れない
VERIFICATION = {
    "models": {                                        # (d) 役割ごとのモデルの一致
        "prompt": F(str, True),
        "timeout": F(str, True, _str(DURATION, "期間")),
        "roles": F(list, False, _list_of(str)),         # 照らす役割。省略・空は NOT RUN（既定で全ての役割を起こさない）
    },
    "research_tests": {                                # (e) 研究のリポジトリの試験（小さい組）
        "repo": F(str, True),
        "role": F(str, True),                           # どの役割の利用者・実行の環境で流すか（R-SEC-3）
        "argv": F(list, True, _list_of(str)),
        "timeout": F(str, True, _str(DURATION, "期間")),
    },
    "permissions": {                                   # (g) 役割の許可の一覧（#128 S3d。正・負の対照の 2 つの命令）
        "allowed": F(str, True, _str(PLAIN_CMD, "シェルの記号の無い 1 つの命令")),   # 許可に当たる命令（読み取りだけの物）
        "denied": F(str, True, _str(PLAIN_CMD, "シェルの記号の無い 1 つの命令")),    # 許可に当たらない命令（無害な物）
        "timeout": F(str, True, _str(DURATION, "期間")),
        "roles": F(list, False, _list_of(str)),         # 照らす役割。省略・空は NOT RUN
    },
    "reproduction": {                                  # (f) 固定した小さい計算の結果の一致
        "repo": F(str, True),
        "role": F(str, True),
        "argv": F(list, True, _list_of(str)),           # {out} を arh が出力のファイルに置き換える
        "expect_sha256": F(str, True, _str(SHA256, "sha256 の 16 進 64 字")),
        "timeout": F(str, True, _str(DURATION, "期間")),
    },
}

SCHEMA = {
    "schema_version": F(int, True),
    "project": (True, {
        "name": F(str, True, _str(re.compile(r"^[a-z0-9][a-z0-9-]*$"), "小文字・数字・-")),
        "rules_repo": F(str, True),                    # 規約の正本のあるリポジトリ（repositories のキー）
        "rules_path": F(str, True),
        "dashboard_issue": F(int, False),
    }),
    "repositories": (True, "map", {
        "url": F(str, True, _str(re.compile(r"^https://github\.com/[\w.-]+/[\w.-]+(\.git)?$"), "https の GitHub の URL")),
        "default_branch": F(str, True),
        "clone": F(bool, False),                       # 役割の作業の場所に取得するか
        # 取得の後に固定する版（コミットの SHA 40 字だけ。枝・タグ・短い SHA は受けない。#91）。無ければ default_branch の先頭
        "rev": F(str, False, _str(re.compile(r"^[0-9a-f]{40}\Z"), "コミットの SHA（小文字の 16 進 40 字）")),   # \Z：末尾の改行を受けない（C の PR #117 の軽微 1）
    }),
    "deploy": (True, {
        "root": F(str, True),
        "state": F(str, True),
        "config": F(str, True),
        "git_author_name": F(str, False),             # 役割のクローンのコミットの作者（ローカルの上書きだけ。R-SEC-8）
        "git_author_email": F(str, False),            # noreply の形だけ（<数字>+<名前>@users.noreply.github.com）
        # 展開・判定の対象にする役割（K4 の段階的な適用：最初は 1 役。harness #20）。省略は全ての役割。読み込みの時に
        # roles をこれに絞る（ほかの役割の利用者・unit・設定を作らず、判定も起こさない。今のセッションのまま）
        "roles": F(list, False, _list_of(str)),
    }),
    "dispatch": (True, {
        "interval": F(str, True, _str(DURATION, "期間")),
        "lease_branch": F(str, False),
        "anomaly_role": F(str, False),                 # ラベルの不整合を直す役割（R-ORC-12）
        "retry_max": F(int, False),                    # 失敗の後の再試行の上限（既定 3）
        "retry_backoff": F(str, False, _str(DURATION, "期間")),   # 再試行の最初の間隔（倍々。既定 10min）
        "resume_after": F(str, False, _str(DURATION, "期間")),    # 未完了の再開の間隔（既定 2h）
        "doing_stale": F(str, False, _str(DURATION, "期間")),     # 長い status:doing の注意のしきい値（既定 48h）
        # 役割の起動に --disable-slash-commands を付ける（既定は偽）。Skill の deny は init の skills・slash_commands の
        # 一覧から消さず、残ると判定が保留にする（#128 S2i）。真にすると、役割は全てのスキル・コマンドを使えない
        "disable_slash_commands": F(bool, False),
    }),
    "resources": (True, {
        "cpu_cores_max": F(int, True),
        "memory_max": F(str, False, _str(re.compile(r"^\d+[KMGT]$"), "例 48G")),
        "gpus": F(int, True),
        "gpu_exclusive_for_perf": F(bool, True),
    }),
    "dependencies": (True, {
        "python": F(str, True, _str(re.compile(r"^3\.\d+$"), "例 3.13")),
        "claude_code": F(str, True),                   # 版。"unpinned" は検査で「未固定」
        "reference_solver": F(dict, False),
        "install_timeout": F(str, False, _str(DURATION, "期間")),   # 依存の導入の時間の上限（既定 30min）
        "pin_exceptions": F(dict, False, lambda v: None if all(isinstance(x, str) and x.strip() for x in v.values())
                            else "値は理由の文（空でない文字列）"),   # 未固定を許す項目と理由（R-DEP-5）
    }),
    "runtimes": (True, "map", RUNTIME),
    "secrets": (False, "map", {
        "kind": F(str, True, _enum({"claude-oauth-token", "github-token", "ssh-key"})),
        "file": F(str, True, _str(re.compile(r"^[A-Za-z0-9._<>-]+$"), "ファイルの名前だけ")),
    }),
    "audits": (False, "map", {
        "role": F(str, True),
        "triggers": F(list, True, _list_of(str, _enum(AUDIT_TRIGGERS))),
    }),
    "roles": (True, "map", ROLE),
    "former": (False, {                                # 前の役。過去の記録を読むため。accept = true の間は、起動・待ち・判定も受ける
        "accept": F(bool, True),
        "roles": F(dict, True),
    }),
    "verdicts": (False, {                              # 判定の重さごとに要る行の組（どれか 1 組）。空の組は「行は要らない」
        k: F(list, True, lambda v: None if v and all(isinstance(g, list) and all(isinstance(x, str) and x for x in g)
                                                     and len(set(g)) == len(g) for g in v) else "行の名の組の一覧（1 組以上）")
        for k in WEIGHTS
    }),
    "external_writer": (False, {                       # 役でない書き手の枝の頭の名（1 つ。tools/ops/verdict.py）。役の字と重ならないよう 2 字以上
        "name": F(str, True, _str(re.compile(r"^[a-z][a-z0-9-]+$"), "英小文字で始まる 2 字以上の名")),
    }),
    "plan": (False, {                                  # 並べ方の数字（tools/ops/plan.py。仮の値で、見直す）
        **{k: F(int, True, _count) for k in ("behind", "ahead", "stop", "reset_hours", "reset_left", "reset_opus", "five_hour", "fable_low", "checks", "heavy_runs")},
        "heavy_core": F(float, True, lambda v: None if v > 0 else "0 より大きい数"),
        "estimate_ratio": F(float, False, lambda v: None if 0 < v <= 10 else "0 より大きく 10 まで"),
    }),
    "subagents": (False, {                             # 副の数の合計と、副のモデルの版
        "opus": F(int, True, _count), "sonnet": F(int, True, _count), "fable": F(int, True, _count),
        "efforts": F(dict, False, lambda v: None if set(v) <= {"opus", "sonnet", "fable"} and set(map(str, v.values())) <= EFFORTS
                     else "opus・sonnet・fable の深さ（省いた系は決めない）"),
        "models": F(dict, True, lambda v: next((e for k, x in v.items() for e in [
            "opus・sonnet・fable のどれか" if k not in ("opus", "sonnet", "fable") else "文字でない" if not isinstance(x, str) else _model(x)] if e), None)),
    }),
    "verification": (False, "sections", VERIFICATION),
}


def _check_fields(path: str, d: Any, fields: dict[str, F], errors: list[str]) -> None:
    if not isinstance(d, dict):
        errors.append(f"{path}: 表（table）でない")
        return
    for k in d:
        if k not in fields:
            errors.append(f"{path}.{k}: 未知の項目")
    for k, f in fields.items():
        if k not in d:
            if f.required:
                errors.append(f"{path}.{k}: 必須の項目が無い")
            continue
        v = d[k]
        if f.type is int and isinstance(v, bool) or not isinstance(v, f.type):
            errors.append(f"{path}.{k}: 型が {f.type.__name__} でない")
            continue
        if f.check:
            e = f.check(v)
            if e:
                errors.append(f"{path}.{k}: {e}")


def _walk_strings(v: Any, path: str):
    if isinstance(v, str):
        yield path, v
    elif isinstance(v, dict):
        for k, x in v.items():
            yield from _walk_strings(k, f"{path}.<key>")
            yield from _walk_strings(x, f"{path}.{k}")
    elif isinstance(v, list):
        for i, x in enumerate(v):
            yield from _walk_strings(x, f"{path}[{i}]")


def leak_findings(d: Any, allow_home_paths: bool = False) -> list[str]:
    out = []
    for path, s in _walk_strings(d, "$"):
        for rx, what in LEAK_PATTERNS:
            if allow_home_paths and what.startswith("利用者のホーム"):
                continue
            if rx.search(s):
                out.append(f"{path}: {what}らしい値")
    return out


def _team_errors(d: dict) -> list[str]:
    """前の役・受け持ち・副の数の、互いの参照。"""
    errors, past = [], (d.get("former") or {}).get("roles") or {}
    for r, row in past.items():
        if not ROLE_KEY.match(r):
            errors.append(f"former.roles.{r}: 役割のキーは英小文字 1 字")
        _check_fields(f"former.roles.{r}", row, {"title": F(str, True), "duties": F(list, True, _duties)}, errors)
        if r in d["roles"]:
            errors.append(f"former.roles.{r}: 今の役と同じ字（前の字を使い回さない）")
    for r, role in d["roles"].items():
        errors += [f"roles.{r}.former: {x} が former.roles に無い" for x in role.get("former", []) if x not in past]
    if any("duties" in role for role in d["roles"].values()):      # 受け持ちを書く設定では、全部の受け持ちに今の役が要る
        held = {x for role in d["roles"].values() for x in role.get("duties", [])}
        errors += [f"roles.*.duties: {x} の役が居ない" for x in sorted(DUTIES - held)]
    if any({"review_math", "review_quality"} <= set(role.get("duties", [])) for role in d["roles"].values()) and set(d.get("verdicts") or {}) != set(WEIGHTS):
        errors.append(f"verdicts: 監修が 1 役の体制では、{'、'.join(WEIGHTS)} の行の組が要る")
    for k in ("opus", "sonnet", "fable"):
        total = (d.get("subagents") or {}).get(k)
        if total is not None and sum((role.get("subagents") or {}).get(k, 0) for role in d["roles"].values()) > total:
            errors.append(f"subagents.{k}: 役ごとの数の和が、合計を超える")
    return errors


def validate(d: dict, public: bool = True) -> list[str]:
    """誤りの一覧を返す（空なら正しい）。public=True はリポジトリに置く設定（漏えいの検査を厳しくする）。"""
    errors: list[str] = []
    for k in d:
        if k not in SCHEMA:
            errors.append(f"{k}: 未知の項目")
    for k, spec in SCHEMA.items():
        if isinstance(spec, F):
            _check_fields("$", {k: d[k]} if k in d else {}, {k: spec}, errors)
            continue
        required, *rest = spec
        if k not in d:
            if required:
                errors.append(f"{k}: 必須の表が無い")
            continue
        if rest[0] == "sections":     # 名前の決まった小さい表の集まり（どれも省略できる）
            if not isinstance(d[k], dict):
                errors.append(f"{k}: 表（table）でない")
                continue
            for name, sub in d[k].items():
                if name not in rest[1]:
                    errors.append(f"{k}.{name}: 未知の項目")
                else:
                    _check_fields(f"{k}.{name}", sub, rest[1][name], errors)
            continue
        if rest[0] == "map":
            if not isinstance(d[k], dict) or not d[k]:
                errors.append(f"{k}: 1 つ以上の項目の表が要る")
                continue
            for name, sub in d[k].items():
                _check_fields(f"{k}.{name}", sub, rest[1], errors)
        else:
            _check_fields(k, d[k], rest[0], errors)
    if errors:
        return errors  # 形が違う場合、相互の参照の検査はしない

    if d["schema_version"] != SCHEMA_VERSION:
        errors.append(f"schema_version: {SCHEMA_VERSION} だけを読める")
    repos = d["repositories"]
    if d["project"]["rules_repo"] not in repos:
        errors.append("project.rules_repo: repositories に無い")
    for k, v in repos.items():                         # 取得しないリポジトリに固定を書くと、黙って無視される（E の PR #117 の軽微 3）
        if isinstance(v, dict) and v.get("rev") is not None and not v.get("clone"):
            errors.append(f"repositories.{k}.rev: clone = true の時だけ書ける（取得しないリポジトリは固定できない）")
    wds = [role["workdir"] for role in d["roles"].values()]
    if len(set(wds)) != len(wds):
        errors.append("roles.*.workdir: 役割どうしで同じ作業の場所を指している（役割ごとに分ける）")
    dep = d["deploy"]
    norm = {k: os.path.normpath(dep[k]) for k in ("root", "state", "config")}
    for a in norm:
        for b in norm:
            if a < b and (norm[a] == norm[b] or norm[a].startswith(norm[b].rstrip("/") + "/")
                          or norm[b].startswith(norm[a].rstrip("/") + "/")):
                errors.append(f"deploy.{a}・deploy.{b}: 同じか、一方が他方を含む（分ける）")
    for k, v in norm.items():
        if not os.path.isabs(dep[k]) or ".." in dep[k].split("/"):
            errors.append(f"deploy.{k}: 絶対パスで、.. を含まない形にする")
    for r in d["roles"]:
        if not ROLE_KEY.match(r):
            errors.append(f"roles.{r}: 役割のキーは英小文字 1 字")
    errors += _team_errors(d)
    for r, role in d["roles"].items():
        if role["runtime"] not in d["runtimes"]:
            errors.append(f"roles.{r}.runtime: runtimes に無い")
        if "heartbeat" in role["wake"] and "heartbeat" not in role:
            errors.append(f"roles.{r}: wake に heartbeat があるのに heartbeat の期間が無い")
        if "heartbeat" in role and "heartbeat" not in role["wake"]:
            errors.append(f"roles.{r}.heartbeat: wake に heartbeat が無い")
        if not role["queue"]:
            errors.append(f"roles.{r}.queue: 空（起動の条件が無い）")
        for i, q in enumerate(role["queue"]):
            _check_fields(f"roles.{r}.queue[{i}]", q, QUEUE_RULE, errors)
            if isinstance(q, dict) and (not isinstance(q.get("repo"), str) or q.get("repo") not in repos):
                errors.append(f"roles.{r}.queue[{i}].repo: repositories に無い")
        for i, q in enumerate(role["queue"]):
            if isinstance(q, dict) and isinstance(q.get("labels_all"), list) and not q["labels_all"]:
                errors.append(f"roles.{r}.queue[{i}].labels_all: 空（条件の無いキュー）")
        if not role["wake"]:
            errors.append(f"roles.{r}.wake: 空（起動の条件が無い）")
        if role.get("gpu") and d["resources"]["gpus"] < 1:
            errors.append(f"roles.{r}.gpu: resources.gpus が 0")
    if d["resources"]["cpu_cores_max"] < 1:
        errors.append("resources.cpu_cores_max: 1 以上")
    if d["resources"]["gpus"] < 0:
        errors.append("resources.gpus: 0 以上")
    rs = d["dependencies"].get("reference_solver")
    if rs is not None and (set(rs) - {"source", "rev"} or not all(isinstance(rs.get(k), str) for k in ("source", "rev"))):
        errors.append("dependencies.reference_solver: source と rev の文字列だけ")
    ar = d["dispatch"].get("anomaly_role")
    if ar is not None and ar not in d["roles"]:
        errors.append("dispatch.anomaly_role: roles に無い")
    for a, audit in d.get("audits", {}).items():
        if audit["role"] not in d["roles"]:
            errors.append(f"audits.{a}.role: roles に無い")
    em = d["deploy"].get("git_author_email")
    if em is not None and not NOREPLY_EMAIL.match(em):
        errors.append("deploy.git_author_email: noreply の形（<数字>+<名前>@users.noreply.github.com）だけ")
    if public and ("git_author_name" in d["deploy"] or "git_author_email" in d["deploy"]):
        errors.append("deploy.git_author_*: 公開の設定に置かない（ローカルの上書きに）")
    v = d.get("verification", {})
    for name in ("research_tests", "reproduction"):
        sec = v.get(name)
        if sec is None:
            continue
        if sec["repo"] not in repos:
            errors.append(f"verification.{name}.repo: repositories に無い")
        if sec["role"] not in d["roles"]:
            errors.append(f"verification.{name}.role: roles に無い")
        if not sec["argv"]:
            errors.append(f"verification.{name}.argv: 空")
    rp = v.get("reproduction")
    if rp is not None and not any("{out}" in a for a in rp["argv"]):
        errors.append("verification.reproduction.argv: {out}（出力のファイル）が無い")
    for r in v.get("models", {}).get("roles", []):
        if r not in d["roles"]:
            errors.append(f"verification.models.roles: {r} が roles に無い")
    pm = v.get("permissions")
    for r in (pm or {}).get("roles", []):
        if r not in d["roles"]:
            errors.append(f"verification.permissions.roles: {r} が roles に無い")
            continue
        heads = [x[len("Bash("):-len(":*)")] for x in d["roles"][r].get("allow", [])]
        hit = lambda cmd: any(cmd == h or cmd.startswith(h + " ") for h in heads)
        # 正の対照は、その役割の許可に当たる命令。負の対照は、どの許可にも当たらない命令（対照が逆なら確かめにならない）
        if not hit(pm["allowed"]):
            errors.append(f"verification.permissions.allowed: 役割 {r} の allow に当たらない")
        if hit(pm["denied"]):
            errors.append(f"verification.permissions.denied: 役割 {r} の allow に当たる（負の対照にならない）")
    found = leak_findings(d, allow_home_paths=not public)
    if not public and em is not None and NOREPLY_EMAIL.match(em):
        # ローカルの上書きの作者の noreply の email は、置き場所として決めた物（R-SEC-8。公開の設定では上で拒む）
        found = [f for f in found if not f.startswith("$.deploy.git_author_email:")]
    errors += found
    return errors


def merge(base: dict, over: dict) -> dict:
    """ローカルの上書きを重ねる（表は再帰で、それ以外は置き換え）。"""
    out = dict(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merge(out[k], v)
        else:
            out[k] = v
    return out


def load(profile_path: str, local_path: str | None = None) -> dict:
    """プロファイル（public の検査）と、任意のローカルの上書きを読んで、検証済みの設定を返す。"""
    with open(profile_path, "rb") as f:
        prof = tomllib.load(f)
    errs = validate(prof, public=True)
    if errs:
        raise ConfigError([f"{profile_path}: {e}" for e in errs])
    if local_path is None:
        return apply_role_subset(prof, profile_path)
    with open(local_path, "rb") as f:
        local = tomllib.load(f)
    if "secrets" in local and any(isinstance(v, dict) and "value" in v for v in local["secrets"].values()):
        raise ConfigError([f"{local_path}: secrets に値を書かない（置き場所の名前だけ）"])
    merged = merge(prof, local)
    errs = _outside_subset_dropped(merged, validate(merged, public=False))
    if errs:
        raise ConfigError([f"{local_path} を重ねた設定: {e}" for e in errs])
    return apply_role_subset(merged, local_path)


def _outside_subset_dropped(d: dict, errs: list[str]) -> list[str]:
    """deploy.roles で絞る時、絞った外の役割（roles.<r>.…）の検査の誤りは除く（その役割は展開・判定から外れる）。
    例：試験用のホストで resources.gpus = 0 にすると、外の役割 a の gpu = true が食い違う（#20 段 0a）。
    絞った内の役割の誤りと、役割の外の欄の誤りは残す。deploy.roles が list でなければ何も除かない。"""
    sub = (d.get("deploy") or {}).get("roles")
    if not isinstance(sub, list) or not sub or not all(isinstance(r, str) for r in sub):
        return errs
    out = []
    for e in errs:
        m = re.match(r"roles\.([A-Za-z0-9_-]+)\.", e)
        if m and m.group(1) not in sub:
            continue
        out.append(e)
    return out


def apply_role_subset(d: dict, where: str = "設定") -> dict:
    """deploy.roles があれば、roles をそれに絞る（K4：1 役ずつの適用）。絞った外の anomaly_role は外す（不整合の知らせの
    担当がいない＝起こさない）。確かめの節が絞った外の役割を指していれば誤り（黙って外さない）。"""
    if "roles" not in d["deploy"]:
        return d
    sub = d["deploy"]["roles"]
    if not sub:     # 書かれていて空：絞る設定が壊れた時に全ての役割（広い側）に倒れない（C・E の #153 の重要 1）
        raise ConfigError([f"{where} を重ねた設定: deploy.roles: 空（全ての役割なら、鍵を書かない）"])
    errs = [f"deploy.roles: {r} が roles に無い" for r in sub if r not in d["roles"]]
    if len(set(sub)) != len(sub):
        errs.append("deploy.roles: 同じ役割が 2 度ある")
    if errs:
        raise ConfigError([f"{where} を重ねた設定: {e}" for e in errs])
    out = dict(d)
    out["roles"] = {r: d["roles"][r] for r in sub}
    if d["dispatch"].get("anomaly_role") not in out["roles"]:
        out["dispatch"] = {k: v for k, v in d["dispatch"].items() if k != "anomaly_role"}
    v = d.get("verification") or {}
    for name in ("models", "permissions"):
        for r in (v.get(name) or {}).get("roles", []):
            if r not in out["roles"]:
                errs.append(f"verification.{name}.roles: {r} が deploy.roles の外")
    for name in ("research_tests", "reproduction"):
        if name in v and v[name]["role"] not in out["roles"]:
            errs.append(f"verification.{name}.role: {v[name]['role']} が deploy.roles の外")
    if "audits" in d:    # 監査の担当も絞った内だけ（C の #153 の軽微）。外の担当の監査は外す（起こす役割がいない：anomaly_role と同じ）
        out["audits"] = {k: a for k, a in d["audits"].items() if a.get("role") in out["roles"]}
    if errs:
        raise ConfigError([f"{where} を重ねた設定: {e}" for e in errs])
    return out


def unpinned(d: dict) -> list[str]:
    """版を固定していない依存（R-DEP-5 の「未固定」の表示）。"""
    out = []
    if d["dependencies"]["claude_code"] in ("", "unpinned", "latest"):
        out.append("dependencies.claude_code")
    rs = d["dependencies"].get("reference_solver")
    if rs is None or not isinstance(rs, dict) or not isinstance(rs.get("rev"), str) or rs.get("rev") in ("", "unpinned"):
        out.append("dependencies.reference_solver")   # 記載が無い場合も未固定（要らなければ例外の一覧に理由を書く）
    for name, rt in d["runtimes"].items():
        if rt["kind"] == "venv" and not rt.get("requirements"):
            out.append(f"runtimes.{name}.requirements")
    return out
