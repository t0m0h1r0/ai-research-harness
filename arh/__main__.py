"""arh：ai-research-harness の操作の入口（標準ライブラリだけ）。

  python3 -m arh config-check <profile.toml> [--local local.toml]
  python3 -m arh doctor [--profile <profile.toml>] [--local …] [--json] [--offline]
  python3 -m arh deploy --profile <profile.toml> [--local …] --prefix <dir> [--dry-run]
  python3 -m arh queue --profile <profile.toml> [--local …] [--no-sessions] [--state FILE]
  python3 -m arh sessions [--claude-home DIR] [--roles a,b] [--map FILE]
                          [--include-ids] [--output FILE] [--now ISO]
  python3 -m arh dispatch --profile <profile.toml> [--local …] [--state DIR] [--launcher systemd|inline] [--dry-run]
  python3 -m arh role-run <役割> --profile … [--stderr FILE]          （unit の本体。記録は書かない）
  python3 -m arh role-record init|start|end <役割> --profile … [--owner USER]   （記録を書く。管理者の権限の段）

sessions：役割のセッションの状態（動作中・待機・利用枠で停止・失敗・不明）を JSON で出す。
読み取りだけ。--output のファイルは 0600 で作る（識別の情報を含みうるため。リポジトリの外に置く）。
終了の状態（sessions）：0 = 対応の要るものが無い、3 = 対応の要るもの（失敗・不明・解除の後の未再開・停滞・重複、
または検出器が確かめられなかった：役割が 0 件・登録の誤り・登録の場所が無い）がある、2 = 使い方の誤り。
誤りの文（arh: …）は内部のパスを含みうる。共有しない出力として扱う。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

from . import admin, config, deploy, dispatch, doctor, queue, sessionstate


def _duration(text: str) -> float | None:
    import re
    m = re.fullmatch(r"(\d+)(s|min|h|d)", text)
    if not m:
        return None
    return int(m.group(1)) * {"s": 1, "min": 60, "h": 3600, "d": 86400}[m.group(2)]


def _load_map(path: str) -> dict[str, dict[str, str]]:
    import tomllib
    with open(path, "rb") as f:
        d = tomllib.load(f)
    roles = d.get("roles", {})
    if not isinstance(roles, dict):
        raise ValueError("map: [roles] が無い")
    out = {}
    for r, sel in roles.items():
        if not isinstance(sel, dict) or not ({"session_name", "session_id"} & set(sel)):
            raise ValueError(f"map: roles.{r} に session_name か session_id が要る")
        out[r] = {k: str(v) for k, v in sel.items() if k in ("session_name", "session_id")}
    return out


def cmd_sessions(a: argparse.Namespace) -> int:
    now = time.time()
    if a.now:
        t = sessionstate.parse_ts(a.now)
        if t is None:
            print("--now の形が読めない（例 2026-11-29T09:00:00Z）", file=sys.stderr)
            return 2
        now = t
    roles = [r.strip().lower() for r in a.roles.split(",")] if a.roles else None
    explicit = _load_map(a.map) if a.map else None
    named = None
    stale = _duration(a.stale)
    if stale is None:
        print("--stale の形が読めない（例 2h、90min）", file=sys.stderr)
        return 2
    if a.profile:
        cfg = config.load(a.profile, a.local)
        roles = roles or sorted(cfg["roles"])
        named = {r: {"session_name": v["session_name"]} for r, v in cfg["roles"].items() if "session_name" in v}
    results, errors = sessionstate.detect(os.path.expanduser(a.claude_home), now, roles,
                                          explicit=explicit, stale=stale,
                                          overrides=named if explicit is None else None)
    problems = list(errors)
    if not results:
        problems.append("役割が 1 つも見つからない（--roles か --map で期待する役割を指定する）")
    doc = {
        "checked_at": sessionstate._iso(now),
        "source_format": "claude-code local session registry + transcript (internal, unversioned)",
        "expected_roles": "指定あり" if (roles or explicit) else "指定なし（見つかった役割だけを判定。止まった役割を見逃しうる）",
        "roles": [r.to_dict(include_ids=a.include_ids) for r in results],
        "registry_errors": errors,
        "detector_problems": problems,
        "needs_attention": bool(problems) or any(r.needs_attention for r in results),
    }
    text = json.dumps(doc, ensure_ascii=False, indent=2)
    if a.output:
        fd = os.open(a.output, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.fchmod(fd, 0o600)  # 既にあるファイルの権限も直す
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    else:
        print(text)
    return 3 if doc["needs_attention"] else 0


def cmd_config_check(a: argparse.Namespace) -> int:
    try:
        d = config.load(a.profile, a.local)
    except config.ConfigError as e:
        for line in e.errors:
            print(f"誤り: {line}", file=sys.stderr)
        return 1
    for k in config.unpinned(d):
        print(f"未固定: {k}")
    print(f"正しい: 役割 {', '.join(sorted(d['roles']))}")
    return 0


def cmd_doctor(a: argparse.Namespace) -> int:
    checks = doctor.run_all(a.profile, a.local, claude_home=a.claude_home, network=not a.offline)
    summ = doctor.summary(checks)
    if a.json:
        print(json.dumps({**summ, "checks": [c.to_dict() for c in checks]}, ensure_ascii=False, indent=2))
    else:
        for c in checks:
            print(f"{c.result:8} {c.name:28} {c.detail}")
        print(f"結果：{'合格の前提を満たす' if summ['ok'] else '満たさない'} {summ['counts']}")
    return 0 if summ["ok"] else 1
def cmd_queue(a: argparse.Namespace) -> int:
    cfg = config.load(a.profile, a.local)
    if a.fixture_dir:
        def fetch(key, url):
            path = os.path.join(a.fixture_dir, f"{key}.jsonl")
            if not os.path.exists(path):
                return queue.RepoRead(False, error="試験のデータが無い")
            with open(path, encoding="utf-8") as f:
                return queue.parse_lines(key, f.read())
    else:
        fetch = queue.fetch_gh
    reads = queue.read_all(cfg, fetch)
    sessions = None
    if not a.no_sessions:
        now = time.time()
        named = {r: {"session_name": v["session_name"]} for r, v in cfg["roles"].items() if "session_name" in v}
        results, _ = sessionstate.detect(os.path.expanduser(a.claude_home), now, sorted(cfg["roles"]),
                                         overrides=named or None)
        sessions = {r.role: r.to_dict() for r in results}
    state = None
    if a.state:
        try:
            with open(a.state, encoding="utf-8") as f:
                state = json.load(f)
        except (OSError, ValueError):
            state = {"roles": {r: {"last_run": "invalid"} for r in cfg["roles"]}}  # 読めない記録 = 全て不明
    now = time.time()
    doc = {"checked_at": sessionstate._iso(now), "dry_run": True,
           **queue.judge(cfg, reads, sessions, now=now, state=state)}
    print(json.dumps(doc, ensure_ascii=False, indent=2))
    return 0


def cmd_usage(a: argparse.Namespace) -> int:
    """利用量の集計（#66）。出力は集計の値だけ（セッションの ID・パス・本文を出さない）。"""
    from . import usage
    try:
        rm = usage.load_role_map(a.role_map)
    except (OSError, ValueError) as e:
        print(f"arh: 役割の対応の表を読めない（{type(e).__name__}）", file=sys.stderr)
        return 2
    print(json.dumps(usage.summarize(a.projects_dir, rm, a.since, a.until), ensure_ascii=False, indent=1))
    return 0


