"""長時間の計算のジョブ（#27、M3、要求仕様 R-JOB・R-RES）。標準ライブラリだけ。単独で起動できる。

  python3 -I <道具>/arh/job.py --state DIR --role R run [--label L] [--gpu] [--gpu-wait SEC] [--cpu-quota 100%] [--mem 4G]
                         [--timeout 6h] [--threads 1] [--input FILE]... [--no-snapshot] [--snapshot-max BYTES] -- <コマンド>...
  python3 -I <道具>/arh/job.py --state DIR --role R stop (--unit arh-job-… | --pid N)
  python3 -I <道具>/arh/job.py --state DIR --role R status
  python3 -I <道具>/arh/job.py --state DIR --role R resume <ジョブの ID>

- --state は全体の状態の場所（設定の deploy.state）。ジョブの記録は <state>/<役割>/jobs/（役割の利用者の所有）、
  GPU の鍵は全体で 1 つの <state>/locks/gpu（デプロイが作る。読み取りの開き方で flock を取る）。
- 起動：利用者の systemd の transient unit（`systemd-run --user`。unit 名 = ジョブの ID）。CPU・メモリ・時間の上限は unit の性質
  （CPUQuota・MemoryMax・RuntimeMaxSec）。BLAS・OpenMP のスレッドの数は既定で 1。PATH などの主要な環境の変数は明示で渡す
  （systemd の利用者の unit は呼び出し側の環境を引き継がない）。`--launcher direct` は試験の専用（環境の変数
  ARH_JOB_DIRECT_FOR_TESTS=1 が無ければ拒む。上限を適用できないので、上限の指定があれば拒む）。
- **ソースの写し**（R-JOB-2）：投入の時に、git の作業のツリーの写し（コミット・未コミットの差分・無視されていない未追跡の
  ファイル）を <state>/<役割>/jobs/<ID>.src/ に作り、**写しの中で実行する**（投入の後に作業の場所を書き換えても、動く内容は
  変わらない）。PYTHONPATH とコマンドの絶対のパスのうち作業のツリーを指すものは写しに置き換える。仮想環境の editable install が
  作業のツリーを指していれば拒む（--allow-live-source の明示で動かし、記録に残す）。**同じジョブの写しが既にあれば拒む**
  （結果・途中の保存を消さない。続けるなら resume、作り直すなら --fresh：前の写しは名前を変えて残す）。
  出力は環境の変数 ARH_JOB_OUTPUT（<ID>.out/、消さない）に書く。元の作業の場所は ARH_JOB_ORIGIN。git でない場所は、
  `--no-snapshot` の明示が無ければ拒む。写しの大きさは --snapshot-max（既定 2 GiB）まで。
- 入力（--input）は、投入の時と、実行の直前（GPU の鍵を取った後）に確かめる。違えば動かさない（inputs-changed）。
- **同じジョブの重複の拒否**：ジョブの要約 = コマンド・作業の場所・写しの内容（コミット・差分・未追跡のファイル）・入力のファイルの内容。
  同じ要約のジョブが動いていれば拒む（終了の状態 3）。投入の直後（本体が記録を書く前）も動作中とみなす。
  記録が読めない・systemd に問い合わせられない場合は拒む（終了 2）。異常終了・中断の後の再投入は拒まない。
- **GPU の排他**：`--gpu` のジョブは、unit の中のプロセスが GPU の鍵の flock を持つ（同時に 1 つ）。保持者が終われば
  OS が解放する。待つ時間は `--gpu-wait`（既定 0 = 待たずに失敗）。
- **停止は unit の名前か PID だけ**（名前の一致では止めない）。PID は、その PID が arh のジョブの unit に属することを確かめてから。
- 記録 <ID>.json：コマンドの先頭の名前と要約、コミット・写しの要約、解釈系と環境の要約（値そのものでなくハッシュ）、
  開始・終了の時刻、終わり方、終了の状態（識別の情報を入れない）。再開のためのコマンドの全体は <ID>.argv（0600、ローカルだけ）。
  `resume` は同じ写しで、同じコマンドを起動し直す（入力が変わっていれば拒む）。途中の保存と再開はジョブの側の責任。
- 終了の状態：0 = 受け付けた・止めた／1 = 失敗／2 = 使い方・検査できない／3 = 重複・GPU が使用中・入力が変わったで拒否。
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone

THREAD_VARS = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS",
               "VECLIB_MAXIMUM_THREADS")
UNIT_RE = re.compile(r"^arh-job-[a-z0-9][a-z0-9-]{0,40}-[0-9a-f]{12}$")
LABEL_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
SELF = os.path.abspath(__file__)
PASS_ENV = ("PATH", "VIRTUAL_ENV", "PYTHONPATH", "CUDA_VISIBLE_DEVICES", "LANG", "LC_ALL", "HOME")
SNAPSHOT_MAX = 2 * 1024 ** 3
SUBMIT_GRACE = 300          # 投入の直後の submitted の記録を動作中とみなす時間（秒）
DIRECT_ENV = "ARH_JOB_DIRECT_FOR_TESTS"
MANAGER_QUERY_TIMEOUT = 5   # 終わり方を決める時の systemd の状態の問い合わせの上限（秒。停止の待ちの 90 秒より十分短い）


class JobError(Exception):
    def __init__(self, msg: str, code: int = 2):
        super().__init__(msg)
        self.code = code


def iso(t: float | None = None) -> str:
    return datetime.fromtimestamp(time.time() if t is None else t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_json(path: str, data, mode: int = 0o644) -> None:   # 記録は判定も読む（識別の情報を入れない）。.argv は別に 0600
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp-{os.getpid()}"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def read_json(path: str):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------- ジョブの要約

def _git(cwd: str, *args: str) -> str | None:
    try:
        p = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return p.stdout.strip() if p.returncode == 0 else None


def _git_bytes(cwd: str, *args: str) -> bytes | None:
    try:
        p = subprocess.run(["git", "-C", cwd, *args], capture_output=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return p.stdout if p.returncode == 0 else None


class Source:
    """作業のツリーの写しの材料（コミット・未コミットの差分・未追跡のファイル）と、その内容の要約。"""

    def __init__(self, cwd: str, max_bytes: int = SNAPSHOT_MAX):
        top = _git(cwd, "rev-parse", "--show-toplevel")
        self.commit = _git(cwd, "rev-parse", "HEAD") if top else None
        if not top or not self.commit:
            raise JobError("作業の場所が git の作業のツリーでない（写しを作れない。写さないなら --no-snapshot を明示）")
        self.top, self.rel = top, os.path.relpath(os.path.realpath(cwd), os.path.realpath(top))
        if self.rel.startswith(".."):
            raise JobError("作業の場所がリポジトリの外")
        # 利用者の diff.external・textconv に従わない（写しが作業のツリーと黙って違う形にならない。E の Minor 2）
        self.diff = _git_bytes(top, "diff", "--binary", "--no-ext-diff", "--no-textconv", "HEAD")
        raw = _git_bytes(top, "ls-files", "--others", "--exclude-standard", "-z")
        if self.diff is None or raw is None:
            raise JobError("作業のツリーの状態を読めない")
        self.untracked = sorted(x for x in raw.decode("utf-8", "surrogateescape").split("\0") if x)
        total = len(self.diff)
        self.untracked_hash: dict[str, bytes] = {}
        for rel in self.untracked:
            path = os.path.join(top, rel)
            if not os.path.islink(path):
                try:
                    total += os.path.getsize(path)
                except OSError:
                    raise JobError("未追跡のファイルを読めない") from None
                if total > max_bytes:
                    raise JobError("写しが大きすぎる（--snapshot-max。大きいデータは --input か元の場所で読む）")
            self.untracked_hash[rel] = _entry_hash(path)
        self.max_bytes, self.size = max_bytes, total
        self.digest = self._digest(self.untracked_hash)

    def _digest(self, untracked_hash: dict[str, bytes]) -> str:
        h = hashlib.sha256()
        h.update(self.commit.encode())
        h.update(hashlib.sha256(self.diff).digest())
        for rel in self.untracked:
            h.update(rel.encode("utf-8", "surrogateescape"))
            h.update(untracked_hash[rel])
        return h.hexdigest()

    def summary(self) -> dict:
        return {"commit": self.commit, "diff_sha256": hashlib.sha256(self.diff).hexdigest(),
                "untracked": len(self.untracked), "digest": self.digest}

    def _extract_commit(self, dest: str) -> None:
        """コミットの中身を dest に書き出す。`git archive` は .gitattributes の export-ignore・export-subst で中身を変えるので
        使わない（E の Minor 2）。ls-tree と cat-file --batch で、コミットの通りに書く。サブモジュールは写さない。"""
        raw = _git_bytes(self.top, "ls-tree", "-r", "-z", "--full-tree", self.commit)
        if raw is None:
            raise JobError("コミットの中身を読めない")
        entries = []
        for item in raw.split(b"\0"):
            if not item:
                continue
            meta, path = item.split(b"\t", 1)
            mode, kind, sha = meta.split(b" ")
            rel = path.decode("utf-8", "surrogateescape")
            if os.path.isabs(rel) or ".." in rel.split("/"):
                raise JobError("コミットに安全でないパスがある")
            if kind == b"commit":
                self.submodules += 1
                continue
            entries.append((mode, sha, rel))
        p = subprocess.Popen(["git", "-C", self.top, "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        import threading

        def feed():   # 書きながら読む（全部書いてから読むと、出力のパイプが詰まって双方が待ち続ける。C・E の判定 PR #32）
            try:
                for _, sha, _ in entries:
                    p.stdin.write(sha + b"\n")
            except BrokenPipeError:
                pass
            finally:
                try:
                    p.stdin.close()
                except BrokenPipeError:
                    pass
        writer = threading.Thread(target=feed, daemon=True)
        writer.start()
        try:
            total = self.size
            for mode, sha, rel in entries:
                head = p.stdout.readline().split()
                size = int(head[2])
                total += size
                if total > self.max_bytes:
                    raise JobError("写しが大きすぎる（--snapshot-max）")
                data = p.stdout.read(size)
                p.stdout.read(1)
                dst = os.path.join(dest, rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                if mode == b"120000":
                    os.symlink(data.decode("utf-8", "surrogateescape"), dst)
                    continue
                fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o755 if mode == b"100755" else 0o644)
                with os.fdopen(fd, "wb") as f:
                    f.write(data)
        finally:
            p.stdout.close()
            p.wait()
            writer.join(timeout=5)

    def make(self, dest: str) -> str:
        """dest（無いこと）に写しを作り、実行の場所（dest の下の元と同じ相対の場所）を返す。既にある写しは消さない。"""
        if os.path.lexists(dest):
            raise JobError("写しの場所が既にある（消さない）")
        os.makedirs(dest, mode=0o700)
        self.submodules = 0
        try:
            self._extract_commit(dest)
            if self.diff:
                p = subprocess.run(["git", "apply", "--whitespace=nowarn", "-"], cwd=dest, input=self.diff,
                                   capture_output=True, env=dict(os.environ, GIT_CEILING_DIRECTORIES=os.path.dirname(dest)))
                if p.returncode != 0:
                    raise JobError("未コミットの差分を写しに当てられない")
            for rel in self.untracked:
                src, dst = os.path.join(self.top, rel), os.path.join(dest, rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst, follow_symlinks=False)
            # 写した後の内容で要約し直す（要約とコピーの間に変わった未追跡のファイルを見逃さない。E の Minor 1）
            after = {rel: _entry_hash(os.path.join(dest, rel)) for rel in self.untracked}
            if after != self.untracked_hash:
                raise JobError("写しを作る間に未追跡のファイルが変わった（もう一度投入する）")
        except BaseException:
            shutil.rmtree(dest, ignore_errors=True)
            raise
        return os.path.join(dest, self.rel)

    def under_top(self, path: str) -> bool:
        top = os.path.realpath(self.top)
        rp = os.path.realpath(path)
        return rp == top or rp.startswith(top + os.sep)

    def to_snapshot(self, path: str, dest: str) -> str:
        return os.path.join(dest, os.path.relpath(os.path.realpath(path), os.path.realpath(self.top)))

    def _venvs(self, argv0: str, env: dict) -> list[str]:
        """調べる仮想環境：VIRTUAL_ENV と、コマンドの解釈系（PATH で引いた後、リンクを解く前）の位置の pyvenv.cfg。
        有効化せずに <venv>/bin/python を絶対パスで呼ぶ形も見る（C・E の判定 PR #32）。argv0 は絶対のパスに解いて渡す。"""
        out = []
        if env.get("VIRTUAL_ENV"):
            out.append(os.path.abspath(env["VIRTUAL_ENV"]))
        v = venv_of(argv0, env)
        if v and v not in out:
            out.append(v)
        return out

    def _outside(self, path: str, venvs: list[str]) -> bool:
        """作業のツリーの下で、どの仮想環境の中でもない（仮想環境自身の site-packages などは数えない。C の判定 PR #32）。"""
        if not self.under_top(path):
            return False
        rp = os.path.realpath(path)
        return not any(rp == os.path.realpath(v) or rp.startswith(os.path.realpath(v) + os.sep) for v in venvs)

    def editable_installs(self, env: dict, argv: list[str] | None = None) -> int:
        """作業のツリーのコードが写しの代わりに動く経路の数：仮想環境の editable install（.pth・.egg-link・__editable__）の
        中身に、作業のツリーの下で仮想環境の外のパスがある。解釈系が python なら、その sys.path（仮想環境の中と、
        PYTHONPATH の作業のツリーの項目〔写しに置き換える〕を除く）が作業のツリーを指すかも実際に聞く。"""
        import glob
        import re as _re
        top = os.path.realpath(self.top)
        venvs = self._venvs((argv or [""])[0], env)
        pat_path = _re.compile(_re.escape(top) + r"[^\s'\"\\,;:)\]}]*")
        n = 0
        for venv in venvs:
            for pat in ("lib/python*/site-packages/*.pth", "lib/python*/site-packages/*.egg-link",
                        "lib/python*/site-packages/__editable__*"):
                for f in glob.glob(os.path.join(venv, pat)):
                    try:
                        with open(f, encoding="utf-8", errors="replace") as fh:
                            text = fh.read()
                    except OSError:
                        continue
                    if any(self._outside(m.group(0), venvs) for m in pat_path.finditer(text)):
                        n += 1
        if argv and PYTHON_NAME.match(os.path.basename(argv[0])):   # 名前が python の解釈系だけを実行して聞く（E の Minor 1）
            q = dict(env)
            if q.get("PYTHONPATH"):
                q["PYTHONPATH"] = os.pathsep.join(x for x in q["PYTHONPATH"].split(os.pathsep)
                                                  if x and not self.under_top(x))
            try:
                p = subprocess.run([argv[0], "-c", "import json,sys;print(json.dumps([sys.prefix, sys.path[1:]]))"],
                                   env=q, cwd="/", capture_output=True, text=True, timeout=30)
                prefix, paths = json.loads(p.stdout) if p.returncode == 0 else ("", [])
            except (OSError, subprocess.TimeoutExpired, ValueError):
                prefix, paths = "", []
            own = venvs + ([prefix] if isinstance(prefix, str) and prefix else [])
            n += sum(1 for x in paths if isinstance(x, str) and x and self._outside(x, own))
        return n


