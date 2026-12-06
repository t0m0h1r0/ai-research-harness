#!/usr/bin/env python3
"""研究用の計算の起動だけを通す、許可の規則のための起動の道具（ユーザーの判断その 61 の 3、#145 B 7451155311）。

研究のホストの利用者の設定に置く許可の 1 行は、この道具の頭の一致だけ（`Bash(python3 -I <置き場>/arh-launch.py:*)`）。
道具は、次の全てを確かめた時だけ、作業の場所の `tools/ops/job_state.py launch --commit … --script … -- <命令>` を流す。
1 つでも外れたら、何も作らず、何も流さず、理由を書いて終了の値 2 で終わる。

  python3 -I arh-launch.py --cwd <作業の場所> --job <仕事の置き場> --commit <40 桁> --script <台本> [--script …]
                           [--env NAME=数 …] -- <python> (-m <モジュール> | <台本>) [引数 …]

確かめ（`job_state.py launch` の `--commit`・`--script` は任意で、`--` の後ろは何でも流せる。その抜け道を塞ぐ）：
  (a) 作業の場所は、研究のリポジトリ（origin が REPO_RE）の作業の木で、ALLOWED_ROOTS の下。
  (b) `--commit` は 40 桁で、作業の場所の HEAD と一致し、遠隔の枝（refs/remotes/origin/*）から辿れる（push 済み）。
  (c) `--script` は 1 つ以上。どれもそのコミットに在り、作業の場所で変わっていない（job_state の確かめと同じ）。
  (c2) 作業の場所は完全にきれい：変更・追跡していないファイル・無視されたファイル（`__pycache__/` の下を除く）が無い
      （`-m` で動かす時、作業の場所は import の先頭に来るので、置かれた `json.py`・`*.pyc` で標準のモジュールを差し替えられる）。
  (d) 作業の場所の `tools/ops/job_state.py` は、そのコミットの物と同じで、かつ origin/main の物と同じ。
  (e) 命令は `<python> -m <モジュール>` か `<python> <台本>` だけ。モジュール・台本は `--script` に挙げた物。
      python は `python`・`python3` か、`.venv/bin/` の下の `python`・`python3`。python の選択肢（`-c` など）は通さない。
  (f) 環境の変数は ENV_NAMES の名だけで、値は 1〜3 桁の数。
  (g) 仕事の置き場は ALLOWED_ROOTS の下の、まだ無い（か空の）場所。
引数は全てそのまま job_state に渡り、job_state が引用して 1 つの命令に組む（シェルの記号は効かない）。
この道具は安全の境界の 1 つで、承認されたコミットの台本の中身は確かめない（それは C・E・F の承認の仕事）。
venv の python と、その site-packages の中身も確かめない（いまの起動と同じ信頼。名と置き場の形だけを見る）。
"""

from __future__ import annotations

import os
import re
import subprocess
import sys

REPO_RE = re.compile(r"(^|[/:])t0m0h1r0/basilisk-cupy(\.git)?/?$")
ENV_NAMES = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "WORKERS")
ALLOWED_ROOTS = [os.path.expanduser("~/work"), "/var/tmp"]
PYTHONS = ("python", "python3")
MODULE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$")
JOB_STATE = "tools/ops/job_state.py"


class Refused(Exception):
    pass