def cmd_pr_mix(a: argparse.Namespace) -> int:
    """数える PR の構成（#67 の T2）。count：期間の構成を出す。compare：2 つの count の出力を比べる。"""
    from . import prmix
    try:
        if a.mix_cmd == "count":
            prs = [p for slug in a.repo for p in prmix.fetch(slug, a.since, a.until)]
            out = prmix.summarize(prs, set(a.exclude or []))
            out.update({"since": a.since, "until": a.until, "repos": a.repo, "limit": prmix.LIMIT})
        else:
            docs = []
            for path in (a.base, a.trial):
                with open(path, encoding="utf-8") as f:
                    docs.append(json.load(f))
            out = prmix.compare(*docs)
    except prmix.MixError as e:
        print(f"arh: {e}", file=sys.stderr)
        return 1
    except (KeyError, TypeError, ValueError):
        print("arh: count の出力の形でない", file=sys.stderr)
        return 2
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0
def cmd_gate(a: argparse.Namespace) -> int:
    """変化が無いときの巡回の省き（#81）。check の終了の状態：0 = 起こす（確認する）／3 = 変化が無い（省いてよい）
    ／2 = 使い方の誤り。**呼ぶ側は 3 のときだけ省く**（ほかの終了の状態は確認する側に倒す）。"""
    from . import gate
    try:
        if a.gate_cmd == "ack":
            print(json.dumps(gate.ack(a.state, a.pending), ensure_ascii=False))
            return 0
        r = gate.check(a.state, a.repo, a.role, gate.duration(a.stale), gate.duration(a.heartbeat),
                       sessions_path=a.sessions, stopped=tuple(x for x in a.stopped.split(",") if x))
    except gate.GateError as e:
        print(f"arh: {e}", file=sys.stderr)
        return 2
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return 0 if r["wake"] else 3