SHELLS = ("sh", "bash", "dash", "zsh", "ksh")
WRAPPERS = {"timeout": 1, "nice": 0, "nohup": 0, "stdbuf": 0, "ionice": 0, "time": 0, "exec": 0}   # 飛ばす前置き（位置の引数の数）
WRAPPER_OPTS = {"timeout": {"-s", "--signal", "-k", "--kill-after"}, "nice": {"-n", "--adjustment"},
                "ionice": {"-c", "--class", "-n", "--classdata", "-p", "--pid"}, "stdbuf": {"-i", "-o", "-e"}}  # 値を取るオプション
PYTHON_NAME = re.compile(r"^python(3(\.\d+)?)?$")   # sys.path を聞く（実行する）のは、この名前の解釈系だけ


def interpreters(argv: list[str], cwd: str) -> tuple[list[str], bool]:
    """(調べる解釈系の候補, 中を調べきれたか)。`env …`（`-S` の文字列の中も）、`timeout`・`nice` などの前置き、
    `sh -c "…"`（`-lc`・`-ec` のような束も）を経る呼び方の中も見る（C・E の判定 PR #42）。シェルの文字列は語と
    区切り（; & | 括弧）に分け、名前が python で始まる語を全て候補にする（安全側）。シェルの文字列は変数・関数を
    通して別の解釈系を呼びうるので、「調べきれた」としない（記録に残す）。"""
    import shlex

    def norm(a: str) -> str:
        return os.path.abspath(os.path.join(cwd, a)) if ("/" in a and not os.path.isabs(a)) else a

    def words_of(text: str) -> list[str]:
        try:
            ws = shlex.split(text)
        except ValueError:
            ws = text.split()
        return [x for w in ws for x in re.split(r"[;&|()]+", w) if x]

    out: list[str] = []
    complete = True
    rest = list(argv)
    while rest:
        base = os.path.basename(rest[0])
        if base == "env":
            i = 1
            while i < len(rest) and (rest[i].startswith("-") or "=" in rest[i]):
                # 許可の一覧の向き（F の指示）：env にオプションか代入が 1 つでもあれば未確認（PATH・PYTHONUSERBASE・-C など、
                # 解釈系の選び方・読み込みの経路・作業の場所を変えうる形を 1 つずつ数えない）
                complete = False
                if rest[i] in ("-S", "--split-string") and i + 1 < len(rest):
                    rest = ["env"] + words_of(rest[i + 1]) + rest[i + 2:]   # 変数の代入などを、続けて env として読む
                    i = None
                    break
                i += 2 if rest[i] in ("-u", "--unset", "-C", "--chdir") else 1
            if i is not None:
                rest = rest[i:]
            continue
        if base in WRAPPERS:
            i = 1
            while i < len(rest) and rest[i].startswith("-"):
                i += 2 if rest[i] in WRAPPER_OPTS.get(base, ()) else 1
            rest = rest[i + WRAPPERS[base]:]
            continue
        if base in SHELLS:
            idx = next((i for i, a in enumerate(rest[1:], 1)
                        if a.startswith("-") and not a.startswith("--") and "c" in a[1:]), None)
            if idx is not None:
                text = next((a for a in rest[idx + 1:] if not a.startswith("-")), "")
                out += [norm(w) for w in words_of(text) if os.path.basename(w).startswith("python")]
                complete = False
                break
        out.append(norm(rest[0]))
        # 「調べきれた」は、前置きを外した先頭が python の名前の解釈系のときだけ。スクリプト・make・setsid・xargs など、
        # 中で別の解釈系を呼びうる物は未確認（C の軽微・E の Minor、PR #42）
        complete = complete and bool(PYTHON_NAME.match(os.path.basename(rest[0])))
        break
    else:
        complete = False
    return out, complete


