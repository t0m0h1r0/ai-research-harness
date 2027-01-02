#!/usr/bin/env python3
"""少ないコマンドでの復旧（ai-research-harness #1 B 7527953548 の R1、G 7528243384・7528415004、F 7528277904）の入口。
既に在る道具を呼んで並べるだけ（作り直さない）。この版は**読むだけの 2 つ**（B 7528305697：R0 と並行で先に進めてよい物）：

    python3 -I tools/ops/arh_env.py [--work <作業の場所>] [--opt <置き場>] status
    python3 -I tools/ops/arh_env.py [--work <作業の場所>] [--opt <置き場>] doctor
    python3 -I tools/ops/arh_env.py [--work <作業の場所>] backup [--triggers <一覧>]
    python3 -I tools/ops/arh_env.py [--work <作業の場所>] [--opt <置き場>] update [--tag <タグ>]
    python3 -I tools/ops/arh_env.py [--work <作業の場所>] [--opt <置き場>] resume [--old stopped|vanished|unreachable]
    python3 -I tools/ops/arh_env.py [--work <作業の場所>] mark <段>
    python3 -I tools/ops/arh_env.py [--work <作業の場所>] status --role <役割>            （v0.7.3：作業の木の一覧も）
    python3 -I tools/ops/arh_env.py [--work <作業の場所>] worktree-rm --role <役割> <木>   （v0.7.3：守りつきの消し）
    （status --role g は、G の研究のクローンの push の前のフックが版の物と同じかも出す：#266）

status：環境の印（envmark.py status）・役割の状態（role.py status）・push の前の門と pin（restore.py --check-gates）・
  待ちの記録（waits.py check）・最後の保全の書庫のファイルの時刻・再開の段の印（<作業>/.arh-resume/）を、段ごとに並べる。
  どれかが読めなくても、ほかは出す（読めない段は「読めない」）。終了 0（読めた）／1（読めない段が在る）。
doctor：前提の確かめ（読むだけ。何も直さない）。門と pin・共有の写しの版と変更・gh のログインの有無（値は出さない）・
  Claude Code の版・印の状態・各役割の作業の紙の在り（memo.py check）。外れた所ごとに「次に流す命令」を 1 行で出す。
  版の行（#328）：最新の承認済みのリリースと写し（違えば「更新漏れ」）・hook の写し（session_start.py・no_wait.py）・場所の写し
  （team.py check）。main が写しの何 commit 先かは「知らせ」で、外れに数えない。
  終了 0（全て通った）／1（外れが在る）。
status・doctor は書く物が無い（GitHub・印・作業の場所・設定のどれにも書かない）。
backup：preserve.py を呼ぶだけ（置き先は非公開の保全の置き場。追記だけ）。
update：共有の写しと pin を一緒に、承認済みのリリースの版（release_check.py の照らし）へ替える。#231 の文と同じ守り：
  替える前が同じ版で変更が無い時だけ進み、替えた後に門の本体まで流して読み、通らなければ戻して止まる。読む物の一覧を出す。
"""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
from typing import Any, Callable

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import engines  # noqa: E402
import roles as _roles  # noqa: E402

TEAM = _roles.load()
ROLES = TEAM.active
RESUME_STEPS = ("old-triggers-off", "roster", "triggers", "notices", "first-work")   # 再開の段（G 7528415004 の 2）


def tool(name: str, *args: str) -> list[str]:
    return [sys.executable, "-I", os.path.join(HERE, name), *args]