def cmd_deploy(a: argparse.Namespace) -> int:
    """終了の状態：0 = 全ての段と動作の確認が済み、研究を開始できる／3 = 展開は済んだが、未実装の段か
    PASS でない確認があるので研究を開始しない／1 = 段の失敗（衝突など）／2 = 使い方の誤り。"""
    if a.system == bool(a.prefix):
        print("arh: --prefix（試験の展開）か --system（本物の計算機への展開）のどちらか 1 つを指定する", file=sys.stderr)
        return 2
    if a.apply and not a.system:
        print("arh: --apply は --system と一緒だけ", file=sys.stderr)
        return 2
    if not a.system and (a.enable_timer or a.disable_timer or a.no_lease or a.python != "/usr/bin/python3"
                         or a.runtime_max != "6h"):
        print("arh: 管理者の段への引数（--python・--runtime-max・--no-lease・--enable-timer・--disable-timer）は --system と一緒だけ",
              file=sys.stderr)
        return 2
    if a.enable_timer and a.disable_timer:
        print("arh: --enable-timer と --disable-timer は一緒に使えない", file=sys.stderr)
        return 2
    import signal as _signal
    old_handlers: dict = {}
    if a.system and a.apply:
        # SIGTERM を中断として上げる（deploy の包みが timer を止めてから上げる。#70 の 1）。端末・ssh の切断（SIGHUP）も
        # 中断として（C の判定 PR #74 の軽微 2）。**元が無視（SIG_IGN）なら置き換えない**：`nohup` で流した展開を、
        # 端末の切断で止めない（C・E の判定 PR #78）
        def on_term(signum, _frame):
            raise SystemExit(128 + signum)
        for sg in (_signal.SIGTERM, _signal.SIGHUP):
            if _signal.getsignal(sg) is not _signal.SIG_IGN:
                old_handlers[sg] = _signal.signal(sg, on_term)
    try:
        rep = deploy.deploy(a.profile, a.local, os.path.abspath(a.prefix) if a.prefix else None, dry_run=a.dry_run,
                            claude_home=a.claude_home, run_doctor=not a.skip_doctor, network=not a.offline,
                            system=a.system, apply=a.apply, enable_timer=a.enable_timer,
                            admin_kw={"python": a.python, "runtime_max": a.runtime_max, "no_lease": a.no_lease,
                                      "disable_timer": a.disable_timer} if a.system else None)
        code = 0 if rep["ready_to_start"] else 3
    except deploy.DeployError as e:
        rep = {"prefix": "<PREFIX>", "dry_run": a.dry_run, "failed_step": e.step, "problems": e.problems}
        if e.report is not None:      # 途中まで進んだ段（管理者の段の済んだ操作・timer の停止）
            rep.update({k: e.report[k] for k in ("stages", "admin", "timer", "timer_pre") if k in e.report})
        code = 1
    except config.ConfigError as e:   # 誤りの文はパスや値を含みうるので、件数だけ（#15 の M1 と同じ扱い）
        rep = {"prefix": "<PREFIX>", "dry_run": a.dry_run, "failed_step": "config",
               "problems": [f"設定の誤り {len(e.errors)} 件（内容は手元で `arh config-check` で確かめる）"]}
        if getattr(e, "arh_timer", None):
            rep["timer"] = e.arh_timer
        code = 1
    except OSError as e:   # 報告に絶対パスを出さない
        import errno as _errno
        rep = {"prefix": "<PREFIX>", "dry_run": a.dry_run, "failed_step": "io",
               "problems": [f"入出力の誤り（{_errno.errorcode.get(e.errno, 'OSError')}）"]}
        if getattr(e, "arh_timer", None):
            rep["timer"] = e.arh_timer
        code = 1
    except (KeyboardInterrupt, SystemExit) as e:
        # 中断の経路でも、timer の停止の結果を 1 行出す（C の判定 PR #74 の軽微 1・E の Minor 1）
        info = getattr(e, "arh_timer", None)
        print(json.dumps({"failed_step": "interrupted", "dry_run": a.dry_run,
                          "timer": info if info is not None else {"ok": None, "detail": "停止の結果が無い（始める前の中断）"}},
                         ensure_ascii=False))
        raise
    finally:
        for sg, h in old_handlers.items():
            _signal.signal(sg, h)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return code