def venv_of(exe: str, env: dict | None = None) -> str | None:
    """解釈系（絶対のパス、または PATH で引ける名前）の仮想環境の場所（pyvenv.cfg のある所）。無ければ None。"""
    if not exe:
        return None
    path = exe if os.path.isabs(exe) else (shutil.which(exe, path=(env or {}).get("PATH")) if "/" not in exe else None)
    if not path:
        return None
    d = os.path.dirname(os.path.abspath(path))
    for cand in (os.path.dirname(d), d):
        if os.path.isfile(os.path.join(cand, "pyvenv.cfg")):
            return cand
    return None


def _entry_hash(path: str) -> bytes:
    if os.path.islink(path):
        return b"L" + os.readlink(path).encode("utf-8", "surrogateescape")
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).digest()
    except OSError:
        raise JobError("未追跡のファイルを読めない") from None


def _input_hashes(paths: list[str]) -> list[str]:
    out = []
    for p in paths:
        try:
            with open(p, "rb") as f:
                out.append(hashlib.sha256(f.read()).hexdigest())
        except OSError:
            raise JobError("入力のファイルを読めない") from None
    return out


def _env_summary(argv0: str, env: dict) -> dict:
    exe = shutil.which(argv0, path=env.get("PATH")) or argv0
    h = hashlib.sha256(json.dumps({k: env.get(k) for k in PASS_ENV}, sort_keys=True).encode()).hexdigest()
    return {"exe_sha256": hashlib.sha256(os.path.realpath(exe).encode()).hexdigest(), "env_sha256": h}


