#!/usr/bin/env python3
"""研究用の計算の起動だけを通す、許可の規則のための起動の道具（ユーザーの判断その 61 の 3、#145 B 7451155311）。
**限界（先に）：全ての担当が同じ GitHub の利用者で書くので、F の許可のコメントが F の会話の物かは機械では分からない
（同じアカウントの文面だけの承認）。B・F の判断に残る（B 7451543142）。**

研究のホストの利用者の設定に置く許可の 1 行は、この道具の頭の一致だけ（`Bash(python3 -I <置き場>/arh-launch.py:*)`）。
道具は、次の全てを確かめた時だけ、作業の場所の `tools/ops/job_state.py launch <仕事の置き場> -- <命令>` を流し、照らした事を
仕事の置き場の `job.json` の `launch_approved` の鍵に書く（job_state に `--commit` を渡すと、job_state が作業の場所で git を走らせるので渡さない）。
1 つでも外れたら、何も作らず、何も流さず、理由を書いて終了の値 2 で終わる。

  python3 -I arh-launch.py --approval <F の許可のコメントの番号> --cwd <作業の場所> --job <仕事の置き場>
                           --commit <40 桁> --script <台本> [--script …] [--env NAME=数 …]
                           -- <python> (-m <モジュール> | <台本>) [引数 …]

確かめ（`job_state.py launch` の `--commit`・`--script` は任意で、`--` の後ろは何でも流せる。その抜け道を塞ぐ）。
**作業の場所の中の事実（git の参照・設定・遠隔の名）は信じない**（E の #157 重要 2・C の軽微 4）。作業の場所では git を
走らせない（`.git/config` の `core.fsmonitor`・filter の設定で命令が走りうる）。照らす相手は GitHub の上の物だけ。
  (p) F の許可：`--approval` の番号の、研究のリポジトリの Issue のコメントが、OWNER・MEMBER・COLLABORATOR の書いた物で、
      許可の置き場の Issue（APPROVAL_ISSUES：#145・#180）の物で、1 行目が「【F 研究執行】」で始まり、行頭から `承認：流してよい commit=<40 桁> script=<パス> [script=<パス> …]` の
      1 行があり、その commit が `--commit` と同じで、script の組が `--script` の組と同じ（F の決定、E の #157 軽微 1）。
      限界：全ての担当が同じ GitHub の利用者で書くので、書き手が F の会話かは機械では分からない（F・B の判断に残す）。
  (t) 作業の場所の中身は、GitHub の上のそのコミットの木と完全に同じ：木の全てのファイルが在り、blob の SHA が同じで、
      木に無いファイル（変更・追跡していない・無視された・`__pycache__`・`*.pyc` を含む）が 1 つも無い（`.git` を除く）。
      置かれた `json.py`・偽の `.pyc`・ディレクトリへの記号リンク（`json -> 偽のパッケージ`）で、台本や標準のモジュールを
      差し替えられない（C の #157 重要 2・7451466903）。記号リンクは、リンク先の文字を blob と照らす（降りない）。
  (c) `--script` は 1 つ以上、全てその木に在る。
  (d) その木の `tools/ops/job_state.py` の SHA-256 は、この道具の定数 JOB_STATE_SHA256 と同じ。
  (e) 命令は `<python> -m <モジュール>` か `<python> <台本>` だけ。モジュール・台本は `--script` に挙げた物。
      python は PYTHONS の絶対パスに完全に一致する物だけ（C・E の #157 重要 1）。道具は `-B -E -s` を付けて流し、
      呼び手の `PYTHON*` の環境の変数を外す（バイトコードを書かず・読まず、環境で import の先を変えさせない）。
  (f) 環境の変数は ENV_NAMES の名だけで、値は 1〜3 桁の数。
  (g) 作業の場所と仕事の置き場は ROOTS の下。仕事の置き場は、まだ無い（か空の）場所。
引数は全てそのまま job_state に渡り、job_state が引用して 1 つの命令に組む（シェルの記号は効かない）。
限界：承認された台本の中身、venv の python と site-packages の中身は確かめない（いまの起動と同じ信頼）。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys

REPO = "t0m0h1r0/ccd-two-phase"   # 名称の変更の段 2：新しい名を明示（転送に頼らない）
ENV_NAMES = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "WORKERS")
ROOTS = [os.path.expanduser("~/work/session-a")]
PYTHONS = (os.path.expanduser("~/work/basilisk-cupy/.venv/bin/python"), "/usr/bin/python3")
JOB_STATE = "tools/ops/job_state.py"
JOB_STATE_SHA256 = "68890ecb24008bc997a2bc7e156c73c571d720acec35bc713bfce5caa4ebb7cb"
MODULE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$")
PEOPLE = ("OWNER", "MEMBER", "COLLABORATOR")
APPROVAL_ISSUES = (145, 180)            # F の許可の置き場（F の決定。研究のリポジトリの Issue の番号）
APPROVAL_LINE = re.compile(r"^承認：流してよい commit=([0-9a-f]{40})((?: script=[A-Za-z0-9_./-]+\.py)+)[ \t]*$", re.M)


class Refused(Exception):
    pass


def gh_api(path):
    """GitHub の API を読む（gh の認証。読むだけ）。失敗は None。"""
    p = subprocess.run(["gh", "api", path], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if p.returncode != 0:
        return None
    try:
        return json.loads(p.stdout)
    except ValueError:
        return None


def blob_sha(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def _under(path, roots):
    p = os.path.realpath(path)
    return any(p == os.path.realpath(r) or p.startswith(os.path.realpath(r) + os.sep) for r in roots)


def parse(argv):
    if "--" not in argv:
        raise Refused("命令は -- の後ろに置く")
    i = argv.index("--")
    opts, cmd = argv[:i], argv[i + 1:]
    a = {"approval": None, "cwd": None, "job": None, "commit": None, "script": [], "env": []}
    k = 0
    while k < len(opts):
        name = opts[k]
        if name not in ("--approval", "--cwd", "--job", "--commit", "--script", "--env") or k + 1 >= len(opts):
            raise Refused("知らない引数か、値が無い：%s" % name)
        key, val = name[2:], opts[k + 1]
        if key in ("script", "env"):
            a[key].append(val)
        elif a[key] is not None:
            raise Refused("%s が 2 回ある" % name)
        else:
            a[key] = val
        k += 2
    for key in ("approval", "cwd", "job", "commit"):
        if a[key] is None:
            raise Refused("--%s が無い" % key)
    if not a["script"]:
        raise Refused("--script が無い")
    if not cmd:
        raise Refused("-- の後ろに命令が無い")
    return a, cmd


def check_approval(a, api):
    if not re.fullmatch(r"[0-9]{1,20}", a["approval"]):
        return ["(p) --approval はコメントの番号"]
    c = api("repos/%s/issues/comments/%s" % (REPO, a["approval"]))
    if not isinstance(c, dict):
        return ["(p) 許可のコメントが読めない"]
    body = c.get("body") or ""
    errs = []
    url = str(c.get("issue_url") or "")
    if not any(url == "https://api.github.com/repos/%s/issues/%d" % (REPO, n) for n in APPROVAL_ISSUES):
        errs.append("(p) 許可のコメントが、許可の置き場の Issue（%s）の物でない" % "・".join("#%d" % n for n in APPROVAL_ISSUES))
    if c.get("author_association") not in PEOPLE:
        errs.append("(p) 許可のコメントの書き手が、リポジトリの人でない")
    if not body.lstrip().startswith("【F 研究執行】"):
        errs.append("(p) 許可のコメントの 1 行目が【F 研究執行】でない")
    lines = [m for m in APPROVAL_LINE.finditer(body)]        # E 7451472028 軽微 1：語の包含でなく、決めた形の 1 行
    if not lines:
        errs.append("(p) 許可のコメントに「承認：流してよい commit=<40 桁> script=<パス> …」の行が無い")
        return errs
    if not any(m.group(1) == a["commit"] and set(m.group(2).split(" script=")[1:]) == set(a["script"]) for m in lines):
        errs.append("(p) 許可の行の commit・台本が、--commit・--script と一致しない")
    return errs


def check_tree(a, cwd, api):
    """(t)(c)(d)：作業の場所の中身を、GitHub の上のコミットの木と照らす。作業の場所では git を走らせない。"""
    t = api("repos/%s/git/trees/%s?recursive=1" % (REPO, a["commit"]))
    if not isinstance(t, dict) or t.get("truncated") or not isinstance(t.get("tree"), list):
        return ["(t) コミットの木が GitHub から読めない（無いか、大きすぎる）"]
    blobs = {e["path"]: e for e in t["tree"] if e.get("type") == "blob"}
    trees = {e["path"] for e in t["tree"] if e.get("type") == "tree"}
    errs = []
    for s in a["script"]:
        if not s.endswith(".py") or s.startswith("/") or ".." in s.split("/"):
            errs.append("(c) 台本の形が違う：%s" % s)
        elif s not in blobs:
            errs.append("(c) 台本がコミットに無い：%s" % s)
    if JOB_STATE not in blobs:
        errs.append("(d) コミットに job_state.py が無い")
    seen = set()
    for top, dirs, files in os.walk(cwd):
        rel_top = os.path.relpath(top, cwd)
        if rel_top == ".":
            dirs[:] = [d for d in dirs if d != ".git"]
            files = [f for f in files if f != ".git"]
        links = [d for d in dirs if os.path.islink(os.path.join(top, d))]   # C 7451466903：ディレクトリへの記号リンク
        dirs[:] = [d for d in dirs if d not in links]                       # は降りず、ファイルとして照らす
        for d in dirs:                                                      # E 7451543130：木に無いディレクトリ（空も）
            rel_d = d if rel_top == "." else os.path.join(rel_top, d)
            if rel_d not in trees:
                errs.append("(t) コミットに無いディレクトリがある：%s" % rel_d)
        for f in files + links:
            rel = f if rel_top == "." else os.path.join(rel_top, f)
            full = os.path.join(top, f)
            e = blobs.get(rel)
            if e is None:
                errs.append("(t) コミットに無いファイルがある：%s" % rel)
                continue
            seen.add(rel)
            if os.path.islink(full):
                data = os.readlink(full).encode()
            else:
                with open(full, "rb") as fh:
                    data = fh.read()
            if blob_sha(data) != e.get("sha"):
                errs.append("(t) コミットと中身が違う：%s" % rel)
            if rel == JOB_STATE and hashlib.sha256(data).hexdigest() != JOB_STATE_SHA256:
                errs.append("(d) job_state.py が道具の定めた版と違う")
    missing = sorted(set(blobs) - seen)
    if missing:
        errs.append("(t) コミットのファイルが無い：%s など %d 件" % (missing[0], len(missing)))
    return errs[:20]


def check(a, cmd, api=gh_api, roots=None, pythons=None):
    """Returns (cwd, env additions) or raises Refused with every failed condition."""
    roots = ROOTS if roots is None else roots
    pythons = PYTHONS if pythons is None else pythons
    cwd = a["cwd"]
    if not os.path.isdir(cwd) or not _under(cwd, roots):                                    # (g)
        raise Refused("(g) 作業の場所が無いか、許した場所の下でない：%s" % cwd)
    if not re.fullmatch(r"[0-9a-f]{40}", a["commit"]):
        raise Refused("(p) --commit は 40 桁の hash")
    errs = check_approval(a, api)                                                            # (p)
    if cmd[0] not in pythons:                                                                # (e)
        errs.append("(e) 許した python でない：%s" % cmd[0])
    modules = {s[:-3].replace("/", ".") for s in a["script"]}
    if len(cmd) >= 3 and cmd[1] == "-m":
        if not MODULE.match(cmd[2]) or cmd[2] not in modules:
            errs.append("(e) -m のモジュールが --script に無い：%s" % cmd[2])
    elif len(cmd) >= 2 and cmd[1] in a["script"]:
        pass
    else:
        errs.append("(e) 命令は <python> -m <モジュール> か <python> <台本> だけ")
    env = {}
    for e in a["env"]:                                                                       # (f)
        m = re.fullmatch(r"([A-Z_]+)=([0-9]{1,3})", e)
        if not m or m.group(1) not in ENV_NAMES:
            errs.append("(f) 許していない環境の変数：%s" % e)
        else:
            env[m.group(1)] = m.group(2)
    job = a["job"]                                                                           # (g)
    if not _under(os.path.dirname(os.path.abspath(job)), roots):
        errs.append("(g) 仕事の置き場が許した場所の下でない：%s" % job)
    elif os.path.exists(job) and (not os.path.isdir(job) or os.listdir(job)):
        errs.append("(g) 仕事の置き場が既に使われている：%s" % job)
    elif _under(job, [cwd]):
        errs.append("(g) 仕事の置き場が作業の場所の中にある")
    if not errs:
        errs += check_tree(a, cwd, api)                                                      # (t)(c)(d)
    if errs:
        raise Refused("; ".join(errs))
    return cwd, env


def main(argv=None, api=gh_api, roots=None, pythons=None, run=subprocess.run):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        a, cmd = parse(argv)
        cwd, env = check(a, cmd, api, roots, pythons)
    except Refused as e:
        print("起動しない：%s" % e, file=sys.stderr)
        return 2
    job = os.path.abspath(a["job"])
    # job_state には --commit・--script を渡さない（渡すと job_state が作業の場所で git を走らせる）。照らした事は下の記録に
    full = ["/usr/bin/python3", "-I", "-B", JOB_STATE, "launch", job, "--", cmd[0], "-B", "-E", "-s", *cmd[1:]]
    base = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    base["PYTHONDONTWRITEBYTECODE"] = "1"
    code = run(full, cwd=cwd, env=dict(base, **env)).returncode
    if code == 0:                         # B 7451543142 (i)：照らした許可のコメントの番号を job.json に残す（F が K3 で照らす）
        meta_path = os.path.join(job, "job.json")
        try:
            with open(meta_path, encoding="utf-8") as f:
                meta = json.load(f)
        except (OSError, ValueError):
            meta = {}
        meta["launch_approved"] = {"approval_comment": int(a["approval"]), "commit": a["commit"], "scripts": a["script"],
                                   "tree": "GitHub のコミットの木と一致", "job_state_sha256": JOB_STATE_SHA256}
        with open(meta_path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False)
        os.replace(meta_path + ".tmp", meta_path)
    return code


if __name__ == "__main__":
    sys.exit(main())