def _fixture_fetch(d):
    def fetch(key, url):
        path = os.path.join(d, f"{key}.jsonl")
        if not os.path.exists(path):
            return queue.RepoRead(False, error="試験のデータが無い")
        with open(path, encoding="utf-8") as f:
            return queue.parse_lines(key, f.read())
    return fetch


def cmd_dispatch(a: argparse.Namespace) -> int:
    cfg = config.load(a.profile, a.local)
    paths = dispatch.Paths(a.state or cfg["deploy"]["state"])
    if a.require_github_token:          # 判定の unit が渡す（#128）：トークンが無ければキューを読まずに止める
        ref = dispatch.github_token_refusal(paths, os.environ, time.time(), cfg["dispatch"].get("anomaly_role"))
        if ref is not None:
            print(json.dumps(ref, ensure_ascii=False, indent=2))
            return 3
    reads = queue.read_all(cfg, _fixture_fetch(a.fixture_dir) if a.fixture_dir else queue.fetch_gh)
    rep = dispatch.dispatch(cfg, paths, a.config_dir or cfg["deploy"]["config"], reads, time.time(),
                            launcher=a.launcher, dry_run=a.dry_run, no_lease=a.no_lease)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if "refused" not in rep else 3


def cmd_deploy_admin(a: argparse.Namespace) -> int:
    """デプロイの管理者の段（root。--prefix の展開の後）。終了：0 = 済み・計画どおり、1 = 止めた、2 = 使い方の誤り。"""
    if a.root != "/" and not a.dry_run:
        print("arh: --root が / でないときは --dry-run だけ（命令は本物の計算機に対して動くため）", file=sys.stderr)
        return 2
    if a.enable_timer:
        # timer を有効にできるのは 1 つの入口だけ（動作の確認が全て PASS のとき。R-DEP-6。F の判断 PR #63）
        print("arh: deploy-admin は --enable-timer を受けない。arh deploy --system --apply --enable-timer で"
              "（動作の確認が全て PASS のときだけ有効にする）", file=sys.stderr)
        return 2
    cfg = config.load(a.profile, a.local)
    try:
        rep = admin.run_admin(cfg, dry_run=a.dry_run, sysx=admin.Sys(root=a.root), python=a.python,
                              runtime_max=a.runtime_max, enable_timer=a.enable_timer, disable_timer=a.disable_timer,
                              no_lease=a.no_lease)
    except admin.AdminError as e:
        rep = {"dry_run": a.dry_run, "ok": False, "problems": e.problems}
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep.get("ok") else 1