def job_key(argv: list[str], cwd: str, inputs: list[str], src: Source | None = None) -> tuple[str, dict]:
    """(要約, 記録に残す構成)。src が None なら写さない（--no-snapshot）。"""
    h = hashlib.sha256()
    h.update(json.dumps(argv).encode())
    h.update(os.path.realpath(cwd).encode())
    h.update((src.digest if src else "no-snapshot").encode())
    in_hashes = _input_hashes(inputs)
    for d in in_hashes:
        h.update(d.encode())
    meta = {"command": os.path.basename(argv[0]), "command_sha256": hashlib.sha256(json.dumps(argv).encode()).hexdigest(),
            "commit": src.commit if src else None, "dirty": (bool(src.diff) or bool(src.untracked)) if src else None,
            "snapshot": src.summary() if src else None, "inputs_sha256": in_hashes}
    return h.hexdigest(), meta


# ---------------------------------------------------------------- 状態

class State:
    """--state は全体の状態の場所。ジョブは役割ごとの <state>/<r>/jobs/、GPU の鍵は全体の <state>/locks/gpu。"""

    def __init__(self, d: str, role: str):
        if not LABEL_RE.match(role):
            raise JobError("役割の名前の形が違う")
        self.d, self.role = d, role
        self.jobs = os.path.join(d, role, "jobs")

    def rec(self, jid: str) -> str:
        return os.path.join(self.jobs, f"{jid}.json")

    def argv(self, jid: str) -> str:
        return os.path.join(self.jobs, f"{jid}.argv")

    def src(self, jid: str) -> str:
        return os.path.join(self.jobs, f"{jid}.src")

    def out(self, jid: str) -> str:
        """ジョブの出力の場所（ARH_JOB_OUTPUT）。投入し直しても消さない。"""
        return os.path.join(self.jobs, f"{jid}.out")

    def stop_mark(self, jid: str) -> str:
        """`arh job stop` が止める前に置く印（人の意図した停止。記録と別のファイルにして、本体の書き込みと競わない）。"""
        return os.path.join(self.jobs, f"{jid}.stop")

    def submit_lock(self, jid: str) -> str:
        return os.path.join(self.jobs, ".locks", f"submit-{jid}")

    def rec_lock(self, jid: str) -> str:
        """親（投入・再開）が pid を足す書き込みと、子（_exec）の最初の書き込みを直列にする鍵（記録の形は変えない）。
        親が記録を読んでから書く間に、子の書いた phase・end_reason を古い中身で消していた（CI の揺れ、#1 7492981468）。"""
        return os.path.join(self.jobs, ".locks", f"rec-{jid}")

    def gpu_lock(self) -> str:
        return os.path.join(self.d, "locks", "gpu")


def _proc_start(pid: int) -> str | None:
    try:
        with open(f"/proc/{pid}/stat", encoding="ascii", errors="replace") as f:
            return f.read().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return None