def call(run: Callable[..., Any], argv: list[str], timeout: int = 120) -> tuple[int | None, str]:
    """道具を呼び、(終了の値, 出力) を返す。呼べない時は (None, 理由)。"""
    try:
        p = run(argv, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, type(e).__name__
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def last_archive(home: str) -> str:
    names = sorted(os.path.basename(p) for p in glob.glob(os.path.join(glob.escape(home), "arh-preserve-archive", "*.tar.gz")))
    return names[-1].split(".")[0] if names else "無い"


def resume_marks(work: str) -> str:
    d = os.path.join(work, ".arh-resume")
    done = [s for s in RESUME_STEPS if os.path.isfile(os.path.join(d, s))]
    return f"{len(done)}/{len(RESUME_STEPS)}（済み：{'・'.join(done) or '無い'}）"


# v0.7.3（#1 F 7681519380）：作業の木の読むだけの一覧と、守りつきの消し。6 つの判定（#263 C で無視された物を足した）のどれかが当たる木は「残す」で、消しは断る
# （--force は作らない）。ほかの役割の木は読むだけ（git は --no-optional-locks）。消すのは、持ち主が自分の木だけ。
def git_r(run: Callable[..., Any], repo: str, *args: str, timeout: int = 60) -> tuple[int | None, str]:
    return call(run, ["git", "--no-optional-locks", "--no-replace-objects", "-C", repo, *args], timeout=timeout)


def worktrees_of(run: Callable[..., Any], clone: str) -> list[dict[str, str]]:
    """クローンの作業の木（主の木を除く）：[{path, branch, head}]。"""
    code, text = git_r(run, clone, "worktree", "list", "--porcelain")
    if code != 0:
        return []
    trees, cur = [], {}
    for line in text.splitlines() + [""]:
        if not line.strip():
            if cur:
                trees.append(cur)
            cur = {}
            continue
        k, _, v = line.partition(" ")
        cur[k] = v
    out = []
    for t in trees[1:]:                                           # 1 つ目は主の木
        out.append({"path": t.get("worktree", ""), "head": t.get("HEAD", ""),
                    "branch": t.get("branch", "").replace("refs/heads/", "")})
    return out


def repo_slug(run: Callable[..., Any], clone: str) -> str | None:
    code, url = git_r(run, clone, "remote", "get-url", "origin")
    m = re.search(r"github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?\s*$", url or "") if code == 0 else None
    return m.group(1) if m else None


def pr_state(run: Callable[..., Any], clone: str, tree: dict[str, str]) -> tuple[str, bool]:
    """(PR の状態の語, 消してよい側か)。切り離した head は、main の祖先なら消してよい側。読めなければ「読めない」で残す側。"""
    if not tree["branch"]:
        code, _ = git_r(run, clone, "merge-base", "--is-ancestor", tree["head"], "origin/main")
        return ("切り離した head・main に在る", True) if code == 0 else ("切り離した head・main に無い", False)
    slug = repo_slug(run, clone)
    if not slug:
        return "読めない（remote の形）", False
    owner = slug.split("/")[0]
    code, text = call(run, ["gh", "api", f"repos/{slug}/pulls?state=all&head={owner}:{tree['branch']}&per_page=100"])
    try:
        prs = json.loads(text) if code == 0 else None
    except ValueError:
        prs = None
    if not isinstance(prs, list):
        return "読めない（GitHub）", False
    if not prs:
        return "PR 無し", False
    p = max(prs, key=lambda x: x.get("number", 0))
    if p.get("merged_at"):
        return f"#{p.get('number')} マージ済み", True
    if p.get("state") == "closed":
        return f"#{p.get('number')} 閉じた", True
    return f"#{p.get('number')} 開いている", False


def procs_inside(path: str, proc: str = "/proc") -> int:
    """作業の場所（cwd）がその木の中に在る処理の数。"""
    root, n = os.path.realpath(path), 0
    try:
        pids = [d for d in os.listdir(proc) if d.isdigit()]
    except OSError:
        return -1
    for d in pids:
        try:
            cwd = os.path.realpath(os.readlink(os.path.join(proc, d, "cwd")))
        except OSError:
            continue
        if cwd == root or cwd.startswith(root + os.sep):
            n += 1
    return n


def jobs_inside(path: str, work: str, proc: str = "/proc") -> int:
    """流れているジョブ（研究のリポジトリの job_state.py の印：job.json の cwd がその木の中・exit の印が無い・処理が生きている）の数。"""
    root, n = os.path.realpath(path), 0
    for jf in glob.glob(os.path.join(work, "session-*", "**", "job.json"), recursive=True):
        d = os.path.dirname(jf)
        try:
            with open(jf, encoding="utf-8") as f:
                meta = json.load(f)
        except (OSError, ValueError):
            continue
        cwd = os.path.realpath(str(meta.get("cwd") or ""))
        if not (cwd == root or cwd.startswith(root + os.sep)) or os.path.exists(os.path.join(d, "exit")):
            continue
        if os.path.exists(os.path.join(proc, str(meta.get("pid")))):
            n += 1
    return n


def judge_tree(run: Callable[..., Any], clone: str, tree: dict[str, str], work: str, proc: str = "/proc") -> tuple[bool, list[str]]:
    """(消してよい候補か, 理由の語)。6 つの判定：PR の状態・commit していない変更・無視された物（__pycache__・.pytest_cache・*.pyc を除く）・push していない commit・中の処理・流れているジョブ。"""
    why, ok = [], True
    st, pr_ok = pr_state(run, clone, tree)
    why.append(st)
    ok &= pr_ok
    code, dirty = git_r(run, tree["path"], "status", "--porcelain")
    if code != 0:
        why.append("変更を読めない"); ok = False
    elif dirty.strip():
        why.append(f"commit していない変更 {len(dirty.strip().splitlines())}"); ok = False
    # #263 C 7689587690：.gitignore された物（npz・出力など）は status --porcelain に出ず、git worktree remove は強制なしでも
    # 黙って消す。作り直せる物（__pycache__・.pytest_cache・*.pyc：#263 E 7689617274）だけを除き、無視された物が在れば残す
    code, ign = git_r(run, tree["path"], "status", "--porcelain", "--ignored")
    keep_ign = [l[3:] for l in ign.splitlines() if l.startswith("!! ")
                and not (l[3:].rstrip("/").endswith(".pyc") or {"__pycache__", ".pytest_cache"} & set(l[3:].rstrip("/").split("/")))] if code == 0 else None
    if keep_ign is None:
        why.append("無視された物を読めない"); ok = False
    elif keep_ign:
        why.append(f"無視された物（.gitignore。出力など）{len(keep_ign)}"); ok = False
    code, un = git_r(run, tree["path"], "rev-list", "--count", "HEAD", "--not", "--remotes")
    if code != 0 or not un.strip().isdigit():
        why.append("push していない commit を読めない"); ok = False
    elif int(un) > 0:
        why.append(f"push していない commit {int(un)}"); ok = False
    n = procs_inside(tree["path"], proc)
    if n != 0:
        why.append("中の処理を読めない" if n < 0 else f"中に作業の場所を持つ処理 {n}"); ok = False
    j = jobs_inside(tree["path"], work, proc)
    if j:
        why.append(f"流れているジョブ {j}"); ok = False
    return ok, why


def role_clones(work: str, role: str) -> list[str]:
    base = os.path.join(work, f"session-{role}")
    return sorted(d for d in glob.glob(os.path.join(base, "*")) if os.path.isdir(os.path.join(d, ".git")))


G_HOOK = os.path.join(HERE, "research_hooks", "g_pre_push.sh")     # #266：G の研究のクローンのフックの版（中身は #427 の物のまま）
RESEARCH_REPO = re.compile(r"[/:]t0m0h1r0/(ccd-two-phase|basilisk-cupy)(\.git)?$")


def _sha_file(path: str) -> str | None:
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


def g_hook_rows(a: argparse.Namespace, run: Callable[..., Any], out) -> int:
    """#266：G の研究のリポジトリのクローンごとに、.git/hooks/pre-push が版の物（research_hooks/g_pre_push.sh）と同じか。
    読むだけ（直さない・置かない）。返す：外れの数。クローンが無い時も外れ（技術の層が無い）。"""
    want = _sha_file(G_HOOK)
    print("== G の研究のクローンの push の前のフック（読むだけ。#266・研究 #427：枝ごとの場所・main・削除・巻き戻しを止める層）", file=out)
    bad = n = 0
    for clone in [c for r in TEAM.duty("tools") for c in role_clones(a.work, r)]:
        code, url = call(run, ["git", "--no-optional-locks", "-C", clone, "config", "--get", "remote.origin.url"])
        if code != 0 or not RESEARCH_REPO.search(url.strip()):
            continue
        n += 1
        code, hooks = call(run, ["git", "--no-optional-locks", "-C", clone, "rev-parse", "--git-path", "hooks"])
        hp = os.path.join(clone, hooks.strip(), "pre-push") if code == 0 and hooks.strip() else None
        got = _sha_file(hp) if hp and not os.path.islink(hp) else None
        exe = bool(hp) and os.path.isfile(hp) and os.access(hp, os.X_OK)
        if want is None:
            word = "止まる：版のフックが読めない"
        elif got is None:
            word = "止まる：フックが無い（リンクも無いと数える）"
        elif got != want:
            word = "止まる：フックが版の物と違う"
        elif not exe:
            word = "止まる：フックに実行の権限が無い"
        else:
            word = "版と同じ"
        bad += word != "版と同じ"
        print(f"   - {clone}：{word}", file=out)
    if n == 0:
        bad += 1
        print("   - 止まる：G の研究のリポジトリのクローンが見つからない", file=out)
    print(f"== G のフック：外れ {bad}（外れの時は、版の {os.path.relpath(G_HOOK, os.path.dirname(os.path.dirname(HERE)))} を"
          " G のクローンに置き直す。push はしない）", file=out)
    return bad


def tree_rows(a: argparse.Namespace, run: Callable[..., Any], out, proc: str = "/proc") -> int:
    print(f"== 作業の木（役割 {a.role}。読むだけ。消すのは持ち主が `arh_env.py --work <作業> worktree-rm --role {a.role} <木>`）",
          file=out)
    cand = keep = 0
    for clone in role_clones(a.work, a.role):
        for t in worktrees_of(run, clone):
            ok, why = judge_tree(run, clone, t, a.work, proc)
            cand += ok
            keep += not ok
            print(f"   - [{'消してよい候補' if ok else '残す'}] {t['path']}（{t['branch'] or t['head'][:7]}）：{'・'.join(why)}", file=out)
    print(f"== 作業の木：消してよい候補 {cand}・残す {keep}", file=out)
    return 0


def status(a: argparse.Namespace, run: Callable[..., Any], out, home: str) -> int:
    w = ["--work", a.work]
    rows = [("環境の印", tool("envmark.py", *w, "status"), {0, 2, 3, 4}),
            ("役割の状態", tool("role.py", *w, "status"), {0}),
            ("push の前の門と pin", tool("restore.py", *w, "--opt", a.opt, "--check-gates"), {0, 1}),
            ("待ちの記録", tool("waits.py", *w, "check"), {0, 1})]
    unread = 0
    for name, argv, readable in rows:
        code, text = call(run, argv)
        ok = code is not None and code in readable
        unread += not ok
        print(f"== {name}（終了 {code if code is not None else '呼べない'}）" + ("" if ok else "：読めない"), file=out)
        for line in text.strip().splitlines()[-12:]:
            print("   " + line, file=out)
    print(f"== 最後の保全の書庫のファイル：{last_archive(home)}", file=out)
    print(f"== 再開の段の印：{resume_marks(a.work)}", file=out)
    if getattr(a, "role", None):
        tree_rows(a, run, out)
        if a.role in TEAM.duty("tools"):
            g_hook_rows(a, run, out)
    return 1 if unread else 0


HARNESS = "t0m0h1r0/ai-research-harness"


def version_rows(a: argparse.Namespace, run: Callable[..., Any], home: str, head: str) -> list[tuple[str, bool | None, str, str]]:
    """4 つの版の見分けの行（#328）。通ったの None は「知らせ」（外れに数えない）。head は共有の写しの版（読めなければ ""）。"""
    rows: list[tuple[str, bool | None, str, str]] = []
    tool_dir = os.path.join(a.opt, "arh-tool")
    code, text = call(run, tool("release_check.py"), timeout=300)
    lines = text.strip().splitlines()
    T = lines[-1] if code == 0 and lines and re.fullmatch(r"[0-9a-f]{40}", lines[-1]) else ""
    if T:
        m = re.search(r"流す版：(v[0-9.]+)", lines[0])
        seen = f"リリース {m.group(1) if m else '?'}（{T[:7]}）・写し {head[:7] or '読めない'}" + ("" if head == T else "：更新漏れ")
    else:
        seen = "最新のリリースを読めない：" + (lines[0][:80] if lines else "出力が無い")
    rows.append(("最新のリリース ＝ 共有の写し", bool(T) and head == T, seen,
                 f"python3 -I {HERE}/arh_env.py --work {a.work} update（承認の後に人が流す）"))
    off = []
    for name in ("session_start.py", "no_wait.py"):
        got = _sha_file(os.path.join(a.opt, "arh-hooks", name))
        if got is None or got != _sha_file(os.path.join(tool_dir, "tools", "ops", "hooks", name)):
            off.append(name)
    rows.append(("hook の写し ＝ 共有の写し", not off, "違う・無い：" + "・".join(off) if off else "同じ（session_start.py・no_wait.py）",
                 f"hook の写しを置き直す承認済みの文を {TEAM.title(TEAM.lead('merge'))} に聞く（session_start.py は team.py hook）"))
    place = _roles.place_of(a.work) or _roles.place_of(os.path.join(home, "team"))
    if place:
        team_py = os.path.join(tool_dir, "tools", "ops", "team.py")
        code, text = call(run, [sys.executable, "-I", team_py, "check", place])
        rows.append(("場所の写し（team.py check）", code == 0, (text.strip().splitlines() or ["読めない"])[-1][:120],
                     f"python3 -I {team_py} fix {place}（人が流す）"))
    else:
        rows.append(("場所の写し（team.py check）", None, "新しい体制の場所が無い（照らしていない）", ""))
    code, text = call(run, ["gh", "api", f"repos/{HARNESS}/compare/{head}...main", "--jq", ".ahead_by"]) if head else (None, "")
    ahead = text.strip() if code == 0 and text.strip().isdigit() else ""
    rows.append(("main は写しの何 commit 先か", None, f"{ahead} commit 先" if ahead else "読めない", ""))
    return rows


def doctor(a: argparse.Namespace, run: Callable[..., Any], out, home: str) -> int:
    rows: list[tuple[str, bool | None, str, str]] = []          # (項目, 通った, 読んだ物, 次に流す命令)
    code, _ = call(run, tool("restore.py", "--work", a.work, "--opt", a.opt, "--check-gates"))
    rows.append(("push の前の門と pin（全てのクローン）", code == 0, f"終了 {code}",
                 f"python3 -I {HERE}/restore.py --work {a.work} --check-gates（門の無いクローンは、その持ち主が門を置く）"))
    tool_dir = os.path.join(a.opt, "arh-tool")
    c1, head = call(run, ["git", "--no-optional-locks", "--no-replace-objects", "-C", tool_dir, "rev-parse", "HEAD"])
    try:
        with open(os.path.join(a.opt, "arh-tool-local", "pin"), encoding="utf-8") as f:
            pin = f.read().strip()
    except OSError:
        pin = ""
    same = c1 == 0 and re.fullmatch(r"[0-9a-f]{40}", head.strip() or "") is not None and head.strip() == pin
    rows.append(("共有の写しの版 ＝ pin", same, f"写し {head.strip()[:7] or '読めない'}・pin {pin[:7] or '読めない'}",
                 "共有の写しと pin を一緒に替える承認済みの文（#231 の型）を B に聞く"))
    c2, dirty = call(run, ["git", "--no-optional-locks", "--no-replace-objects", "-C", tool_dir, "status", "--porcelain"])   # 共有の写しの index を書かない
    rows.append(("共有の写しに手の変更が無い", c2 == 0 and not dirty.strip(), "無い" if c2 == 0 and not dirty.strip() else "在る・読めない",
                 "共有の写しを手で替えない。替わっていたら B に 1 行"))
    c3, _ = call(run, ["gh", "auth", "status"])
    rows.append(("gh のログイン", c3 == 0, "済み" if c3 == 0 else "無い・読めない（値は出さない）",
                 "gh auth login --hostname github.com --git-protocol https --web（端末で。人の操作）"))
    try:
        has, ver = True, engines.first().version(engines.Source(run=run))
    except engines.Trouble as e:
        has, ver = getattr(e, "seen", None) == "", "読めない"          # 命令は通ったが出力が空の時は、今までどおり外れに数えない
    rows.append(("Claude Code", has, ver[:40],
                 "bootstrap.sh の段 2（版を固定した入れ方）"))
    c5, mark = call(run, tool("envmark.py", "--work", a.work, "status"))
    rows.append(("環境の印", c5 == 0, {0: "この環境が書いてよい", 2: "別の環境を指す", 3: "印が無い", 4: "この環境が手放した"}.get(
        c5 if c5 is not None else -1, "読めない"), f"python3 -I {HERE}/envmark.py --work {a.work} status（別の環境を指す時は、"
                                                  "その環境が止まった事を人が確かめてから claim）"))
    for r in TEAM.current:                          # 前の役の紙は、書く人が居ないので見ない
        c6, _ = call(run, tool("memo.py", "--work", a.work, "check", r))
        rows.append((f"作業の紙（{r.upper()}）", c6 == 0, f"終了 {c6}", f"役割 {r.upper()} が作業の紙を書く（memo.py template）"))
    h = head.strip() if c1 == 0 and re.fullmatch(r"[0-9a-f]{40}", head.strip()) else ""
    rows += version_rows(a, run, home, h)
    print("| 項目 | 結果 | 読んだ物 |", file=out)
    print("| --- | --- | --- |", file=out)
    for name, ok, seen, _ in rows:
        print(f"| {name} | {'知らせ' if ok is None else '通った' if ok else '外れ'} | {seen} |", file=out)
    bad = [(n, nxt) for n, ok, _, nxt in rows if ok is False]
    for n, nxt in bad:
        print(f"== 次に流す命令（{n}）：{nxt}", file=out)
    print(f"== 外れ：{len(bad)}", file=out)
    return 1 if bad else 0


def backup(a: argparse.Namespace, run: Callable[..., Any], out, home: str) -> int:
    """手で保全を取る：preserve.py を呼ぶだけ（B 7528305697 の小さい足し）。定期の起動の一覧は --triggers で渡せる。"""
    argv = tool("preserve.py", "--work", a.work) + (["--triggers", a.triggers] if a.triggers else [])
    code, text = call(run, argv, timeout=1800)
    out.write(text if text.endswith("\n") or not text else text + "\n")
    if code != 0:
        print(f"== 次に流す命令：止まった行を読み、直してから python3 -I {HERE}/arh_env.py --work {a.work} backup をもう一度"
              "（保全は追記だけ。もう一度流しても、前の写しは替わらない）", file=out)
    return 0 if code == 0 else 1


def readers(work: str) -> tuple[list[str], list[str]]:
    """共有の写しと pin を読む物の一覧（F の決め：update は、読む物の一覧を出力に出す）と、読めなかった所。中身でなく数と種類だけ。
    作業の場所が読めない・門の場所が在るのに読めない時は、読めなかった所に並べる（数えずに先へ進まない：#245 C 7529064220 の 1）。"""
    hooks: dict[str, int] = {}
    bad: list[str] = []
    if not os.path.isdir(work):
        return [], [f"作業の場所が読めない（{os.path.basename(work)}）"]
    places = [os.path.join(work, "basilisk-cupy")] + sorted(
        os.path.join(work, d, r) for d in (os.listdir(work) if os.path.isdir(work) else [])
        if re.fullmatch(r"session-[a-z]", d) and os.path.isdir(os.path.join(work, d)) for r in os.listdir(os.path.join(work, d)))
    for c in places:
        for h in ("pre-push", "pre-commit"):
            p = os.path.join(c, ".git", "hooks", h)
            if not os.path.lexists(p):
                continue
            try:
                if not os.path.isfile(p) or os.path.islink(p):
                    raise OSError("通常のファイルでない")
                with open(p, encoding="utf-8", errors="replace") as f:
                    if "arh-tool" in f.read():
                        hooks[h] = hooks.get(h, 0) + 1
            except OSError:
                bad.append(f"{os.path.relpath(c, work)} の {h}")
    return [f"クローンの {h} の門・検査：{n}" for h, n in sorted(hooks.items())] + [
        "各役割が手で流す道具（漏えいの検査・待ちの記録・Meter）：全ての役割"], bad


def update(a: argparse.Namespace, run: Callable[..., Any], out, home: str) -> int:
    """共有の写しと pin を、一緒に、承認済みのリリースの版へ替える（#231 の文の本体を関数にした物。守りは同じ）。
    版は release_check.py が照らした物だけ（最新のリリースか --tag）。替える前の写しと pin が同じ版で、写しに手の変更が無い時
    だけ進む。替えた後に、pin ＝ 写しの版 ＝ 承認の版・写しに変更なし・門の本体が空の push で通る事を読み、どれかが通らなければ
    替える前に戻して止まる（戻した事も読む）。"""
    A, L = os.path.join(a.opt, "arh-tool"), os.path.join(a.opt, "arh-tool-local")
    pinf = os.path.join(L, "pin")
    g = lambda *x: call(run, ["git", "--no-optional-locks", "-C", A, *x], timeout=300)
    code, text = call(run, tool("release_check.py", *(["--tag", a.tag] if a.tag else [])), timeout=300)
    lines = text.strip().splitlines()
    if code != 0 or not lines or not re.fullmatch(r"[0-9a-f]{40}", lines[-1]):
        print((lines[0] if lines else "=== 承認済みのリリースを読めない ===") + "（何も替えていない）", file=out)
        return 1
    T = lines[-1]
    print(lines[0], file=out)
    rows, bad = readers(a.work)
    for r in rows:
        print(f"== 読む物：{r}", file=out)
    if bad:
        print("=== 止めた：読む物の一覧が読めない所が在る（" + "・".join(bad) + "）。何も替えていない ===", file=out)
        return 1
    cg, cgout = call(run, tool("restore.py", "--work", a.work, "--opt", a.opt, "--check-gates"))
    if cg != 0:                                                  # そろわなければ止まる（F 7528277904 の 2）：門の無いクローンが在る
        print("=== 止めた：門の無い・使われないクローンが在るか、pin がそろわない（restore.py --check-gates の終了 "
              f"{cg}）。何も替えていない ===", file=out)
        for line in cgout.strip().splitlines()[-5:]:
            print("   " + line, file=out)
        return 1
    c1, head = g("rev-parse", "HEAD")
    c2, dirty = g("status", "--porcelain")
    try:
        with open(pinf, encoding="utf-8") as f:
            P = f.read().strip()
    except OSError:
        P = ""
    H = head.strip()
    if c1 != 0 or c2 != 0 or not re.fullmatch(r"[0-9a-f]{40}", H):
        print("=== 止めた：共有の写しを読めない（何も替えていない） ===", file=out)
        return 1
    if dirty.strip():
        print("=== 止めた：写しに手の変更が在る（何も替えていない） ===", file=out)
        return 1
    if H == T and P == T:
        print(f"== 既に写しも pin も {T[:7]}（何も替えていない）", file=out)
        return 0
    if H != P:
        print(f"=== 止めた：思っていない状態（写し {H[:7]}・pin {P[:7] or '無い'}。何も替えていない） ===", file=out)
        return 1
    print(f"== 替える前：写し {H[:7]}・pin {P[:7]}", file=out)

    def put_pin(v: str) -> bool:
        tmp = f"{pinf}.new-{os.getpid()}"
        try:
            with open(tmp, "x", encoding="utf-8") as f:
                f.write(v + "\n")
            os.chmod(tmp, 0o644)
            os.replace(tmp, pinf)                                # 半分だけ書かれた pin を、門が読まない
            return True
        except OSError:
            if os.path.exists(tmp):
                os.unlink(tmp)
            return False

    def gate_ok() -> bool:
        env = {**os.environ, "ARH_TOOL": A, "ARH_TOOL_LOCAL": L}
        try:
            p = run(["sh", os.path.join(A, "arh", "hooks", "pre-push"), "origin", "none"], cwd=A, env=env,
                    stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300)
        except (OSError, subprocess.TimeoutExpired):
            return False
        return p.returncode == 0

    if g("fetch", "-q", "origin", T)[0] != 0:
        print("=== 止めた：承認の版を取れない（何も替えていない） ===", file=out)
        return 1
    if g("merge-base", "--is-ancestor", H, T)[0] != 0:          # 下がる向き・枝の違う版へは替えない（#245 C 7529064220 の 2）
        print(f"=== 止めた：承認の版 {T[:7]} は、今の版 {H[:7]} の後の版でない（下がる向きの更新はしない。要る時は B に）。"
              "何も替えていない ===", file=out)
        return 1
    ok = g("checkout", "-q", T)[0] == 0 and put_pin(T)
    if ok:
        c3, now = g("rev-parse", "HEAD")
        c4, d2 = g("status", "--porcelain")
        try:
            with open(pinf, encoding="utf-8") as f:
                ok = f.read().strip() == T and now.strip() == T and c3 == 0 and c4 == 0 and not d2.strip() and gate_ok()
        except OSError:
            ok = False
    if ok:
        print(f"== 替えた：写しも pin も {T[:7]}。push の前の門（写しの版＝pin・写しに変更なし・漏えいの検査が動く）を、"
              "門の本体で流して通った", file=out)
        return 0
    g("checkout", "-q", H)
    put_pin(P)
    c5, back = g("rev-parse", "HEAD")
    try:
        with open(pinf, encoding="utf-8") as f:
            pin_back = f.read().strip()
    except OSError:
        pin_back = ""
    if back.strip() == H and pin_back == P:
        print(f"=== 止めた：替えた後の確かめが通らないので、替える前（写し {H[:7]}・pin {P[:7]}）に戻した。上の行を B に ===", file=out)
    else:
        print("=== 止めた：戻した事も確かめられない。上の行を全て B に ===", file=out)
    return 1


_B = TEAM.lead("user")
_P, _K = TEAM.title(TEAM.lead("user")), TEAM.title(TEAM.lead("merge"))
STEP_WHO = {"old-triggers-off": (f"{_P} か {_K}", "**印を取る前に**、古い環境の定期の起動を無効にする（会話の中の道具。印の前の会話は、これのほかは読み取りだけ）"),
             "roster": (_P, "会話の識別の表（記憶の session-id-roster）を、新しい会話の識別に替える"),
             "triggers": (_K, "定期の起動を、保全の写しの一覧（triggers.json）から作り直す"),
             "notices": (_K, "役割の間の知らせ：新しい識別へ 1 行ずつ送り、届いた事を読む"),
             "first-work": (_K, "各役割の最初の作業の妥当さ：新しい会話の 7 つの答えを、その時刻の GitHub と照らす")}


def start_text(role: str, claimed: bool = True) -> str:
    """claimed：印がこの環境を指すか（#255 C 7535702644 の 2：印の前の会話に「印を取った後」と言わない）。"""
    x = role.upper()
    head = (f"あなたは役割 {x}。作業の場所の共通の決まり（CLAUDE.md）と、{TEAM.reading(role)}"
            f"読み、自分の記憶と作業の紙を読み、自分のキュー（GitHub の owner:{role}・needs:{role}、PR を含む）を確かめ、"
            "基盤のリポジトリの docs/v0.5-handover-questions.md の 7 つに、最初の応答で番号を付けて答えてください。")
    if claimed:
        return head + "これは環境の再開の後の最初の会話で、印はこの環境が取っています。答えた後、7 の 1 手から仕事を続けてください。"
    return head + ("これは環境の再開の途中の会話で、**印はまだ取っていません**。GitHub に書かない・push しない・ほかの会話に送らない"
                   "（読み取りだけ）。頼まれた時だけ、古い環境の定期の起動を無効にし、その後は次の指示を待ってください。")


def marks_dir_ok(d: str) -> bool:
    """印の場所が、リンクでない、ふつうのディレクトリか（#255 E 7535717658 の 2）。"""
    try:
        return stat.S_ISDIR(os.lstat(d).st_mode)
    except OSError:
        return False


def mark(a: argparse.Namespace, run: Callable[..., Any], out, home: str) -> int:
    """再開の段の印（G 7528415004 の 2）：済んだ段を <作業>/.arh-resume/<段> に時刻で残す。既に在れば何もしない（重ねない）。"""
    if a.step not in RESUME_STEPS:
        print("=== 止めた：段は " + "・".join(RESUME_STEPS) + " のどれか ===", file=out)
        return 1
    d = os.path.join(a.work, ".arh-resume")
    if not os.path.lexists(d):
        os.mkdir(d, 0o700)
        os.chmod(d, 0o700)                                    # umask に依らず 0700
    if not marks_dir_ok(d):                                  # #255 E の 2：リンク・ファイルの先に書かない
        print("=== 止めた：.arh-resume がふつうのディレクトリでない（リンクなど）。何も書いていない ===", file=out)
        return 1
    p = os.path.join(d, a.step)
    import datetime as _dt
    try:
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        print(f"== 既に済んでいる：{a.step}（何も替えていない）", file=out)
        return 0
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(_dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") + "\n")
    os.chmod(p, 0o600)
    print(f"== 印を置いた：{a.step}（{resume_marks(a.work)}）", file=out)
    return 0


def resume(a: argparse.Namespace, run: Callable[..., Any], out, home: str) -> int:
    """再開の示す段（R1 の resume、G 7528415004 の 1・2、B 7528598112 の S2）。**読むだけ**：印・門を読み、次に流す命令と、
    claude.ai で開く会話（題・始めの文）と、再開の段の残りを順に示す。印を取る・役割を起こす・定期の起動を替えるは、ここでは
    しない（人か B・F の会話が、示された命令で行う）。古い環境が「届かない」時は、人が止まった事を確かめるまで先へ進まない。"""
    code, text = call(run, tool("envmark.py", "--work", a.work, "status"))
    print(f"== 1 環境の印（envmark.py status の終了 {code}）", file=out)
    for line in text.strip().splitlines()[-4:]:
        print("   " + line, file=out)
    if code not in (0, 2, 3, 4):                             # #255 E 7535717658 の 1：知らない終了（None・1・5・127・−9…）は読めない
        print("=== 止めた：印が読めない（網・認証を確かめて、もう一度） ===", file=out)
        return 1
    if code == 4:
        print("=== 止めた：この環境は印を手放している。次の環境で取る（envmark.py 冒頭の説明の claim の項） ===", file=out)
        return 1
    if code == 2:
        if a.old == "unreachable":
            print("=== 止めた：古い環境が「届かない」。古い入れ物が止まった事を人が確かめるまで、印を取らない"
                  "（確かめたら --old stopped で流し直す） ===", file=out)
            return 1
        if a.old not in ("stopped", "vanished"):
            print("=== 止めた：印が別の環境を指す。古い環境の状態を --old stopped|vanished|unreachable で答えて、流し直す ===",
                  file=out)
            return 1
    claimed = code == 0
    md = os.path.join(a.work, ".arh-resume")
    if os.path.lexists(md) and not marks_dir_ok(md):
        print("=== 止めた：.arh-resume がふつうのディレクトリでない（リンクなど）。済んだ段を読まない ===", file=out)
        return 1
    done = set(os.listdir(md)) if os.path.lexists(md) else set()
    if not claimed:
        # #255 C 7535702644 の 1：claim の申告（--old-stopped＝古い環境の役割を止め、定期の起動を無効にした）の前に、
        # 古い定期の起動の無効化を済ませる（B 7528598112 の S2 の順）。済むまでは claim の命令を示さない
        if "old-triggers-off" not in done:
            print(f"== 次（印の前）：{_P} か {_K} の会話を 1 つ開き（下の始めの文。読み取りだけ）、古い環境の定期の起動を無効にしてもらう。"
                  f"済んだら python3 -I {HERE}/arh_env.py --work {a.work} mark old-triggers-off を流し、resume を流し直す", file=out)
            print(f"   - 題「[{_P}]」・作業の場所 session-{_B}・始めの文：{start_text(_B, False)}", file=out)
            print("=== 待つ：古い定期の起動の無効化（old-triggers-off）の印が無い ===", file=out)
            return 0
        frm = "<上の行の前の環境の名>" if code == 2 else "none"
        print(f"== 次に流す命令（人）：python3 -I {HERE}/envmark.py --work {a.work} claim --from {frm} --old-stopped"
              "（古い環境の役割を止めた事を人が確かめてから。定期の起動の無効化は済んでいる）", file=out)
        print("=== 待つ：印を取ってから、resume を流し直す（役割の会話を開くのは、印の後） ===", file=out)
        return 0
    else:
        print("== 印は、この環境を指している（取る段は済んでいる）", file=out)
    cg, _ = call(run, tool("restore.py", "--work", a.work, "--opt", a.opt, "--check-gates"))
    print(f"== 2 push の前の門と pin（--check-gates の終了 {cg}）", file=out)
    if cg != 0:
        print(f"=== 止めた：門か pin がそろわない。python3 -I {HERE}/arh_env.py --work {a.work} doctor で外れを読む ===", file=out)
        return 1
    print(f"== 3 claude.ai で開く会話（{_P}、次に {_K}。残りはこの 2 役が起こすか、人が 1 つずつ開く。開いたら、最初の答えを見てから次へ）",
          file=out)
    for r in TEAM.start_order():
        print(f"   - 題「[{TEAM.title(r)}]」・作業の場所 session-{r}・始めの文：{start_text(r, claimed)}", file=out)
    print(f"== 4 再開の段（新しい {_P}・{_K} の会話が行い、済んだら arh_env.py mark <段>。印を取るまでは読み取りだけ：始めの文の指示で、"
          "機械の保証ではない）", file=out)
    for st in RESUME_STEPS:
        who, what = STEP_WHO[st]
        print(f"   - [{'済み' if st in done else '残り'}] {st}（{who}）：{what}", file=out)
    print(f"== 再開の段の印：{resume_marks(a.work)}", file=out)
    return 0


def worktree_rm(a: argparse.Namespace, run: Callable[..., Any], out, home: str, proc: str = "/proc") -> int:
    """守りつきの消し：持ち主が自分の木だけ。6 つの判定のどれかが当たれば断る（強制の引数は作らない）。"""
    target = os.path.realpath(a.path)
    for clone in role_clones(a.work, a.role):
        for t in worktrees_of(run, clone):
            if os.path.realpath(t["path"]) != target:
                continue
            ok, why = judge_tree(run, clone, t, a.work, proc)
            if not ok:
                print(f"=== 断った：{t['path']} は残す（{'・'.join(why)}）。何も消していない ===", file=out)
                return 1
            code, text = git_r(run, clone, "worktree", "remove", t["path"])
            if code != 0:
                print(f"=== 断った：git が消さなかった（終了 {code}）。{text.strip()[-200:]} ===", file=out)
                return 1
            print(f"== 消した：{t['path']}（{'・'.join(why)}）", file=out)
            return 0
    print(f"=== 断った：{a.path} は役割 {a.role} のクローンの作業の木でない（ほかの役割の木・主の木は消さない）。何も消していない ===",
          file=out)
    return 1


def main(argv: list[str] | None = None, run: Callable[..., Any] = subprocess.run, out=sys.stdout,
         home: str | None = None) -> int:
    ap = argparse.ArgumentParser(prog="arh_env.py")
    ap.add_argument("--work", default=_roles.work_home())
    ap.add_argument("--opt", default="/opt")
    sub = ap.add_subparsers(dest="cmd", required=True)
    stp = sub.add_parser("status", help="環境の状態を段ごとに並べる（読むだけ）")
    stp.add_argument("--role", choices=tuple(ROLES), help="その役割の作業の木の一覧も出す（v0.7.3）")
    wr = sub.add_parser("worktree-rm", help="守りつきの作業の木の消し（自分の木だけ。5 つの判定のどれかが当たれば断る）")
    wr.add_argument("--role", required=True, choices=tuple(ROLES))
    wr.add_argument("path")
    sub.add_parser("doctor", help="前提の確かめと、外れた所の次の命令（読むだけ）")
    bk = sub.add_parser("backup", help="手で保全を取る（preserve.py を呼ぶだけ）")
    bk.add_argument("--triggers", help="定期の起動の一覧（list_triggers の結果のファイル）")
    up = sub.add_parser("update", help="共有の写しと pin を一緒に、承認済みのリリースの版へ替える（守りは #231 の文と同じ）")
    up.add_argument("--tag", help="替える先のタグ（無ければ最新のリリース）")
    mk = sub.add_parser("mark", help="再開の段の印を置く（済んだ段。既に在れば何もしない）")
    mk.add_argument("step")
    rs = sub.add_parser("resume", help="再開の示す段（読むだけ：印・門を読み、次の命令・開く会話・再開の段の残りを示す）")
    rs.add_argument("--old", choices=("stopped", "vanished", "unreachable"), help="古い環境の状態（印が別の環境を指す時に要る）")
    a = ap.parse_args(argv)
    a.work, a.opt = os.path.abspath(a.work), os.path.abspath(a.opt)
    home = home or os.path.expanduser("~")
    return {"status": status, "doctor": doctor, "backup": backup, "update": update, "mark": mark,
            "resume": resume}[a.cmd](a, run, out, home)


if __name__ == "__main__":
    sys.exit(main())