def cmd_role_run(a: argparse.Namespace) -> int:
    """unit の本体（役割の権限）。claude を動かすだけで、記録は書かない。終了の状態は claude のもの。"""
    cfg = config.load(a.profile, a.local)
    if a.role not in cfg["roles"]:
        print("arh: 未知の役割", file=sys.stderr)
        return 2
    paths = dispatch.Paths(a.state or cfg["deploy"]["state"])
    if a.stderr:
        os.makedirs(os.path.dirname(os.path.abspath(a.stderr)), mode=0o700, exist_ok=True)
    # 役割の Claude が許可の一覧の `arh pr-test` を呼べるように、基盤の bin を PATH の先頭に足し、設定の場所を渡す（K4-1）
    tool_bin = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin")
    extra = {"PATH": tool_bin + os.pathsep + os.environ.get("PATH", "/usr/bin:/bin"),
             "ARH_PROFILE": os.path.abspath(a.profile), "ARH_LOCAL": os.path.abspath(a.local) if a.local else ""}
    return dispatch.role_body(cfg, a.role, paths, a.config_dir or cfg["deploy"]["config"], a.stderr, extra_env=extra)


def cmd_pr_test(a: argparse.Namespace) -> int:
    """PR の試験を、役割のトークンを外して流す（役割の利用者で。設定の場所は ARH_PROFILE・ARH_LOCAL から。K4-1）。"""
    from . import prtest
    prof = a.profile or os.environ.get("ARH_PROFILE")
    if not prof:
        print("arh pr-test：設定の場所（ARH_PROFILE）が無い", file=sys.stderr)
        return 2
    cfg = config.load(prof, a.local or os.environ.get("ARH_LOCAL") or None)
    return prtest.pr_test(cfg, a.repo, a.number)


def cmd_git_credential(a: argparse.Namespace) -> int:
    """git の資格情報の手伝い（#128）。git が呼ぶ。get の時だけ、github.com・設定のリポジトリに限って GH_TOKEN を返す。"""
    from . import gitcred
    return gitcred.main([a.action])