def _ts(s) -> float | None:
    try:
        return datetime.strptime(str(s), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


def running(rec: dict | None, now: float | None = None) -> bool:
    """記録の上で動いているか（pid と開始の時刻の一致）。投入の直後（submitted、本体が記録を書く前）も動作中とみなす。"""
    if rec and rec.get("status") == "submitted":
        t = _ts(rec.get("submitted_at"))
        return t is not None and (time.time() if now is None else now) - t < SUBMIT_GRACE
    if not rec or rec.get("status") != "running":
        return False
    pid, st = rec.get("pid"), rec.get("proc_start")
    return isinstance(pid, int) and st is not None and _proc_start(pid) == st


def end_reason_of(rec: dict | None, state: "State | None" = None) -> str | None:
    """記録の終わり方。running のままプロセスが無い = interrupted（包むプロセスごと止まった）。ただし stop の印が
    あれば stopped（止める待ちが切れて包むプロセスごと SIGKILL された形。E の判定 PR #50 の Minor 1）。"""
    if not rec:
        return None
    if rec.get("status") == "running" and not running(rec):
        if state is not None and isinstance(rec.get("id"), str) and os.path.isfile(state.stop_mark(rec["id"])):
            return "stopped"
        return "interrupted"
    return rec.get("end_reason")


def manager_states(run=subprocess.run) -> dict:
    """系と利用者の systemd の状態（`is-system-running` の出力。停止中なら stopping）。問い合わせられなければ None。"""
    out: dict = {}
    for name, argv in (("system", ["systemctl", "is-system-running"]),
                       ("user", ["systemctl", "--user", "is-system-running"])):
        try:   # 状態が running 以外だと終了の値が 0 でないので、出力だけを見る
            p = run(argv, capture_output=True, text=True, timeout=MANAGER_QUERY_TIMEOUT)
            lines = (p.stdout or "").strip().splitlines()
            out[name] = lines[0].strip()[:32] if lines else None
        except (OSError, subprocess.SubprocessError):
            out[name] = None
    return out


def term_reason(state: State, jid: str, states: dict) -> str:
    """止められた（シグナル）ジョブの終わり方：stop の印 → stopped、系か利用者の systemd が停止中 → interrupted
    （再起動・停止による中断。再開する物）、ほか → killed（送り手の分からない停止）。#27。"""
    if os.path.isfile(state.stop_mark(jid)):
        return "stopped"
    if "stopping" in states.values():
        return "interrupted"
    return "killed"


def _clear_stop(state: State, jid: str) -> None:
    try:
        os.unlink(state.stop_mark(jid))
    except FileNotFoundError:
        pass


class _Terminated(Exception):
    """子を起こす前に SIGTERM を受けた（GPU の待ちの間など）。"""


SYSTEMCTL_TIMEOUT = 60      # systemctl・systemd-run の時間の上限（秒。戻らないと投入・停止も戻らない：#70 の 3）


TIMED_OUT = 124             # _call の時間切れ（呼び出し側は状態を確かめてから終わり方を決める）


def _call(run, argv: list[str], timeout: float = SYSTEMCTL_TIMEOUT):
    """時間の上限つきで呼ぶ。時間切れは終了 124、起動できないは終了 1 として返す。"""
    try:
        return run(argv, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(argv, TIMED_OUT, "", "")
    except (OSError, subprocess.SubprocessError):
        return subprocess.CompletedProcess(argv, 1, "", "")


def _quiet(run, argv: list[str]) -> None:
    _call(run, argv)


def systemd_active(unit: str, run=subprocess.run) -> bool | None:
    try:
        p = run(["systemctl", "--user", "is-active", unit], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    s = p.stdout.strip()
    if s in ("active", "activating", "deactivating", "reloading", "refreshing"):
        return True
    if s in ("inactive", "failed"):
        return False
    return None             # 空（バスに接続できない など）・知らない値は確かめられない（起動しない）


# ---------------------------------------------------------------- 起動


def _launch_result(state: "State", jid: str, p: subprocess.CompletedProcess, run) -> None:
    """systemd-run の結果。時間切れなら unit の状態を確かめる：動いていれば起動した（C の軽微 3、PR #74）、
    **分からなければ「不明」と記録して、終わりにしない**（起動したかもしれない。C の軽微 2、PR #78）。"""
    if p.returncode == 0:
        return
    if p.returncode == TIMED_OUT:
        act = systemd_active(jid, run)
        if act:
            return
        if act is None:
            write_json(state.rec(jid), {**read_json(state.rec(jid)), "launch": "unknown"})
            raise JobError("systemd-run が時間切れで、unit の状態が分からない（起動したかもしれないので、記録は終わりにしない）", 1)
    write_json(state.rec(jid), {**read_json(state.rec(jid)), "status": "ended", "end_reason": "launch-failed"})
    raise JobError("systemd-run が失敗した" + ("（時間切れ）" if p.returncode == TIMED_OUT else ""), 1)

def unit_name(label: str, key: str) -> str:
    return f"arh-job-{label}-{key[:12]}"


def systemd_argv(unit: str, wrapper: list[str], cwd: str, cpu_quota: str | None, mem: str | None,
                 timeout: str | None, threads: int, env: dict | None = None) -> list[str]:
    a = ["systemd-run", "--user", f"--unit={unit}", "--collect", "--no-block", f"--working-directory={cwd}",
         "-p", "KillMode=control-group"]
    if cpu_quota:
        a += ["-p", f"CPUQuota={cpu_quota}"]
    if mem:
        a += ["-p", f"MemoryMax={mem}", "-p", "MemorySwapMax=0"]
    if timeout:
        a += ["-p", f"RuntimeMaxSec={timeout}"]
    for v in THREAD_VARS:
        a.append(f"--setenv={v}={threads}")
    for k in PASS_ENV:          # 呼び出し側の主要な環境を明示で渡す（利用者の unit は引き継がない）
        if env and env.get(k) is not None:
            a.append(f"--setenv={k}={env[k]}")
    return a + ["--"] + wrapper


def run_job(state: State, argv: list[str], cwd: str, label: str = "job", gpu: bool = False, gpu_wait: float = 0.0,
            cpu_quota: str | None = None, mem: str | None = None, timeout: str | None = None, threads: int = 1,
            inputs: list[str] = (), launcher: str = "systemd", run=subprocess.run, snapshot: bool = True,
            snapshot_max: int = SNAPSHOT_MAX, reuse_src: bool = False, fresh: bool = False,
            allow_live_source: bool = False) -> dict:
    if not argv:
        raise JobError("コマンドが無い")
    if not LABEL_RE.match(label):
        raise JobError("ラベルは英小文字・数字・- の 41 字まで")
    if launcher == "direct":
        if os.environ.get(DIRECT_ENV) != "1":
            raise JobError("--launcher direct は試験の専用（包むプロセスが止まると計算が残り、GPU の鍵が解放される）")
        if cpu_quota or mem or timeout:
            raise JobError("--launcher direct は上限（--cpu-quota・--mem・--timeout）を適用できない")
    if gpu and not os.path.isfile(state.gpu_lock()):
        raise JobError("GPU の鍵のファイルが無い（デプロイが作る）")
    env = dict(os.environ)
    inputs = [os.path.realpath(os.path.join(cwd, p)) for p in inputs]   # resume が別の場所から読めるよう絶対に（C の軽微 2）
    src = Source(cwd, snapshot_max) if snapshot else None
    # 解釈系（argv[0]）は環境であってソースでない：相対のパスは作業の場所から解いて調べる（C の軽微。cwd="/" で黙って空にならない）
    a0 = argv[0]
    abs0 = os.path.abspath(os.path.join(cwd, a0)) if ("/" in a0 and not os.path.isabs(a0)) else a0
    # 有効化した仮想環境（VIRTUAL_ENV）は、コマンドの形（sh -c・env -S など）によらず毎回確かめる（C の判定 PR #42：後退の直し）。
    # 加えて、コマンドの中から見つけた解釈系の候補を 1 つずつ確かめる
    cands, checked_all = interpreters(argv, cwd)
    live = (src.editable_installs(env, None) + sum(src.editable_installs(env, [c]) for c in cands) if src else 0)
    if live and not allow_live_source:
        raise JobError("仮想環境の editable install が作業のツリーを指している（写しでなく作業のツリーのコードが動く）。"
                       "そのまま動かすなら --allow-live-source を明示（記録に残る）")
    key, meta = job_key(argv, cwd, list(inputs), src)
    jid = unit_name(label, key)
    with _flock(state.submit_lock(jid)):     # 同じジョブの同時の投入を直列に
        if os.path.lexists(state.rec(jid)) and read_json(state.rec(jid)) is None:
            raise JobError("そのジョブの記録が読めない（動いているかを確かめられない）")
        rec = read_json(state.rec(jid))
        busy = running(rec)
        if launcher == "systemd":
            act = systemd_active(jid, run)
            if act is None:
                raise JobError("ジョブの状態を確かめられない（systemd に問い合わせられない）")
            busy = busy or act
        if busy:
            raise JobError("同じジョブが動いている（重複を拒否）", 3)
        run_argv, run_env = list(argv), {}
        if src is not None:
            dest = state.src(jid)
            renamed: list[tuple[str, str]] = []
            if os.path.lexists(dest) and not reuse_src:
                # 前の実行の写しには結果・途中の保存がありうる：黙って消さない（C の重要 1・E の Major 1）
                if not fresh:
                    raise JobError("前の実行の写しがある（結果・途中の保存を含みうる）。続けるなら resume、"
                                   "作り直すなら --fresh（前の写しは名前を変えて残す）", 3)
                stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
                for old in (dest, state.out(jid)):   # 出力の場所も名前を変えて残す（E の判定 PR #32 の Minor）
                    if os.path.lexists(old):
                        os.rename(old, f"{old}.prev-{stamp}")
                        renamed.append((old, f"{old}.prev-{stamp}"))
            try:
                run_cwd = os.path.join(dest, src.rel) if reuse_src and os.path.isdir(dest) else src.make(dest)
                # 作業のツリーを指す PYTHONPATH・コマンドの絶対のパスは写しに置き換える（C の重要 2）
                if env.get("PYTHONPATH"):
                    run_env["PYTHONPATH"] = os.pathsep.join(src.to_snapshot(x, dest) if x and src.under_top(x) else x
                                                            for x in env["PYTHONPATH"].split(os.pathsep))
                run_argv = [src.to_snapshot(a, dest) if os.path.isabs(a) and src.under_top(a) else a for a in argv]
                if venv_of(abs0, env):
                    run_argv[0] = abs0      # 仮想環境の解釈系は元の場所のまま（作業のツリーの中の .venv は無視され、写しに無い）
                elif "/" in a0 and not os.path.exists(run_argv[0] if os.path.isabs(run_argv[0])
                                                      else os.path.join(run_cwd, run_argv[0])):
                    shutil.rmtree(dest, ignore_errors=True)
                    raise JobError("コマンドの実行の物が写しに無い（無視されたファイルなど）。仮想環境の解釈系なら pyvenv.cfg の場所を確かめる")
            except BaseException:
                # --fresh の途中で止まった（拒否・容量の不足・中断など、例外の種類を問わず）：作りかけの写しを消し、
                # 前の写しと出力を元の名前に戻す（C・E の判定 PR #42）
                if renamed:
                    if os.path.lexists(dest):
                        shutil.rmtree(dest, ignore_errors=True)
                    for old, moved in renamed:
                        if not os.path.lexists(old):
                            os.rename(moved, old)
                raise
        else:
            run_cwd = os.path.realpath(cwd)
        os.makedirs(state.out(jid), mode=0o700, exist_ok=True)
        meta["live_source"] = bool(live)
        # False = シェルの文字列・前置きの変数などで中を調べきれていない、または --no-snapshot で確かめていない（未確認）
        meta["interpreters_checked_all"] = checked_all and src is not None
        meta["argv_rewritten"] = run_argv != list(argv)
        rewritten = [i for i, (a0, a1) in enumerate(zip(argv, run_argv)) if a0 != a1]
        os.makedirs(os.path.dirname(state.argv(jid)), exist_ok=True)
        fd = os.open(state.argv(jid), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"argv": argv, "run_argv": run_argv, "run_env": run_env, "out": state.out(jid),
                       "cwd": os.path.realpath(cwd), "run_cwd": run_cwd, "label": label, "gpu": gpu,
                       "gpu_wait": gpu_wait, "cpu_quota": cpu_quota, "mem": mem, "timeout": timeout, "threads": threads,
                       "inputs": list(inputs), "snapshot": snapshot, "inputs_sha256": meta["inputs_sha256"]}, f)
        prev_end = end_reason_of(rec, state)   # 印を消す前に読む
        _clear_stop(state, jid)     # 前の実行の stop の印を、この実行の終わり方に持ち込まない
        write_json(state.rec(jid), {"id": jid, "key": key, "label": label, "status": "submitted", "submitted_at": iso(),
                                    "gpu": gpu, "threads": threads, **meta, **_env_summary(argv[0], env),
                                    "launcher": launcher, "previous_end": prev_end,
                                    "resumed": bool(reuse_src)})
        wrapper = [sys.executable, "-I", SELF, "--state", state.d, "--role", state.role, "_exec", jid]
        if launcher == "systemd":
            _quiet(run, ["systemctl", "--user", "reset-failed", jid])
            p = _call(run, systemd_argv(jid, wrapper, run_cwd, cpu_quota, mem, timeout, threads, {**env, **run_env}))
            _launch_result(state, jid, p, run)
            return {"id": jid, "unit": jid, "launched": "systemd", "rewritten_args": rewritten}
        env = dict(env, **run_env, **{v: str(threads) for v in THREAD_VARS})
        proc = subprocess.Popen(wrapper, cwd=run_cwd, env=env, start_new_session=True)
        # 投入の排他の中で、包むプロセスの pid を先に記録する（本体が記録を書く前の重複の確認のすき間を無くす）
        st = None
        for _ in range(50):
            st = _proc_start(proc.pid)
            if st:
                break
            time.sleep(0.01)
        with _flock(state.rec_lock(jid)):     # 子の最初の書き込みと直列（読んでから書く間に子の書いた物を消さない）
            cur = read_json(state.rec(jid)) or {}
            if cur.get("status") == "submitted":
                write_json(state.rec(jid), {**cur, "status": "running", "pid": proc.pid, "proc_start": st})
        return {"id": jid, "pid": proc.pid, "launched": "direct", "rewritten_args": rewritten, "_proc": proc}


class _flock:
    def __init__(self, path: str, wait: float | None = None):
        self.path, self.wait, self.fd = path, wait, None

    def __enter__(self):
        try:   # 既にある鍵のファイル（GPU の鍵はデプロイが作る root の 0644）は読み取りの開き方で flock を取る
            self.fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            self.fd = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        if self.wait is None:
            fcntl.flock(self.fd, fcntl.LOCK_EX)
            return True
        end = time.monotonic() + self.wait
        while True:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return True
            except BlockingIOError:
                if time.monotonic() >= end:
                    os.close(self.fd)
                    self.fd = None
                    return False
                time.sleep(0.1)

    def __exit__(self, *a):
        if self.fd is not None:
            os.close(self.fd)   # 閉じれば解放（プロセスが死んでも OS が解放する）


def exec_job(state: State, jid: str) -> int:
    """unit（または直接の起動）の中身。GPU の排他を、このプロセスが持つ。"""
    spec = read_json(state.argv(jid))
    pid = os.getpid()
    with _flock(state.rec_lock(jid)):         # 親の pid の書き込みと直列：鍵の中で読み直してから書く
        rec = read_json(state.rec(jid)) or {}
        if not spec:
            write_json(state.rec(jid), {**rec, "status": "ended", "end_reason": "spec-missing", "ended_at": iso()})
            return 2
        write_json(state.rec(jid), {**rec, "status": "running", "pid": pid, "proc_start": _proc_start(pid),
                                    "phase": "waiting-gpu" if spec.get("gpu") else "starting"})
    rec = read_json(state.rec(jid)) or rec
    term: dict = {"sig": None, "child": None, "launching": False, "forwarded": False, "done": False}

    def forward() -> None:
        term["forwarded"] = True
        try:
            term["child"].send_signal(term["sig"])
        except ProcessLookupError:
            pass

    def on_term(sig, _frame):
        if term["done"]:
            return      # 子が終わった後（記録を書いている間）：完了した計算を止められた物にしない（E の判定 PR #50 の参考）
        first = term["sig"] is None
        if first:
            term["sig"] = sig
        if term["child"] is not None:
            forward()
        elif term["launching"]:
            return      # 子を起こしている最中：起こし終わってから渡す（子を残したまま記録を閉じない）
        elif first:
            raise _Terminated()
        # 子を起こす前の 2 回目以降（1 回目の記録を閉じている最中）は無視する：閉じる処理の外へ抜けて、記録が
        # running のまま残らないように（C・E の判定 PR #50）
    signal.signal(signal.SIGTERM, on_term)   # 子を起こす前（GPU の待ちの間）の停止も、終わり方を記録する

    def ended(reason: str, **extra) -> None:
        write_json(state.rec(jid), {**(read_json(state.rec(jid)) or rec), "status": "ended", "end_reason": reason,
                                    "ended_at": iso(), **extra})

    def by_signal(**extra) -> str:
        states = manager_states()
        reason = term_reason(state, jid, states)
        ended(reason, term_signal=signal.Signals(term["sig"]).name if term["sig"] else None, manager_state=states,
              stop_requested=os.path.isfile(state.stop_mark(jid)), **extra)
        return reason

    lock, got = None, False
    try:
        if spec.get("gpu") and not os.path.isfile(state.gpu_lock()):
            ended("gpu-lock-missing")
            return 2
        lock = _flock(state.gpu_lock(), wait=float(spec.get("gpu_wait") or 0)) if spec.get("gpu") else None
        got = lock.__enter__() if lock else True
        if not got:
            ended("gpu-busy")
            return 3
        # 実行の直前（GPU の鍵を取った後）に入力を確かめ直す：待ちの間に変わっていれば動かさない（E の Major 2）
        try:
            now_in = _input_hashes(spec.get("inputs") or [])
        except JobError:
            now_in = None
        if now_in != spec.get("inputs_sha256", now_in):
            ended("inputs-changed")
            return 3
        write_json(state.rec(jid), {**(read_json(state.rec(jid)) or rec), "status": "running", "phase": "running",
                                    "started_at": iso()})
        term["launching"] = True
        try:
            child = subprocess.Popen(spec.get("run_argv") or spec["argv"], cwd=spec.get("run_cwd") or spec["cwd"],
                                     env=dict(os.environ, **(spec.get("run_env") or {}), ARH_JOB_ORIGIN=spec["cwd"],
                                              ARH_JOB_OUTPUT=spec.get("out") or ""))
        except OSError:
            if term["sig"] is not None:
                by_signal(exit_code=None)
            else:
                ended("failed", exit_code=None)
            return 1
        term["child"] = child
        if term["sig"] is not None and not term["forwarded"]:     # 起こしている最中に受けた SIGTERM を子に渡す
            forward()
        code = child.wait()
        term["done"] = True
        try:
            changed = _input_hashes(spec.get("inputs") or []) != spec.get("inputs_sha256", [])
        except JobError:
            changed = True
        if term["sig"] is not None or code < 0:
            # 止められた：stop（人の意図）・interrupted（系の停止）・killed（ほか）を分ける。SIGTERM の後に子が
            # 0 で終わっても（途中の保存をして終わる計算など）、止められた物として記録する（resume で続けられる）
            by_signal(exit_code=code, inputs_changed_during_run=changed)
            return 1
        ended("completed" if code == 0 else "failed", exit_code=code, inputs_changed_during_run=changed)
        return 0 if code == 0 else 1
    except _Terminated:
        by_signal(exit_code=None)
        return 1
    finally:
        if lock and got:
            lock.__exit__()


# ---------------------------------------------------------------- 停止・一覧・再開

def _pid_belongs_to_job(pid: int, state: State) -> str | None:
    """PID がジョブ（記録の pid と開始の時刻が一致、または cgroup が arh-job- の unit）なら、そのジョブの ID。"""
    try:
        with open(f"/proc/{pid}/cgroup", encoding="utf-8") as f:
            cg = f.read()
    except OSError:
        return None
    m = re.search(r"/(arh-job-[a-z0-9-]+-[0-9a-f]{12})\.(?:service|scope)", cg)
    if m:
        return m.group(1)
    jobs = state.jobs
    for name in os.listdir(jobs) if os.path.isdir(jobs) else []:
        if name.endswith(".json"):
            rec = read_json(os.path.join(jobs, name))
            if rec and rec.get("pid") == pid and rec.get("status") == "running" and running(rec):
                return rec.get("id")
    return None


def _mark_stop(state: State, jid: str) -> bool:
    """止める前に stop の印を置く（記録のあるジョブだけ）。置いたら True。"""
    if read_json(state.rec(jid)) is None:
        return False
    write_json(state.stop_mark(jid), {"requested_at": iso()})
    return True


def stop(state: State, unit: str | None = None, pid: int | None = None, run=subprocess.run) -> dict:
    if (unit is None) == (pid is None):
        raise JobError("--unit か --pid のどちらか 1 つを指定する")
    if unit is not None:
        if not UNIT_RE.match(unit):
            raise JobError("unit の名前の形が違う（arh-job-<ラベル>-<12 桁の 16 進>。名前の一致では止めない）")
        mark = _mark_stop(state, unit)
        p = _call(run, ["systemctl", "--user", "stop", unit], 120)
        if p.returncode == TIMED_OUT:
            # 時間切れ：止まっている途中かもしれない。印は残し、状態を確かめてから決める（C の判定 PR #74 の軽微 3）
            act = systemd_active(unit, run)
            if act is False:
                return {"stopped": unit, "note": "systemctl stop は時間切れだったが、unit は止まっている"}
            raise JobError("systemctl --user stop が時間切れ（unit の状態は "
                           + ("動作中" if act else "不明") + "。stop の印は残した）", 1)
        if p.returncode != 0:
            if mark:
                _clear_stop(state, unit)    # 止められなかった：後の別の停止を stopped と読まない
            raise JobError("systemctl --user stop が失敗した", 1)
        return {"stopped": unit}
    jid = _pid_belongs_to_job(pid, state)
    if jid is None:
        raise JobError("その PID は arh のジョブではない（止めない）")
    mark = _mark_stop(state, jid)
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        if mark:
            _clear_stop(state, jid)
        raise
    return {"stopped_pid": pid, "job": jid}


def status(state: State) -> list[dict]:
    out = []
    jobs = state.jobs
    for name in sorted(os.listdir(jobs)) if os.path.isdir(jobs) else []:
        if name.endswith(".json"):
            rec = read_json(os.path.join(jobs, name)) or {}
            out.append({k: rec.get(k) for k in ("id", "status", "exit_code", "submitted_at",
                                                  "started_at", "ended_at", "command", "commit", "dirty", "gpu")}
                       | {"alive": running(rec), "end_reason": end_reason_of(rec, state)})
    return out


def resume(state: State, jid: str, launcher: str = "systemd", run=subprocess.run) -> dict:
    rec = read_json(state.rec(jid))
    spec = read_json(state.argv(jid))
    if not rec or not spec:
        raise JobError("そのジョブの記録が無い")
    if end_reason_of(rec, state) == "completed":
        raise JobError("そのジョブは正常に終わっている（再開しない）")
    if running(rec):
        raise JobError("そのジョブは動いている（重複を拒否）", 3)
    now_in = _input_hashes(spec["inputs"])
    if now_in != spec.get("inputs_sha256", now_in):
        raise JobError("入力のファイルが前の投入から変わった（再開しない。新しいジョブとして run で投入する）", 3)
    if spec.get("snapshot", True):
        # 同じ写しで動かす：作業の場所が変わっていても、前の投入と同じ内容を動かす
        run_cwd = spec.get("run_cwd")
        if not run_cwd or not os.path.isdir(run_cwd):
            raise JobError("前の投入の写しが無い（再開しない）")
        return _relaunch(state, jid, rec, spec, run_cwd, launcher, run)
    return run_job(state, spec["argv"], spec["cwd"], spec["label"], spec["gpu"], spec["gpu_wait"], spec["cpu_quota"],
                   spec["mem"], spec["timeout"], spec["threads"], spec["inputs"], launcher, run, snapshot=False)


def _relaunch(state: State, jid: str, rec: dict, spec: dict, run_cwd: str, launcher: str, run) -> dict:
    """同じ ID・同じ写しで起動し直す（resume）。"""
    if launcher == "direct" and os.environ.get(DIRECT_ENV) != "1":
        raise JobError("--launcher direct は試験の専用")
    with _flock(state.submit_lock(jid)):
        rec = read_json(state.rec(jid))            # 鍵の中で読み直す（2 本の resume の競合。C の軽微 1）
        if rec is None:
            raise JobError("そのジョブの記録が読めない")
        if running(rec):
            raise JobError("そのジョブは動いている（重複を拒否）", 3)
        if launcher == "systemd":
            act = systemd_active(jid, run)
            if act is None:
                raise JobError("ジョブの状態を確かめられない（systemd に問い合わせられない）")
            if act:
                raise JobError("同じジョブが動いている（重複を拒否）", 3)
        prev_end = end_reason_of(rec, state)
        _clear_stop(state, jid)
        write_json(state.rec(jid), {**rec, "status": "submitted", "submitted_at": iso(), "previous_end": prev_end,
                                    "resumed": True, "resume_count": int(rec.get("resume_count") or 0) + 1,
                                    "pid": None, "proc_start": None, "end_reason": None, "exit_code": None})
        wrapper = [sys.executable, "-I", SELF, "--state", state.d, "--role", state.role, "_exec", jid]
        if launcher == "systemd":
            _quiet(run, ["systemctl", "--user", "reset-failed", jid])
            p = _call(run, systemd_argv(jid, wrapper, run_cwd, spec["cpu_quota"], spec["mem"], spec["timeout"],
                                        spec["threads"], {**os.environ, **(spec.get("run_env") or {})}))
            _launch_result(state, jid, p, run)
            return {"id": jid, "unit": jid, "launched": "systemd", "resumed": True}
        env = dict(os.environ, **(spec.get("run_env") or {}), **{v: str(spec["threads"]) for v in THREAD_VARS})
        proc = subprocess.Popen(wrapper, cwd=run_cwd, env=env, start_new_session=True)
        st = None
        for _ in range(50):
            st = _proc_start(proc.pid)
            if st:
                break
            time.sleep(0.01)
        with _flock(state.rec_lock(jid)):     # 子の最初の書き込みと直列（run_job と同じ）
            cur = read_json(state.rec(jid)) or {}
            if cur.get("status") == "submitted":
                write_json(state.rec(jid), {**cur, "status": "running", "pid": proc.pid, "proc_start": st})
        return {"id": jid, "pid": proc.pid, "launched": "direct", "resumed": True, "_proc": proc}


# ---------------------------------------------------------------- 入口

class _Parser(argparse.ArgumentParser):
    def error(self, message):
        sys.stderr.write(json.dumps({"error": "引数の誤り（使い方は --help）"}, ensure_ascii=False) + "\n")
        raise SystemExit(2)


def main(argv: list[str] | None = None) -> int:
    p = _Parser(prog="job")
    p.add_argument("--state", required=True, help="全体の状態の場所（設定の deploy.state）")
    p.add_argument("--role", required=True, help="役割（ジョブの記録は <state>/<役割>/jobs/）")
    sub = p.add_subparsers(dest="cmd", required=True, parser_class=_Parser)
    r = sub.add_parser("run")
    r.add_argument("--label", default="job")
    r.add_argument("--gpu", action="store_true")
    r.add_argument("--gpu-wait", type=float, default=0.0)
    r.add_argument("--cpu-quota")
    r.add_argument("--mem")
    r.add_argument("--timeout")
    r.add_argument("--threads", type=int, default=1)
    r.add_argument("--input", action="append", default=[])
    r.add_argument("--launcher", choices=["systemd", "direct"], default="systemd")
    r.add_argument("--no-snapshot", action="store_true", help="ソースの写しを作らない（明示。記録に残る）")
    r.add_argument("--snapshot-max", type=int, default=SNAPSHOT_MAX)
    r.add_argument("--fresh", action="store_true", help="前の実行の写しがあっても作り直す（前の写しは名前を変えて残す）")
    r.add_argument("--allow-live-source", action="store_true",
                   help="editable install が作業のツリーを指していても動かす（写しが効かない。記録に残る）")
    r.add_argument("command", nargs=argparse.REMAINDER)
    s = sub.add_parser("stop")
    s.add_argument("--unit")
    s.add_argument("--pid", type=int)
    sub.add_parser("status")
    rs = sub.add_parser("resume")
    rs.add_argument("id")
    rs.add_argument("--launcher", choices=["systemd", "direct"], default="systemd")
    e = sub.add_parser("_exec")
    e.add_argument("id")
    try:
        a = p.parse_args(argv)
    except SystemExit as ex:
        return int(ex.code or 0)
    try:
        st = State(a.state, a.role)
        if a.cmd == "run":
            cmd = a.command[1:] if a.command[:1] == ["--"] else a.command
            if a.threads < 1:
                raise JobError("--threads は 1 以上")
            res = run_job(st, cmd, os.getcwd(), a.label, a.gpu, a.gpu_wait, a.cpu_quota, a.mem, a.timeout,
                          a.threads, a.input, a.launcher, snapshot=not a.no_snapshot, snapshot_max=a.snapshot_max,
                          fresh=a.fresh, allow_live_source=a.allow_live_source)
            res.pop("_proc", None)
        elif a.cmd == "stop":
            res = stop(st, a.unit, a.pid)
        elif a.cmd == "status":
            res = {"jobs": status(st)}
        elif a.cmd == "resume":
            res = resume(st, a.id, a.launcher)
            res.pop("_proc", None)
        else:
            return exec_job(st, a.id)
    except JobError as ex:
        sys.stderr.write(json.dumps({"error": str(ex)}, ensure_ascii=False) + "\n")
        return ex.code
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
