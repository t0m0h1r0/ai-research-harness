"""PR の試験を、役割のトークンを外して流す（K4-1：harness #20。C 7367214791・7367160445 の軽微 3、E 7367212144）。

**これは隔離ではない（C の #155 の重要 1）**：試験のコードは役割の利用者で動くので、同じ利用者の親のプロセスの環境
（`/proc/<親>/environ`：役割のトークン）と、役割のホームの Claude の認証情報を読める。環境から外すのは、うっかり
漏らすことへの衛生だけで、**悪意のある試験のコードを閉じ込めない**。悪意を想定する PR のコードの実行には、別の OS の
利用者・ホームを見せない・通信を切る、の隔離が要る（未実装）。

役割の Claude は、許可の一覧の `Bash(arh pr-test:*)` だけで、この命令を呼ぶ（生の `pytest`・自分の台本は許さない）。
- 役割の利用者（`arh-<役割>`）で動く。自分の作業の場所のクローン（`<deploy.root>/<workdir>/<鍵>`）に、PR の頭を
  `refs/arh-pr-test/<番号>` として取り、**一時の作業の木**（`<workdir>/pr-test/` の下）に取り出す（PR の木の取り出しを
  包みの中で：自分のクローンの作業の木は変えない）。
- 試験は、設定 `repositories.<鍵>.test_argv` だけを、**トークンを含まない最小の環境**（`PATH`・`HOME`・`LANG`・`TMPDIR`
  をディスクの一時の場所・`PYTHONDONTWRITEBYTECODE`）で、時間の上限つき（`test_timeout`、既定 20 分。プロセスの群ごと
  止める）で流す。出力は最後の 80 行だけを出す。
- 終わったら（失敗・時間切れでも）、作業の木・参照・一時の場所を消す。
- 流す前に、PR の頭のリポジトリが同じリポジトリで（フォークでない）、作者がリポジトリの持ち主であることを GitHub で
  確かめる（C の #155 の重要 2）。外れれば何も流さずに 2。
"""

from __future__ import annotations

import os
import pwd
import re
import shutil
import signal
import subprocess
import sys
import tempfile

TAIL = 80
DEFAULT_TIMEOUT = "20min"


def role_of_user(cfg: dict, user: str | None = None) -> str | None:
    name = user or pwd.getpwuid(os.getuid()).pw_name
    r = name[len("arh-"):] if name.startswith("arh-") else None
    return r if r in cfg["roles"] else None


def _slug(url: str) -> str | None:
    m = re.fullmatch(r"https://github\.com/([\w.-]+/[\w.-]+?)(?:\.git)?", url or "")
    return m.group(1) if m else None


def pr_origin_ok(slug: str, number: str, gh=None) -> tuple[bool, str]:
    """PR の頭のリポジトリが slug と同じで、作者が slug の持ち主か（GitHub の読み取りだけ）。読めなければ偽。"""
    run = gh or (lambda args: subprocess.run(["gh", "api", *args], capture_output=True, text=True, timeout=60))
    p = run([f"repos/{slug}/pulls/{number}", "--jq",
             '[.head.repo.full_name // "", .base.repo.full_name // "", .user.login // ""] | join(" ")'])
    if p.returncode != 0:
        return False, "PR を読めない"
    parts = (p.stdout or "").split()
    if len(parts) != 3:
        return False, "PR の形が想定と違う"
    head, base, author = parts
    if head != slug or base != slug:
        return False, f"フォークか別のリポジトリからの PR（頭 {head}）"
    if author != slug.split("/")[0]:
        return False, f"作者がリポジトリの持ち主でない（{author}）"
    return True, ""


def _git(clone: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", clone, *args], capture_output=True, text=True, timeout=600)


def pr_test(cfg: dict, key: str, number: str, role: str | None = None, out=sys.stdout, gh=None) -> int:
    """0 = 試験が通った、1 = 試験が落ちた・時間切れ、2 = 呼び方・設定の誤り（何も流していない）。"""
    from .verify import seconds
    if role is None:
        role = role_of_user(cfg)
    if role is None:
        print("arh pr-test：役割の利用者で流していない（何もしていない）", file=out)
        return 2
    repo = cfg["repositories"].get(key)
    if repo is None or not repo.get("clone"):
        print(f"arh pr-test：{key} は役割のクローンの無いリポジトリ（何もしていない）", file=out)
        return 2
    argv = repo.get("test_argv")
    if not argv:
        print(f"arh pr-test：{key} に test_argv が無い（何もしていない）", file=out)
        return 2
    if not re.fullmatch(r"[1-9][0-9]{0,6}", number or ""):
        print("arh pr-test：PR の番号の形が違う（何もしていない）", file=out)
        return 2
    slug = _slug(repo.get("url", ""))
    ok, why = pr_origin_ok(slug, number, gh) if slug else (False, "リポジトリの URL の形が違う")
    if not ok:
        print(f"arh pr-test：流さない：{why}（何もしていない）", file=out)
        return 2
    wd = os.path.join(cfg["deploy"]["root"], cfg["roles"][role]["workdir"])
    clone = os.path.join(wd, key)
    if not os.path.isdir(os.path.join(clone, ".git")):
        print(f"arh pr-test：{key} のクローンが無い（何もしていない）", file=out)
        return 2
    base = os.path.join(wd, "pr-test")
    os.makedirs(base, mode=0o700, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix=f"{key}-{number}-", dir=base)
    ref = f"refs/arh-pr-test/{number}"
    src = os.path.join(tmp, "src")
    try:
        p = _git(clone, "fetch", "--no-tags", "--quiet", "origin", f"+refs/pull/{number}/head:{ref}")
        if p.returncode != 0:
            print(f"arh pr-test：PR #{number} の頭を取れない（終了 {p.returncode}）", file=out)
            return 2
        p = _git(clone, "worktree", "add", "--detach", "--quiet", src, ref)
        if p.returncode != 0:
            print(f"arh pr-test：作業の木を作れない（終了 {p.returncode}）", file=out)
            return 2
        head = _git(src, "rev-parse", "HEAD").stdout.strip()
        for sub in ("home", "tmp"):
            os.makedirs(os.path.join(tmp, sub), mode=0o700)
        env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": os.path.join(tmp, "home"), "LANG": "C.UTF-8",
               "TMPDIR": os.path.join(tmp, "tmp"), "PYTHONDONTWRITEBYTECODE": "1"}   # GH_TOKEN などは渡さない
        limit = seconds(repo.get("test_timeout") or DEFAULT_TIMEOUT)
        proc = subprocess.Popen(argv, cwd=src, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                errors="replace", start_new_session=True)
        try:
            text, _ = proc.communicate(timeout=limit)
            rc, timed_out = proc.returncode, False
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            text, _ = proc.communicate()
            rc, timed_out = None, True
        lines = (text or "").splitlines()
        print(f"arh pr-test：{key}#{number} 頭 {head[:12]}、" + ("時間切れ（止めた）" if timed_out else f"終了 {rc}")
              + f"、出力 {len(lines)} 行（最後の {min(TAIL, len(lines))} 行）", file=out)
        for ln in lines[-TAIL:]:
            print(ln, file=out)
        return 0 if rc == 0 else 1
    finally:
        _git(clone, "worktree", "remove", "--force", src)
        _git(clone, "worktree", "prune")
        _git(clone, "update-ref", "-d", ref)
        shutil.rmtree(tmp, ignore_errors=True)