def cmd_role_record(a: argparse.Namespace) -> int:
    """記録を書く（デプロイの init と、unit の ExecStartPre=+ の start・ExecStopPost=+ の end）。
    成功のときは何も出さない（unit の標準出力は本体の出力のファイルなので、それに混ぜないため）。"""
    cfg = config.load(a.profile, a.local)
    if a.role not in cfg["roles"]:
        print("arh: 未知の役割", file=sys.stderr)
        return 2
    paths = dispatch.Paths(a.state or cfg["deploy"]["state"])
    inv = a.invocation or os.environ.get("INVOCATION_ID", "")
    if a.action == "init":
        dispatch.record_init(paths, a.role, time.time())
        return 0
    if a.action == "clear-busy":   # 運用者の戻し方（75 が続いて不明になった役割。鍵を持つ物が無いことを確かめてから）
        try:
            dispatch.record_clear_busy(paths, a.role)
        except dispatch.RecordError as e:
            print(f"arh: {e}", file=sys.stderr)
            return 1
        return 0
    if a.action == "clear-handoff":   # 運用者の戻し方（起動を頼んでも開始が観測されずに不明になった役割。#26）
        dispatch.record_clear_handoff(paths, a.role)
        return 0
    if not inv:
        print("arh: 起動の ID（INVOCATION_ID）が無い", file=sys.stderr)
        return 2
    if a.action == "start":
        try:
            from . import admin as _admin
            dispatch.record_start(paths, a.role, inv, time.time(), dispatch.pending_ttl(cfg),
                                  token_path=_admin.token_file(cfg, f"arh-{a.role}"),
                                  anomaly_role=cfg["dispatch"].get("anomaly_role"), env=os.environ)
        except dispatch.RecordError as e:
            print(f"arh: 起動しない：{e}", file=sys.stderr)
            return 1
        return 0
    owner = None
    if a.owner:
        import pwd
        try:
            pw = pwd.getpwnam(a.owner)
        except KeyError:
            print("arh: 未知の利用者", file=sys.stderr)
            return 2
        owner = (pw.pw_uid, pw.pw_gid)
    # systemd が ExecStopPost に渡す終わり方（SERVICE_RESULT・EXIT_CODE・EXIT_STATUS）
    result = os.environ.get("SERVICE_RESULT", "")
    code = -1
    if os.environ.get("EXIT_CODE") == "exited" and os.environ.get("EXIT_STATUS", "").isdigit():
        code = int(os.environ["EXIT_STATUS"])
    lines = dispatch.read_stream(paths, a.role)
    dispatch.record_end(cfg, paths, a.role, inv, lines, code, result == "timeout", time.time(), owner)
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="arh")
    sub = p.add_subparsers(dest="cmd", required=True)
    us = sub.add_parser("usage", help="利用量の集計（役割別・日別。読み取りだけ。#66）")
    us.add_argument("--projects-dir", required=True, help="会話の記録の場所（~/.claude/projects/<作業の場所>）")
    us.add_argument("--role-map", required=True, help="セッションの名前と役割の対応の JSON（ローカル。公開しない）")
    us.add_argument("--since", help="開始の日（UTC、YYYY-MM-DD）")
    us.add_argument("--until", help="終わりの日（UTC、YYYY-MM-DD、含む）")
    us.set_defaults(func=cmd_usage)
    pm = sub.add_parser("pr-mix", help="数える PR の構成と、2 つの期間の比べ（読み取りだけ。#67 の T2）")
    pms = pm.add_subparsers(dest="mix_cmd", required=True)
    pmc = pms.add_parser("count", help="期間にマージした PR の件数・文書の割合・行数（上限に達したら誤り）")
    pmc.add_argument("--repo", action="append", required=True, help="owner/name（複数可）")
    pmc.add_argument("--since", required=True, help="開始の日（UTC、YYYY-MM-DD、含む）")
    pmc.add_argument("--until", required=True, help="終わりの日（UTC、YYYY-MM-DD、含む）")
    pmc.add_argument("--exclude", action="append", help="除く PR（owner/name#番号。効率化の作業の PR）")
    pmp = pms.add_parser("compare", help="基準と施策の count の出力を比べ、参考に下げるかを出す")
    pmp.add_argument("base")
    pmp.add_argument("trial")
    pm.set_defaults(func=cmd_pr_mix)
    g = sub.add_parser("gate", help="変化が無いときの巡回の省き（GitHub は読むだけ。#81）")
    gs = g.add_subparsers(dest="gate_cmd", required=True)
    gc = gs.add_parser("check", help="確認済みの状態と比べる（終了 0 = 起こす、3 = 変化が無い）")
    gc.add_argument("--state", required=True, help="手元の状態のファイル（公開のリポジトリの外に置く）")
    gc.add_argument("--repo", action="append", required=True, help="owner/name（複数可）")
    gc.add_argument("--role", required=True, help="自分の担当（owner:<role> の項目の更新を見る）")
    gc.add_argument("--stale", default="12h", help="止まっていると見なす更新の古さ（既定 12h）")
    gc.add_argument("--heartbeat", default="6h", help="変化が無くても確認する間隔（既定 6h）")
    gc.add_argument("--sessions", help="セッションの名前 → 状態の区分の JSON（任意。ID を入れない）")
    gc.add_argument("--stopped", default=",".join(("failed", "blocked")), help="止まっている区分（既定 failed,blocked）")
    ga = gs.add_parser("ack", help="確認が終わった後に、check のときの状態を確認済みにする")
    ga.add_argument("--state", required=True)
    ga.add_argument("--pending", required=True, help="確認を始めた check の出力の pending_id")
    g.set_defaults(func=cmd_gate)
    s = sub.add_parser("sessions", help="役割のセッションの状態（読み取りだけ）")
    s.add_argument("--claude-home", default="~/.claude")
    s.add_argument("--roles", help="対象の役割（例 a,c,e）。省略時は見つかった全て")
    s.add_argument("--profile", help="設定のプロファイル（役割の一覧と session_name を読む）")
    s.add_argument("--local", help="プロファイルに重ねるローカルの上書き")
    s.add_argument("--map", help="役割とセッションの対応の TOML（[roles.<r>] session_name か session_id）")
    s.add_argument("--include-ids", action="store_true", help="セッションの ID と PID を出す（共有しない出力だけに）")
    s.add_argument("--output", help="出力のファイル（0600 で作る）")
    s.add_argument("--now", help="判定の時刻（試験用。ISO 8601）")
    s.add_argument("--stale", default="2h", help="停滞を要対応にする経過の時間（既定 2h）")
    s.set_defaults(func=cmd_sessions)
    c = sub.add_parser("config-check", help="設定（プロファイル＋ローカルの上書き）の検証")
    c.add_argument("profile")
    c.add_argument("--local", help="ローカルの上書き（リポジトリの外）")
    c.set_defaults(func=cmd_config_check)
    dr = sub.add_parser("doctor", help="前提の検査（読み取りだけ）")
    dr.add_argument("--profile")
    dr.add_argument("--local")
    dr.add_argument("--claude-home", default="~/.claude")
    dr.add_argument("--json", action="store_true")
    dr.add_argument("--offline", action="store_true", help="GitHub への問い合わせをしない")
    dr.set_defaults(func=cmd_doctor)
    dp = sub.add_parser("deploy", help="展開（--prefix：試験の展開。--system：本物の計算機に、展開 → 管理者の段 → 動作の確認を 1 回で）")
    dp.add_argument("--profile", required=True)
    dp.add_argument("--local")
    dp.add_argument("--prefix", help="展開先の親（試験用の一時のディレクトリ）")
    dp.add_argument("--system", action="store_true",
                    help="本物の計算機に展開する（既定は dry-run と同じ表示だけ。変更は --apply の明示。root で）")
    dp.add_argument("--apply", action="store_true", help="--system で実際に書く")
    dp.add_argument("--dry-run", action="store_true", help="検査と計画だけ（何も書かない）")
    dp.add_argument("--skip-doctor", action="store_true", help="前提の検査を省く（試験用）")
    dp.add_argument("--offline", action="store_true", help="GitHub への問い合わせをしない（認証の確認は MISSING）")
    dp.add_argument("--claude-home", default="~/.claude")
    # --system では管理者の段（deploy-admin と同じ 5 段）も続けて行う：その段への引数
    dp.add_argument("--python", default="/usr/bin/python3", help="--system：unit の解釈系（既定の系の python を使う）")
    dp.add_argument("--runtime-max", default="6h", help="--system：役割の 1 回の起動の時間の上限")
    dp.add_argument("--no-lease", action="store_true", help="--system：判定に --no-lease を渡す（単一のホストの試験だけ）")
    dp.add_argument("--enable-timer", action="store_true",
                    help="--system：動作の確認が全て PASS のときだけ、判定の timer を有効にする（R-DEP-6）")
    dp.add_argument("--disable-timer", action="store_true", help="--system：判定の timer を止める")
    dp.set_defaults(func=cmd_deploy)
    q = sub.add_parser("queue", help="GitHub のキューから、役割ごとに起こすべきかを出す（読み取りだけ・dry-run）")
    q.add_argument("--profile", required=True)
    q.add_argument("--local")
    q.add_argument("--no-sessions", action="store_true",
                   help="セッションの状態を見ない（試験用。全ての役割が不明 = 起こさない）")
    q.add_argument("--state", help="前回の実行の記録（JSON。読むだけ。無ければ初回として扱う）")
    q.add_argument("--claude-home", default="~/.claude")
    q.add_argument("--fixture-dir", help="GitHub の代わりに <repo のキー>.jsonl を読む（試験用）")
    q.set_defaults(func=cmd_queue)
    gc = sub.add_parser("git-credential", help="git の資格情報の手伝い（#128。git が呼ぶ。get だけ）")
    gc.add_argument("action", nargs="?", default="")
    gc.set_defaults(func=cmd_git_credential)
    dsp = sub.add_parser("dispatch", help="起動の判定の本体：仕事のある役割だけを 1 つずつ起動する")
    dsp.add_argument("--profile", required=True)
    dsp.add_argument("--local")
    dsp.add_argument("--state", help="状態の場所（既定は設定の deploy.state）")
    dsp.add_argument("--config-dir", help="設定の場所（既定は設定の deploy.config）")
    dsp.add_argument("--launcher", choices=["inline", "systemd"], default="systemd")
    dsp.add_argument("--dry-run", action="store_true")
    dsp.add_argument("--no-lease", action="store_true", help="稼働の権利の検査（未実装）を省く。単一のホストの試験だけ")
    dsp.add_argument("--require-github-token", action="store_true",
                     help="GH_TOKEN（systemd が <config>/secrets から渡す）が無ければ、キューを読まずに全ての役割を不明にする（#128）")
    dsp.add_argument("--fixture-dir", help="GitHub の代わりに <repo のキー>.jsonl を読む（試験用）")
    dsp.set_defaults(func=cmd_dispatch)
    da = sub.add_parser("deploy-admin", help="デプロイの管理者の段（利用者・所有・unit。root で。--dry-run は誰でも）")
    da.add_argument("--profile", required=True)
    da.add_argument("--local")
    da.add_argument("--dry-run", action="store_true")
    da.add_argument("--root", default="/", help="実際の / の代わりの根（試験用）")
    da.add_argument("--python", default="/usr/bin/python3")
    da.add_argument("--runtime-max", default="6h", help="役割の 1 回の起動の時間の上限（unit の RuntimeMaxSec）")
    da.add_argument("--enable-timer", action="store_true",
                    help="受けない（timer を有効にできるのは arh deploy --system --apply --enable-timer だけ。R-DEP-6）")
    da.add_argument("--disable-timer", action="store_true", help="判定の timer を止める（自動の起動を止める）")
    da.add_argument("--no-lease", action="store_true", help="判定に --no-lease を渡す（単一のホストの試験だけ。M4 は未実装）")
    da.set_defaults(func=cmd_deploy_admin)
    rr = sub.add_parser("role-run", help="1 役割の 1 回の起動の本体（systemd の unit の中身。記録は書かない）")
    rr.add_argument("role")
    rr.add_argument("--profile", required=True)
    rr.add_argument("--local")
    rr.add_argument("--state")
    rr.add_argument("--config-dir")
    rr.add_argument("--stderr", help="claude の標準エラーを足すファイル（本体の出力に混ぜない。既定は捨てる）")
    rr.set_defaults(func=cmd_role_run)
    pt = sub.add_parser("pr-test", help="PR の試験を、役割のトークンを外して流す（役割の利用者で。K4-1）")
    pt.add_argument("repo", help="リポジトリの鍵（設定の repositories）")
    pt.add_argument("number", help="PR の番号")
    pt.add_argument("--profile")
    pt.add_argument("--local")
    pt.set_defaults(func=cmd_pr_test)
    rc = sub.add_parser("role-record", help="前回の実行の記録を書く（init：デプロイ、start・end：unit の管理者の権限の段）")
    rc.add_argument("action", choices=["init", "start", "end", "clear-busy", "clear-handoff"])
    rc.add_argument("role")
    rc.add_argument("--profile", required=True)
    rc.add_argument("--local")
    rc.add_argument("--state")
    rc.add_argument("--invocation", help="起動の ID（既定は環境の INVOCATION_ID）")
    rc.add_argument("--owner", help="end：会話の続きの ID のファイルの持ち主（役割の利用者）")
    rc.set_defaults(func=cmd_role_record)
    a = p.parse_args(argv)
    try:
        return a.func(a)
    except config.ConfigError as e:
        print("arh: 設定の誤り\n" + str(e), file=sys.stderr)
        return 2
    except (OSError, ValueError) as e:
        print(f"arh: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