def _git(cwd, *args):
    return subprocess.run(["git", "-C", cwd, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def _under(path, roots):
    p = os.path.realpath(path)
    return any(p == os.path.realpath(r) or p.startswith(os.path.realpath(r) + os.sep) for r in roots)


def parse(argv):
    if "--" not in argv:
        raise Refused("命令は -- の後ろに置く")
    i = argv.index("--")
    opts, cmd = argv[:i], argv[i + 1:]
    a = {"cwd": None, "job": None, "commit": None, "script": [], "env": []}
    k = 0
    while k < len(opts):
        name = opts[k]
        if name not in ("--cwd", "--job", "--commit", "--script", "--env") or k + 1 >= len(opts):
            raise Refused("知らない引数か、値が無い：%s" % name)
        key, val = name[2:], opts[k + 1]
        if key in ("script", "env"):
            a[key].append(val)
        elif a[key] is not None:
            raise Refused("%s が 2 回ある" % name)
        else:
            a[key] = val
        k += 2
    for key in ("cwd", "job", "commit"):
        if a[key] is None:
            raise Refused("--%s が無い" % key)
    if not a["script"]:
        raise Refused("--script が無い")
    if not cmd:
        raise Refused("-- の後ろに命令が無い")
    return a, cmd


def check(a, cmd, roots=None):
    """Returns (cwd, env additions) or raises Refused with every failed condition."""
    roots = ALLOWED_ROOTS if roots is None else roots
    errs = []
    cwd = a["cwd"]
    if not os.path.isdir(cwd) or not _under(cwd, roots):                                   # (a)
        raise Refused("(a) 作業の場所が無いか、許した場所の下でない：%s" % cwd)
    url = _git(cwd, "remote", "get-url", "origin")
    if url.returncode != 0 or not REPO_RE.search(url.stdout.strip()):
        raise Refused("(a) 作業の場所が研究のリポジトリでない")
    c = a["commit"]
    if not re.fullmatch(r"[0-9a-f]{40}", c):                                                # (b)
        raise Refused("(b) --commit は 40 桁の hash")
    head = _git(cwd, "rev-parse", "HEAD").stdout.strip()
    if head != c:
        errs.append("(b) 作業の場所の HEAD %s が --commit と違う" % head[:12])
    remote = _git(cwd, "branch", "-r", "--contains", c)
    if remote.returncode != 0 or not [x for x in remote.stdout.split() if x.startswith("origin/")]:
        errs.append("(b) --commit が遠隔の枝から辿れない（push していない）")
    for s in a["script"]:                                                                    # (c)
        if not s.endswith(".py") or s.startswith("/") or ".." in s.split("/"):
            errs.append("(c) 台本の形が違う：%s" % s)
            continue
        if _git(cwd, "cat-file", "-e", "%s:%s" % (c, s)).returncode != 0:
            errs.append("(c) 台本がコミットに無い：%s" % s)
        elif _git(cwd, "diff", "--quiet", c, "--", s).returncode != 0:
            errs.append("(c) 台本が作業の場所で変わっている：%s" % s)
    st = _git(cwd, "status", "--porcelain", "--ignored", "--untracked-files=all")          # (c2)
    dirty = [x for x in st.stdout.splitlines() if "/__pycache__/" not in "/" + x[3:]] if st.returncode == 0 else ["?"]
    if dirty:
        errs.append("(c2) 作業の場所に、変更・追跡していない・無視されたファイルがある（%s など）" % dirty[0][3:][:60])
    if _git(cwd, "diff", "--quiet", c, "--", JOB_STATE).returncode != 0:                   # (d)
        errs.append("(d) 作業の場所の job_state.py がコミットと違う")
    if _git(cwd, "diff", "--quiet", "origin/main", c, "--", JOB_STATE).returncode != 0:
        errs.append("(d) コミットの job_state.py が origin/main と違う")
    py = cmd[0]                                                                              # (e)
    ok_py = py in PYTHONS or (os.path.isabs(py) and os.path.basename(py) in PYTHONS
                              and os.path.basename(os.path.dirname(py)) == "bin"
                              and os.path.basename(os.path.dirname(os.path.dirname(py))) == ".venv")
    if not ok_py:
        errs.append("(e) python でない：%s" % py)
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
    if not _under(os.path.dirname(os.path.abspath(job)) or "/", roots):
        errs.append("(g) 仕事の置き場が許した場所の下でない：%s" % job)
    elif os.path.exists(job) and (not os.path.isdir(job) or os.listdir(job)):
        errs.append("(g) 仕事の置き場が既に使われている：%s" % job)
    if errs:
        raise Refused("; ".join(errs))
    return cwd, env


def main(argv=None, roots=None, run=subprocess.run):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        a, cmd = parse(argv)
        cwd, env = check(a, cmd, roots)
    except Refused as e:
        print("起動しない：%s" % e, file=sys.stderr)
        return 2
    full = ["python3", "-I", JOB_STATE, "launch", os.path.abspath(a["job"]), "--commit", a["commit"]]
    for s in a["script"]:
        full += ["--script", s]
    full += ["--", *cmd]
    return run(full, cwd=cwd, env=dict(os.environ, **env)).returncode


if __name__ == "__main__":
    sys.exit(main())
