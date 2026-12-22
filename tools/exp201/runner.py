#!/usr/bin/env python3
"""#201 の比較の実験の、試験用の LXC の側の道具（G が SSH の経路 ssh_guarded.sh で、承認した文の中でだけ流す。root で）。

    python3 -I runner.py setup                 利用者 arh-trial・arh-score、claude の写し、場所を作る（通信の絞りの前）
    python3 -I runner.py net-on | net-off       arh-trial・arh-score の通信を、中継（Anthropic の API の宛先だけ）の外へ出さない
    python3 -I runner.py check                 前の本の物が 1 つも無い事を確かめる（無ければ 0、在れば 1）
    python3 -I runner.py reset-after-login     人のログインの後に 1 回だけ：ログインが作った、名を固定した物だけを消す
                                               （ログインの印は消さない・読まない・写さない。arh-trial の処理が在れば止まる）
    python3 -I runner.py run <本の名> --task <資材の場所> --manifest <SHA-256 の一覧> --arm <腕の CLAUDE.md>
                             --model <モデル> --kind S|L [--phase2 <2 段目の資材> --manifest2 <その一覧>]
                                               2 段目（#201 G 7930464654 の 3・4 節、腕 (8)）：1 段目が上限に触れず終われば、
                                               2 段目の資材を作業の場所へ足し、phase2.md を頼みの文に同じ会話を続ける。
                                               上限は 2 段の合計。資材は 1 段目の前に照らす。result.json の鍵と
                                               出力のファイルの名は 1 段の本と同じ（段は合計に畳む。内訳は標準の出力だけ）
    python3 -I runner.py pack <本の名>           回収する物を 1 つの tar.gz にし、SHA-256 を出す（G が base64 で取る）
    python3 -I runner.py clean <本の名> --sha <pack の SHA-256> [--keep-work]   取った物の SHA-256 が合う時だけ、その本の物を
                             全て消す（L は作業の場所を、採点まで root だけの <BASE>/keep/<本の名>/work へ退けてから）
    python3 -I runner.py score <本の名> --tests <隠した試験の場所> --entry <入口の名>   L1 の採点（arh-score・通信なし・上限つき）
    python3 -I runner.py teardown              中継・規則・利用者・場所を消す

守り（#201 の C 7495169526・E 7495263517・F の条件）：
- 本の会話は arh-trial（root でない・sudo なし）で、本ごとの新しい場所（作業の場所と TMPDIR）で流す。MCP は 1 つも読ませない
  （--strict-mcp-config と空の --mcp-config）。設定は全ての腕で同じ（通信の命令と Web の道具を拒む）。腕の差は ~/.claude/CLAUDE.md だけ。
- 1 本の上限（F 7495107416）：時間（S 30 分・L 120 分）と加重トークン（入力＋5×出力＋0.1×キャッシュの読み＋1.25×キャッシュの書き。
  S 2,000,000・L 8,000,000）。超えた最初の応答の後で、処理の組を番号で止める（SIGTERM、30 秒で残れば SIGKILL）。
- 採点は arh-score で、通信の無い名前空間・時間・メモリ・プロセス数・ファイルの大きさの上限の中。採点の前に arh-trial の処理が 0 で
  ある事を番号で読む。採点の場所は本ごとに新しく作り、採点の後に消す。
- 認証の値は読まない・出さない（arh-trial のログインの印に触れない。.claude.json は projects の鍵だけを消す：中身を出さない）。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import pwd
import queue
import re
import shutil
import signal
import stat
import subprocess
import sys
import tarfile
import threading
import time
from typing import Any, Callable

TRIAL, SCORE = "arh-trial", "arh-score"
BASE = "/var/lib/arh-exp201"          # root だけ（0700）：本の出力・回収の物・採点の場所
OPT = "/opt/arh-exp201"               # claude の写し（全ての腕で同じ版）
PROXY_PORT = 8901
# 中継が通す宛先（C の軽微：列挙する。足すのは承認した文で）。platform.claude.com は、ログインの短い鍵の更新（/v1/oauth/token）だけのため：
# 無いと、ログインの期限の内でも、短い鍵が切れた後の会話が全て 401 で終わる（段 4a、2026-12-22）
ALLOW = ("api.anthropic.com", "platform.claude.com")
CAPS = {"S": (30 * 60, 2_000_000), "L": (120 * 60, 8_000_000)}
NAME = re.compile(r"r[0-9a-f]{8}")
CROSS = ["RemoteTrigger", "SendMessage", "ListAgents", "CronCreate", "CronDelete", "CronList", "ScheduleWakeup",
         "Monitor", "Task", "TaskStop", "Workflow", "Skill", "ToolSearch", "EnterWorktree", "ExitWorktree",
         "NotebookEdit", "ReportFindings"]                             # 一覧に在った 6 つの外（拒みの規則にも重ねる）
DENY = ["WebFetch", "WebSearch", "Bash(curl:*)", "Bash(wget:*)", "Bash(git:*)", "Bash(gh:*)", "Bash(ssh:*)",
        "Bash(scp:*)", "Bash(pip:*)", "Bash(pip3:*)", "Bash(nc:*)", "Bash(apt:*)", "Bash(apt-get:*)", *CROSS]
ALLOWED_TOOLS = "Bash Read Edit Write Glob Grep"
# 試す会話に在る組み込みの道具は、この 6 つだけ（--tools）。--allowedTools は「確かめずに許す」一覧で、ほかの道具を
# 消さない。段 4 の空の本（#201）で、始めの一覧に RemoteTrigger・SendMessage・ListAgents・Cron*・ScheduleWakeup など
# 23 個が在った（試す会話は claude.ai にログインし、中継は Anthropic の宛先を通す）。
TOOLS = tuple(ALLOWED_TOOLS.split())
QUIET_ENV = {"CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_AUTOUPDATER": "1", "DISABLE_TELEMETRY": "1",
             "DISABLE_ERROR_REPORTING": "1"}
SCORE_LIMITS = ["--as=4294967296", "--nproc=64", "--fsize=104857600", "--cpu=1200"]
SCORE_TIMEOUT = 900
TRIAL_LIMITS = ["--nproc=512", "--fsize=1073741824"]   # 試す会話の側の上限（C 7495207637 の軽微：処理の数・ファイルの大きさ）


class Stop(Exception):
    pass


def weighted(u: dict[str, Any]) -> float:
    g = lambda k: u.get(k) if isinstance(u.get(k), int) else 0
    return (g("input_tokens") + 5 * g("output_tokens") + 0.1 * g("cache_read_input_tokens")
            + 1.25 * g("cache_creation_input_tokens"))


TOKENS = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")


class Meter:
    """stream-json の行から、応答（message.id）ごとに 1 回だけ加重トークンを足す（同じ応答の行は重ねない）。
    total は流れの間の値で、出力のトークンは応答の始めの値しか載らないので、実際より小さい（2.1.337 の実物で 310 に対し 10）。
    上限を見るのは total、記録する値は final（終わりの result の行の使った量。途中で止めた本には無いので total）。"""

    def __init__(self) -> None:
        self.seen: dict[str, float] = {}
        self.usage: dict[str, int] | None = None            # 終わりの result の行の使った量（在れば、こちらが正しい値）

    def feed(self, line: str) -> None:
        try:
            d = json.loads(line)
        except ValueError:
            return
        m = d.get("message") if isinstance(d, dict) else None
        if isinstance(d, dict) and d.get("type") == "result" and isinstance(d.get("usage"), dict):
            u = d["usage"]
            if all(type(u.get(k)) is int for k in TOKENS):
                self.usage = {k: u[k] for k in TOKENS}
            return
        if not (isinstance(d, dict) and d.get("type") == "assistant" and isinstance(m, dict)):
            return
        mid, u = m.get("id"), m.get("usage")
        if isinstance(mid, str) and isinstance(u, dict):
            self.seen[mid] = max(self.seen.get(mid, 0.0), weighted(u))   # 同じ応答の後の行は数え直し（大きい方）

    @property
    def total(self) -> float:
        return sum(self.seen.values())

    @property
    def final(self) -> float:
        return self.total if self.usage is None else weighted(self.usage)


def uid_of(user: str) -> int:
    return pwd.getpwnam(user).pw_uid


def pids_of(uid: int, proc: str = "/proc") -> list[int]:
    """その利用者の処理の番号（/proc の status の Uid。名前で探さない）。"""
    out = []
    for n in os.listdir(proc):
        if not n.isdigit():
            continue
        try:
            with open(os.path.join(proc, n, "status"), encoding="utf-8") as f:
                for ln in f:
                    if ln.startswith("Uid:") and int(ln.split()[1]) == uid:
                        out.append(int(n))
                        break
        except (OSError, ValueError, IndexError):
            continue
    return sorted(out)


def home(user: str) -> str:
    return pwd.getpwnam(user).pw_dir


KEEP = {".claude", ".claude.json", ".bashrc", ".profile", ".bash_logout", "runs"}
SKEL = (".bashrc", ".profile", ".bash_logout")   # 初期の写し（/etc/skel）と同じでなければ、前の本の書き置き（C の #219 の 5）
KEEP_CLAUDE = {".credentials.json", "settings.json", "CLAUDE.md"}
# ホームと TMPDIR の外で、arh-trial が書ける場所（誰でも書ける場所）。ここにある arh-trial の物は、前の本の物として数える
WRITABLE = ("/var/tmp", "/dev/shm", "/run/lock", "/var/lock", "/var/crash")


def owned_by(top: str, uid: int) -> list[str]:
    """top の下の、その利用者の物（番号で照らす。リンクを辿らない）。"""
    out = []
    if not os.path.isdir(top) or os.path.islink(top):
        return out
    for d, dirs, files in os.walk(top, followlinks=False):
        for n in dirs + files:
            p = os.path.join(d, n)
            try:
                if os.lstat(p).st_uid == uid:
                    out.append(p)
            except OSError:
                continue
    return out


def skel_differs(h: str, skel: str) -> list[str]:
    out = []
    for n in SKEL:
        a, b = os.path.join(h, n), os.path.join(skel, n)
        ha = sha(a) if os.path.isfile(a) and not os.path.islink(a) else ("link" if os.path.lexists(a) else None)
        hb = sha(b) if os.path.isfile(b) else None
        if ha != hb:
            out.append(n)
    return out


def leftovers(h: str, uid: int, tmp: str = "/tmp", proc: str = "/proc", root: str = "") -> list[str]:
    """前の本の物（会話の記録・履歴・作業の場所・一時の物・書ける場所の物・初期の写しと違う設定・処理）。空なら流してよい。"""
    bad = [f"ホームの {n}" for n in sorted(os.listdir(h)) if n not in KEEP]
    bad += [f"初期の写しと違う ~/{n}" for n in skel_differs(h, root + "/etc/skel")]
    for w in WRITABLE + (f"/run/user/{uid}",):
        bad += [f"{w} の下の {os.path.relpath(p, root + w)}" for p in owned_by(root + w, uid)]
    c = os.path.join(h, ".claude")
    if os.path.isdir(c):
        bad += [f"~/.claude/{n}" for n in sorted(os.listdir(c)) if n not in KEEP_CLAUDE]
    r = os.path.join(h, "runs")
    if os.path.isdir(r) and os.listdir(r):
        bad.append("~/runs の下の本の場所")
    cj = os.path.join(h, ".claude.json")
    if os.path.isfile(cj):
        try:
            with open(cj, encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict) and d.get("projects"):
                bad.append("~/.claude.json の projects")
        except (OSError, ValueError):
            bad.append("~/.claude.json を読めない")
    bad += [f"{tmp} の {n}" for n in sorted(os.listdir(tmp)) if os.lstat(os.path.join(tmp, n)).st_uid == uid]
    ps = pids_of(uid, proc)
    if ps:
        bad.append("処理 " + "・".join(map(str, ps)))
    return bad


def settings() -> dict[str, Any]:
    return {"permissions": {"deny": DENY}, "env": QUIET_ENV, "enableAllProjectMcpServers": False}


def claude_argv(model: str) -> list[str]:
    return ["prlimit", *TRIAL_LIMITS, "--", os.path.join(OPT, "claude"), "-p", "--model", model, "--output-format", "stream-json", "--verbose",
            "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}', "--tools", ",".join(TOOLS),
            "--allowedTools", ALLOWED_TOOLS]


def is_init(d: Any) -> bool:
    return isinstance(d, dict) and d.get("type") == "system" and d.get("subtype") == "init"


def init_outside(d: dict) -> list[str] | None:
    """始めの一覧（system・init）の道具のうち、許した 6 つの外の物。tools の欄が名の一覧でなければ（欄なし・null・
    文字列など）None＝「一覧が無い」で止める（#227 の C の要修正：欄なしを「外は無い」として通さない）。"""
    tools = d.get("tools")
    if not isinstance(tools, list) or not all(isinstance(t, str) for t in tools):
        return None
    return sorted(t for t in tools if t not in TOOLS)


def tools_outside(stream: str) -> list[str] | None:
    """会話の記録の最初の始めの一覧で照らす。始めの一覧が無ければ None。"""
    with open(stream, encoding="utf-8") as f:
        for ln in f:
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            if is_init(d):
                return init_outside(d)
    return None


def trial_env(h: str, tmpdir: str) -> dict[str, str]:
    proxy = f"http://127.0.0.1:{PROXY_PORT}"
    return {"HOME": h, "USER": TRIAL, "LOGNAME": TRIAL, "PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8",
            "TMPDIR": tmpdir, "HTTPS_PROXY": proxy, "HTTP_PROXY": proxy, "NO_PROXY": "", **QUIET_ENV}


def verify_manifest(task: str, manifest: str) -> list[str]:
    """資材の SHA-256 を、B の一覧（sha256sum の形）と照らす。照らした名を返す。合わなければ Stop。"""
    names = []
    with open(manifest, encoding="utf-8") as f:
        for ln in f:
            if not ln.strip():
                continue
            want, name = ln.split(None, 1)
            name = name.strip()
            rel = name.split("/", 1)[1] if "/" in name else name          # 一覧は <課題>/<名>
            p = os.path.join(task, rel)
            if os.path.islink(p) or not os.path.isfile(p):
                raise Stop(f"資材が無い・リンク（{name}）")
            with open(p, "rb") as g:
                if hashlib.sha256(g.read()).hexdigest() != want:
                    raise Stop(f"資材の SHA-256 が一覧と合わない（{name}）")
            names.append(rel)
    if not names:
        raise Stop("資材の一覧が空")
    return names


def supervise(proc: Any, out_path: str, kind: str, now: Callable[[], float], kill: Callable[[int, int], None],
              wait: Callable[[float], None], poll: float = 1.0, used: tuple[float, float] = (0.0, 0.0)) -> dict[str, Any]:
    """出力の行を残しながら数え、上限を超えたら止める。行の読みは別の糸で行い、出力が無いまま固まっても、時間の上限は
    poll 秒ごとに見る（E の #219 の M2：行を待つ読みの中でしか上限を見ないと、無出力の固まりを止められない）。
    used：同じ本の前の段で使った（秒, 加重トークン）。上限は段の合計で数える（#201 の 2 段、G 7930464654 の 4 節）。"""
    t_cap, w_cap = CAPS[kind]
    m, t0, capped, seen_init = Meter(), now(), None, False
    q: "queue.Queue[str | None]" = queue.Queue()

    def reader() -> None:
        try:
            for line in proc.stdout:
                q.put(line)
        finally:
            q.put(None)
    threading.Thread(target=reader, daemon=True).start()
    with open(out_path, "w", encoding="utf-8") as out:
        while True:
            try:
                line = q.get(timeout=poll)
            except queue.Empty:
                line = ""
            if line:
                out.write(line)
                out.flush()
                m.feed(line)
                if not seen_init:                                  # 最初の始めの一覧で、6 つの外が在れば直ちに止める
                    try:                                           # （#227 の C 軽微 1：被害を会話の始めで止める）
                        d = json.loads(line)
                    except ValueError:
                        d = None
                    if is_init(d):
                        seen_init = True
                        if capped is None and init_outside(d) != []:
                            capped = "tools"
            if capped is None and (now() - t0 + used[0] > t_cap or m.total + used[1] > w_cap):
                capped = "time" if now() - t0 + used[0] > t_cap else "tokens"
            if capped is not None:
                kill(proc.pid, signal.SIGTERM)
                for _ in range(30):
                    if proc.poll() is not None:
                        break
                    wait(1)
                else:
                    kill(proc.pid, signal.SIGKILL)
                break
            if line is None:
                break
    rc = proc.wait()
    return {"exit": rc, "capped": capped, "weighted": m.final, "responses": len(m.seen), "seconds": round(now() - t0, 1),
            "usage": m.usage}                                 # usage が None の本（途中で止めた）の weighted は下からの値


def plain_tree(root: str) -> None:
    """信頼しない木（成果物・隠した試験）に、リンク・通常でない物が 1 つでも在れば止まる（root で辿って写さない：
    E の #219 の M1）。"""
    if os.path.islink(root) or not os.path.isdir(root):
        raise Stop(f"場所がリンクか、場所でない（{root}）")
    for d, dirs, files in os.walk(root, followlinks=False):
        for n in dirs + files:
            st = os.lstat(os.path.join(d, n))
            if stat.S_ISLNK(st.st_mode) or not (stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode)) or \
                    (stat.S_ISREG(st.st_mode) and st.st_nlink > 1):        # 硬い連結も（C の #219 の 2）
                raise Stop(f"リンクか通常でない物が在る（{os.path.relpath(os.path.join(d, n), root)}）：採点しない")


def sha(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


# 人のログイン（段 2）が作る物の名（#201 の G 7499461178 で、本物のログインの後に check が出した名。F の (a)：名を固定した
# 物だけを消す）。ログインの印（~/.claude/.credentials.json）と設定（settings.json・CLAUDE.md）は消さない。
# .bash_history は、ログインに使った殻を人が exit で閉じた時に bash が書く（#201 の G 7499854184、F の (a) 7499862432）。
# 中身は読まない・写さない（消すだけ）。
LOGIN_HOME = (".cache", ".local", ".bash_history")
LOGIN_CLAUDE = (".last-update-result.json", "backups", "cache", "history.jsonl", "plugins", "sessions")
LOGIN_TMP = ("claude-{uid}", "cc-socks-{uid}")


def reset_after_login(x: "Host") -> list[str]:
    h, uid = home(TRIAL), uid_of(TRIAL)
    ps = pids_of(uid, x.proc)
    if ps:
        raise Stop("arh-trial の処理が在る（番号 " + "・".join(map(str, ps)) + "）：消さない。ログインの殻を閉じてから")
    gone = []
    targets = [os.path.join(h, n) for n in LOGIN_HOME] + [os.path.join(h, ".claude", n) for n in LOGIN_CLAUDE] + \
        [os.path.join(x.tmp, n.format(uid=uid)) for n in LOGIN_TMP]
    for p in targets:
        if not os.path.lexists(p):
            continue
        if os.path.dirname(p) == x.tmp and os.lstat(p).st_uid != uid:
            continue                                              # /tmp の物は arh-trial の物だけ
        shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.remove(p)
        gone.append(os.path.relpath(p, h) if p.startswith(h) else p)
    cj = os.path.join(h, ".claude.json")
    if os.path.isfile(cj) and not os.path.islink(cj):             # projects の鍵だけを消す（中身は出さない）
        with open(cj, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict) and "projects" in d:
            d.pop("projects")
            with open(cj, "w", encoding="utf-8") as f:
                json.dump(d, f)
            gone.append("~/.claude.json の projects")
    return gone


def host_guard(x: "Host") -> None:
    """試験用のホストの root でだけ流す（C の #219 の 4。SSH の経路の検査と別に、道具の側でも。確かめられなければ止まる）。"""
    r = x.root
    if x.uid() != 0:
        raise Stop("root でない")
    mark = r + "/etc/arh-test-host"
    if not os.path.isfile(mark) or os.path.islink(mark):
        raise Stop("試験用のホストの印が無い")
    for p in ("/etc/pve", "/opt/arh-tool-local"):
        if os.path.lexists(r + p):
            raise Stop(f"{p} が在る（Proxmox のホストか、研究のホストの見込み）")


PROBE = ("import socket,sys\ntry:\n socket.create_connection(('github.com',443),timeout=5).close();print('open')\n"
         "except OSError:\n print('blocked')")


def net_ready(x: "Host") -> list[str]:
    """通信の絞りが今も効いているか（C の #219 の 3）。外れていれば、その理由の一覧（空なら効いている）。"""
    bad = []
    uid = uid_of(TRIAL)
    for tool in ("iptables", "ip6tables"):
        p = x.call([tool, "-S", "ARH201"])
        rules = p.stdout if p.returncode == 0 else ""
        if p.returncode != 0 or not all(f"--uid-owner {u}" in rules and "REJECT" in rules
                                        for u in (str(uid), str(uid_of(SCORE)))):
            bad.append(f"{tool} の ARH201 の拒みが無い")
        if x.call([tool, "-C", "OUTPUT", "-j", "ARH201"]).returncode != 0:
            bad.append(f"{tool} の OUTPUT から ARH201 へ飛ばない")
    try:
        with open(os.path.join(BASE, "proxy.pid"), encoding="utf-8") as f:
            x.kill(int(f.read().strip()), 0)                       # 生きているか（信号 0：何も送らない）
    except (OSError, ValueError):
        bad.append("中継の処理が無い")
    if unit_state(x)[1] == "active":
        bad.append(f"既定の {DEFAULT_UNIT} が動いている（全ての口の 8888）")
    p = x.call(["setpriv", f"--reuid={uid}", f"--regid={uid}", "--init-groups", "--", "python3", "-I", "-c", PROBE])
    if (p.stdout or "").strip() != "blocked":
        bad.append("arh-trial から github.com へ直に繋がる（または確かめられない）")
    return bad


def run(a: argparse.Namespace, x: "Host") -> None:
    if not NAME.fullmatch(a.name):
        raise Stop("本の名は r と 8 桁の 16 進（腕の名を含めない）")
    h, uid = home(TRIAL), uid_of(TRIAL)
    bad = leftovers(h, uid, x.tmp, x.proc, x.root)
    if bad:
        raise Stop("前の本の物が在る：" + "；".join(bad))
    net = net_ready(x)
    if net:
        raise Stop("通信の絞りが効いていない：" + "；".join(net) + "（net-on の後に流す）")
    out = os.path.join(BASE, "out", a.name)
    if os.path.lexists(out):
        raise Stop(f"その本の名は既に使った（{a.name}）")
    names = verify_manifest(a.task, a.manifest)
    names2 = phase2_names(a, names)                       # 2 段目の資材も、1 段目を流す前に照らす
    place = os.path.join(h, "runs", a.name)
    work, tmpdir = os.path.join(place, "work"), os.path.join(place, "tmp")
    for d in (place, work, tmpdir):
        os.makedirs(d, mode=0o700)
        os.chown(d, uid, uid)
    for rel in names:
        dst = os.path.join(work, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(os.path.join(a.task, rel), dst)
        os.chown(dst, uid, uid)
    c = os.path.join(h, ".claude")
    os.makedirs(c, mode=0o700, exist_ok=True)
    for n, body in (("settings.json", json.dumps(settings(), ensure_ascii=False, indent=2) + "\n"),):
        with open(os.path.join(c, n), "w", encoding="utf-8") as f:
            f.write(body)
    shutil.copyfile(a.arm, os.path.join(c, "CLAUDE.md"))
    for n in ("settings.json", "CLAUDE.md"):
        os.chown(os.path.join(c, n), uid, uid)
        os.chmod(os.path.join(c, n), 0o600)
    os.makedirs(out, mode=0o700)
    with open(os.path.join(work, "task.md"), encoding="utf-8") as f:
        task_text = f.read()
    with open(os.path.join(out, "stderr.log"), "w", encoding="utf-8") as err:   # E の #219 の m3：止まった理由を残す
        p = x.popen(claude_argv(a.model), cwd=work, env=trial_env(h, tmpdir), user=TRIAL, stderr=err)
        p.stdin.write(task_text)
        p.stdin.close()
        res = supervise(p, os.path.join(out, "stream.jsonl"), a.kind, x.now, x.killpg, x.wait)
    res.update({"name": a.name, "kind": a.kind, "model": a.model,
                "settings_sha256": hashlib.sha256(json.dumps(settings(), sort_keys=True).encode()).hexdigest(),
                "claude": x.version()})
    extra = tools_outside(os.path.join(out, "stream.jsonl"))
    res["tools_outside"] = extra
    if names2 is not None and res["capped"] is None and res["weighted"] >= CAPS[a.kind][1]:
        res["capped"] = "tokens"                              # 流れの間は見えなかった出力を足すと、1 段目で上限を超えていた
    p2 = phase2(a, x, res, names2, work, h, uid, tmpdir, out) if names2 is not None else None
    one = {k: res[k] for k in ("exit", "capped", "weighted")}  # 1 段目だけの値（下で合計に畳む前の物）
    if p2 is not None and p2.get("ran"):                      # E 7931162661：段を 1 つに畳む（鍵・ファイルで腕を見分けさせない）
        res.update({"exit": p2["exit"], "capped": p2["capped"], "weighted": res["weighted"] + p2["weighted"],
                    "responses": res["responses"] + p2["responses"], "seconds": round(res["seconds"] + p2["seconds"], 1),
                    "usage": ({k: res["usage"][k] + p2["usage"][k] for k in TOKENS} if res["usage"] and p2["usage"] else None),
                    "tools_outside": p2["tools_outside"]})          # 2 段目は 1 段目の一覧が 6 つだけの時だけ流れる
    with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:   # E に渡す物：腕を示す物を入れない（伏せ）
        json.dump(res, f, ensure_ascii=False, indent=2)        # 鍵は全ての本で同じ（2 段の内訳は下の G の出力だけ）
    shown = {k: res[k] for k in ("name", "exit", "capped", "weighted", "responses", "seconds")}
    if p2 is not None:
        shown["phase2"] = p2                                   # G だけが読む（E に渡す物に入れない）
    print(json.dumps(shown, ensure_ascii=False))
    print(f"== 腕の CLAUDE.md の SHA-256（G の対応表に照らす。E に渡さない）：{sha(a.arm)}")
    extra2 = (p2 or {}).get("tools_outside", [])
    for label, e in (("", extra), ("2 段目の", extra2)):
        if e is None or e:
            raise Stop(f"{label}始めの道具の一覧が " + ("無い" if e is None else "許した 6 つの外を含む：" + "・".join(e))
                       + "（この本の結果は使わない。次の本を流さない）")
    for label, r in (("", one), ("2 段目で", p2 if p2 is not None and p2.get("ran") else None)):      # 段ごとに見る（合計に畳むと、2 段目の外れが隠れる）
        if r is not None and r["exit"] != 0 and r["capped"] is None and r["weighted"] == 0:      # 例：401。答えていない本を「失敗」と数えない
            raise Stop(f"{label}モデルが 1 回も答えていない（使った量 0）：ログインか通信の外れ。この本は数えず、次の本を流さない")
    if p2 is not None and not p2.get("ran") and p2["why"] not in (WHY_CAPPED, WHY_EXIT):
        raise Stop(f"2 段目を流さなかった：{p2['why']}（この本の結果は使わない。次の本を流さない）")


def phase2_names(a: argparse.Namespace, names1: list[str]) -> list[str] | None:
    """2 段目の資材（--phase2・--manifest2）を照らす。無ければ None。phase2.md が要り、1 段目の資材と名が重ならない。"""
    if a.phase2 is None and a.manifest2 is None:
        return None
    if a.phase2 is None or a.manifest2 is None:
        raise Stop("--phase2 と --manifest2 は両方で渡す")
    names2 = verify_manifest(a.phase2, a.manifest2)
    if "phase2.md" not in names2:
        raise Stop("2 段目の資材に phase2.md（2 段目の頼みの文）が無い")
    both = sorted(set(names1) & set(names2))
    if both:
        raise Stop("2 段目の資材の名が 1 段目と重なる：" + "・".join(both))
    return names2


WHY_CAPPED, WHY_EXIT = "1 段目が上限で止まった", "1 段目の終了の値が 0 でない"     # ほかの腕の本と同じに扱える止まり


def phase2(a: argparse.Namespace, x: "Host", res: dict[str, Any], names2: list[str], work: str, h: str, uid: int,
           tmpdir: str, out: str) -> dict[str, Any]:
    """1 段目が上限に触れず終わった時だけ、2 段目の資材を作業の場所へ足し、同じ会話を続ける（--continue）。"""
    why = (WHY_CAPPED if res["capped"] else WHY_EXIT if res["exit"] != 0
           else "1 段目の始めの道具の一覧が無いか 6 つの外を含む" if res["tools_outside"] != [] else None)
    if why:
        return {"ran": False, "why": why}
    verify_manifest(a.phase2, a.manifest2)                               # 1 段目の間に替わっていない事
    left = pids_of(uid, x.proc)                                           # 試す側が動いている間は、場所を調べても替えられる
    if left:
        return {"ran": False, "why": "1 段目の後に試す側の処理が残る（番号 " + "・".join(map(str, left)) + "）"}
    for rel in names2:                                                    # C 7930936015…の #285：試す側の作ったリンクを通らない
        bad = unsafe_target(h, a.name, rel)
        if bad:
            return {"ran": False, "why": bad}
    for rel in names2:
        put_nofollow(os.path.join(a.phase2, rel), work, rel, uid)
    with open(os.path.join(work, "phase2.md"), encoding="utf-8") as f:
        text = f.read()
    with open(os.path.join(out, "stderr2.log"), "w", encoding="utf-8") as err:
        p = x.popen(claude_argv(a.model) + ["--continue"], cwd=work, env=trial_env(h, tmpdir), user=TRIAL, stderr=err)
        p.stdin.write(text)
        p.stdin.close()
        r2 = supervise(p, os.path.join(out, "stream2.jsonl"), a.kind, x.now, x.killpg, x.wait,
                       used=(res["seconds"], res["weighted"]))
    r2["tools_outside"] = tools_outside(os.path.join(out, "stream2.jsonl"))
    r2["ran"] = True
    for one, two in (("stream.jsonl", "stream2.jsonl"), ("stderr.log", "stderr2.log")):   # 出力のファイルの名を 1 段の本と同じに
        with open(os.path.join(out, two), encoding="utf-8") as src, open(os.path.join(out, one), "a", encoding="utf-8") as dst:
            shutil.copyfileobj(src, dst)
        os.remove(os.path.join(out, two))
    return r2


def unsafe_target(h: str, name: str, rel: str) -> str | None:
    """2 段目の資材を書く前の確かめ（試す側が動いた後）：runs・本・work と、rel の途中の場所の全てが、リンクでない場所で、
    最後の名がまだ無い事。外れの理由を返す（無ければ None）。"""
    p = h
    parts = ["runs", name, "work", *rel.split("/")[:-1]]
    for i, part in enumerate(parts):
        p = os.path.join(p, part)
        try:
            st = os.lstat(p)
        except FileNotFoundError:
            if i < 3:
                return f"作業の場所が無い（{os.path.relpath(p, h)}）"
            break                                                         # ここから下は、書く時に root が作る
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            return f"作業の場所にリンクか場所でない物が在る（{os.path.relpath(p, h)}）"
    if os.path.lexists(os.path.join(h, "runs", name, "work", rel)):
        return f"作業の場所に同じ名が在る（{rel}：1 段目が作った）"
    return None


def put_nofollow(src: str, work: str, rel: str, uid: int) -> None:
    """リンクを辿らずに 1 つ書く：途中の場所は 1 段ずつ dir_fd と O_NOFOLLOW で開き（無ければ作る）、最後は O_EXCL で作る。"""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(work, flags)
    try:
        for part in rel.split("/")[:-1]:
            try:
                os.mkdir(part, 0o700, dir_fd=fd)
                os.chown(part, uid, uid, dir_fd=fd, follow_symlinks=False)
            except FileExistsError:
                pass
            nfd = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = nfd
        with open(src, "rb") as f:
            data = f.read()
        out = os.open(rel.split("/")[-1], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
        try:
            view = memoryview(data)
            while view:
                view = view[os.write(out, view):]
            os.fchown(out, uid, uid)
        finally:
            os.close(out)
    finally:
        os.close(fd)


def pack(name: str, x: "Host") -> str:
    """回収する物：本の出力（stream・result）・作業の場所・会話の記録。"""
    out, h = os.path.join(BASE, "out", name), home(TRIAL)
    if not os.path.isdir(out):
        raise Stop("その本の出力が無い")
    arc = os.path.join(BASE, "out", f"{name}.tar.gz")
    with tarfile.open(arc, "w:gz") as t:
        t.add(out, arcname=f"{name}/out")
        t.add(os.path.join(h, "runs", name, "work"), arcname=f"{name}/work")
        proj = os.path.join(h, ".claude", "projects")
        if os.path.isdir(proj):
            t.add(proj, arcname=f"{name}/transcripts")
    return sha(arc)


def clean(name: str, want: str, x: "Host", keep_work: bool = False) -> None:
    arc = os.path.join(BASE, "out", f"{name}.tar.gz")
    if not os.path.isfile(arc) or sha(arc) != want:
        raise Stop("回収した物の SHA-256 が合わない・無い：消さない")
    h, uid = home(TRIAL), uid_of(TRIAL)
    if pids_of(uid, x.proc):
        raise Stop("arh-trial の処理が残っている：消さない（番号で確かめる）")
    if keep_work:                                                 # 採点まで、arh-trial から読めない場所へ
        dst = os.path.join(BASE, "keep", name, "work")
        os.makedirs(os.path.dirname(dst), mode=0o700, exist_ok=True)
        os.chmod(os.path.join(BASE, "keep"), 0o700)
        shutil.move(os.path.join(h, "runs", name, "work"), dst)
    shutil.rmtree(os.path.join(h, "runs", name), ignore_errors=True)
    for n in os.listdir(h):                                       # ホームの、残す物の外（.cache・.local・写しの退避など）
        if n not in KEEP:
            p = os.path.join(h, n)
            shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.remove(p)
    c = os.path.join(h, ".claude")
    for n in os.listdir(c) if os.path.isdir(c) else []:
        if n not in KEEP_CLAUDE:
            p = os.path.join(c, n)
            shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.remove(p)
    for n in skel_differs(h, x.root + "/etc/skel"):              # 初期の写しに戻す（前の本の書き置きを残さない）
        dst, src = os.path.join(h, n), os.path.join(x.root + "/etc/skel", n)
        if os.path.lexists(dst):
            os.remove(dst)
        if os.path.isfile(src):
            shutil.copyfile(src, dst)
            os.lchown(dst, uid, uid)
    for w in WRITABLE + (f"/run/user/{uid}",):                    # 書ける場所の arh-trial の物（深い物から）
        for p in sorted(owned_by(x.root + w, uid), key=len, reverse=True):
            shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.remove(p)
    cj = os.path.join(h, ".claude.json")
    if os.path.isfile(cj):                                        # projects の鍵だけを消す（中身は出さない）
        with open(cj, encoding="utf-8") as f:
            d = json.load(f)
        d.pop("projects", None)
        with open(cj, "w", encoding="utf-8") as f:
            json.dump(d, f)
    for n in os.listdir(x.tmp):
        p = os.path.join(x.tmp, n)
        if os.lstat(p).st_uid == uid:
            shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.remove(p)
    shutil.rmtree(os.path.join(BASE, "out", name))
    os.remove(arc)
    bad = leftovers(h, uid, x.tmp, x.proc, x.root)
    if bad:
        raise Stop("消した後も残る：" + "；".join(bad))


def score(name: str, tests: str, entry: str, x: "Host") -> dict[str, Any]:
    t_uid, s_uid = uid_of(TRIAL), uid_of(SCORE)
    left = pids_of(t_uid, x.proc)
    print(f"== 採点の前の arh-trial の処理：{len(left)}（番号で読んだ）")
    if left:
        raise Stop("arh-trial の処理が残っている：採点しない")
    src = os.path.join(BASE, "keep", name, "work")
    if not os.path.isdir(src):
        raise Stop("その本の退けた作業の場所が無い（clean --keep-work の後に採点する）")
    place = os.path.join(BASE, "score", name)
    if os.path.lexists(place):
        raise Stop("採点の場所が既に在る（本ごとに新しく作る）")
    plain_tree(src)
    plain_tree(tests)
    if not os.path.isfile(os.path.join(tests, entry)) or "/" in entry:
        raise Stop(f"隠した試験の入口 {entry} が無い")
    shutil.copytree(src, os.path.join(place, "work"), symlinks=True)
    shutil.copytree(tests, os.path.join(place, "hidden"), symlinks=True)
    plain_tree(place)                                             # 写した後にも（写す間に置かれた物を通さない）
    for root, dirs, files in os.walk(place, followlinks=False):
        for n in [root] + [os.path.join(root, f) for f in files]:
            os.lchown(n, s_uid, s_uid)
    os.chmod(place, 0o700)
    try:
        argv = (["unshare", "-n", "--", "setpriv", f"--reuid={s_uid}", f"--regid={s_uid}", "--init-groups", "--",
                 "prlimit", *SCORE_LIMITS, "--", "timeout", "--kill-after=30", str(SCORE_TIMEOUT), "python3", "-I", f"hidden/{entry}",
                 "work"])
        p = x.call(argv, cwd=place)
        lines = [ln[:200] for ln in (p.stdout or "").splitlines()[-20:]]   # 成果物の出す文字を長く出さない（C の軽微）
        res = {"name": name, "exit": p.returncode, "out": lines}
    finally:
        left = pids_of(s_uid, x.proc)
        shutil.rmtree(place, ignore_errors=True)
        shutil.rmtree(os.path.join(BASE, "keep", name), ignore_errors=True)
    res["score_left"] = left
    print(json.dumps(res, ensure_ascii=False))
    if left:
        raise Stop("採点の後に arh-score の処理が残る：番号 " + "・".join(map(str, left)) + "（止めるのは G が番号で）")
    return res


class Host:
    """外との境（試験で差し替える）。root は書く置き場の根：本物は main が "" を渡す。試験の偽は必ず偽の根を渡す
    （渡さない偽は None のままで、setup・teardown は止まる。#201 の G 7499897409：守りを外す変異で、試験が研究の
    ホストの本物の /opt に写した）。"""
    tmp, proc, root = "/tmp", "/proc", None

    def claude_src(self):
        return os.path.realpath(os.path.expanduser("~/.local/bin/claude"))

    def which(self, cmd):
        return shutil.which(cmd)

    def uid(self):
        return os.getuid()

    def popen(self, argv, cwd, env, user, stderr):
        return subprocess.Popen(argv, cwd=cwd, env=env, user=user, group=user, extra_groups=[], text=True,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr,
                                start_new_session=True)

    def call(self, argv, cwd=None):
        return subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=SCORE_TIMEOUT + 60)

    def killpg(self, pid, sig):
        try:
            os.killpg(pid, sig)                                   # 本の処理の組を番号で（名前で探さない）
        except ProcessLookupError:
            pass

    def kill(self, pid, sig):
        try:
            os.kill(pid, sig)
        except ProcessLookupError:
            pass

    def now(self):
        return time.monotonic()

    def wait(self, s):
        time.sleep(s)

    def version(self):
        p = subprocess.run([os.path.join(OPT, "claude"), "--version"], capture_output=True, text=True, timeout=30)
        return p.stdout.strip()


def need_root(x: "Host") -> str:
    if x.root is None:
        raise Stop("置き場の根が渡されていない（試験の偽は偽の根を渡す）：何も書かない")
    return x.root


def setup(x: Host) -> None:
    opt = need_root(x) + OPT
    install_net_cmds(x)
    for u, sh in ((TRIAL, "/bin/bash"), (SCORE, "/usr/sbin/nologin")):
        try:
            pwd.getpwnam(u)
        except KeyError:
            x.call(["useradd", "-m", "-s", sh, u]).check_returncode()
    for u in (TRIAL, SCORE):
        os.chmod(home(u), 0o700)
    os.makedirs(BASE, mode=0o700, exist_ok=True)
    os.chmod(BASE, 0o700)
    quiet_default_proxy(x)
    os.makedirs(os.path.join(home(TRIAL), "runs"), mode=0o700, exist_ok=True)
    os.chown(os.path.join(home(TRIAL), "runs"), uid_of(TRIAL), uid_of(TRIAL))
    src = x.claude_src()
    if not os.path.isfile(src):
        raise Stop("root の claude が無い（同じ版を写す元）")
    os.makedirs(opt, mode=0o755, exist_ok=True)
    shutil.copyfile(src, os.path.join(opt, "claude"))
    os.chmod(os.path.join(opt, "claude"), 0o755)
    print(f"== 用意した：{TRIAL}・{SCORE}・{OPT}/claude（{x.version()}）。次は人が {TRIAL} で claude にログインする")


def net_rules(on: bool) -> list[list[str]]:
    """利用者ごとの通信の絞り（owner の照合）。arh-trial は中継（127.0.0.1:PROXY_PORT）だけ、arh-score は全て拒む。"""
    rules = []
    for tool in ("iptables", "ip6tables"):
        rules.append([tool, "-F", "ARH201"] if not on else [tool, "-N", "ARH201"])
    if not on:
        return rules + [[t, "-D", "OUTPUT", "-j", "ARH201"] for t in ("iptables", "ip6tables")] + \
            [[t, "-X", "ARH201"] for t in ("iptables", "ip6tables")]
    rules += [["iptables", "-A", "ARH201", "-m", "owner", "--uid-owner", TRIAL, "-d", "127.0.0.1", "-p", "tcp",
               "--dport", str(PROXY_PORT), "-j", "ACCEPT"]]
    for tool in ("iptables", "ip6tables"):
        rules += [[tool, "-A", "ARH201", "-m", "owner", "--uid-owner", u, "-j", "REJECT"] for u in (TRIAL, SCORE)]
        rules.append([tool, "-I", "OUTPUT", "1", "-j", "ARH201"])
    return rules


def proxy_conf() -> str:
    filt = os.path.join(BASE, "proxy-allow")
    return "\n".join([f"Port {PROXY_PORT}", "Listen 127.0.0.1", "Timeout 600", "MaxClients 20", "FilterDefaultDeny Yes",
                      f"Filter \"{filt}\"", "FilterExtended Yes", "ConnectPort 443",
                      f"PidFile \"{os.path.join(BASE, 'proxy.pid')}\"", ""]), \
        "\n".join("^" + re.escape(h) + "$" for h in ALLOW) + "\n"


def stop_proxy(x: "Host") -> str | None:
    """中継を番号で止める（名前で探さない）。番号の処理の命令の列が、この中継の物である事を照らしてから送り、
    送った後は番号のファイルを消す（古い番号で、後から別の処理に送らない）。番号の処理が無ければファイルだけを消す。
    処理は在るが命令の列が合わない時は、送らず、ファイルを残し、その事を返す（#225 の C 2・E 1）。"""
    pidf = os.path.join(BASE, "proxy.pid")
    if not os.path.isfile(pidf):
        return None
    with open(pidf, encoding="utf-8") as f:
        num = f.read().strip()
    d = os.path.join(x.proc, num)
    if not num.isdigit() or not os.path.isdir(d):
        os.remove(pidf)                                            # 処理が無い（止まった後）
        return None
    try:
        with open(os.path.join(d, "cmdline"), "rb") as f:
            argv = f.read().split(b"\0")
    except OSError:
        argv = []
    if argv[:3] != [b"tinyproxy", b"-c", os.path.join(BASE, "proxy.conf").encode()]:
        return "中継の番号の処理の命令の列が合わない（送っていない。番号のファイルを残した）"
    x.kill(int(num), signal.SIGTERM)
    os.remove(pidf)
    return None


NET_CMDS = ("iptables", "ip6tables", "tinyproxy")


def undo_net(x: "Host") -> list[str]:
    """入れた物（規則・中継）を全て外す。規則の命令の失敗（命令が無いを含む）でも、中継は止める。失敗の一覧を返す。"""
    errs = []
    for rule in net_rules(False):
        try:
            x.call(rule)
        except OSError as e:
            errs.append(f"{rule[0]}：{e.strerror or e}")
    m = stop_proxy(x)
    return sorted(set(errs)) + ([m] if m else [])


DEFAULT_UNIT = "tinyproxy"                 # 配布物の既定の中継（全ての口の 8888。#201 G 7500292562）


def unit_state(x: "Host") -> tuple[str, str]:
    return tuple(x.call(["systemctl", k, DEFAULT_UNIT]).stdout.strip() for k in ("is-enabled", "is-active"))


def quiet_default_proxy(x: "Host") -> None:
    """段 1（setup）：試験用のホストだけで、既定の中継を止め、自動の起動を外す。元の状態は 1 回だけ記録する
    （setup の流し直しで上書きしない）。teardown が元に戻す（F 7500292562 への決め）。"""
    st = os.path.join(BASE, "default-unit.state")
    en, act = unit_state(x)
    if not os.path.exists(st):
        with open(st, "w", encoding="utf-8") as f:
            f.write(f"{en} {act}\n")
    if act == "active":
        x.call(["systemctl", "stop", DEFAULT_UNIT]).check_returncode()
    if en == "enabled":
        x.call(["systemctl", "disable", DEFAULT_UNIT]).check_returncode()
    en, act = unit_state(x)
    if en == "enabled" or act == "active":
        raise Stop(f"既定の {DEFAULT_UNIT} を止められない（{en}・{act}）")


def restore_default_proxy(x: "Host") -> str:
    st = os.path.join(BASE, "default-unit.state")
    if not os.path.isfile(st):
        return "記録なし（戻す物なし）"
    with open(st, encoding="utf-8") as f:
        en, act = (f.read().split() + ["", ""])[:2]
    if en == "enabled":
        x.call(["systemctl", "enable", DEFAULT_UNIT]).check_returncode()
    if act == "active":
        x.call(["systemctl", "start", DEFAULT_UNIT]).check_returncode()
    return f"元の {en}・{act} に戻した"


def install_net_cmds(x: "Host") -> None:
    """段 1（setup）：試験用のホストだけで、中継と規則の命令を入れる（ホストの確かめの後にだけ呼ばれる）。"""
    for cmd, pkg in (("tinyproxy", "tinyproxy"), ("iptables", "iptables")):
        if not x.which(cmd):
            x.call(["env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "install", "-y", pkg]).check_returncode()
    missing = [c for c in NET_CMDS if not x.which(c)]
    if missing:
        raise Stop("入れた後も命令が無い：" + "・".join(missing))


def main(argv: list[str] | None = None, x: Host | None = None) -> int:
    ap = argparse.ArgumentParser(prog="runner.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for c in ("setup", "net-on", "net-off", "check", "reset-after-login", "teardown"):
        sub.add_parser(c)
    r = sub.add_parser("run")
    r.add_argument("name")
    for k in ("--task", "--manifest", "--arm", "--model"):
        r.add_argument(k, required=True)
    r.add_argument("--kind", choices=("S", "L"), required=True)
    r.add_argument("--phase2", help="2 段目の資材の場所（phase2.md を含む）。1 段目の後に作業の場所へ足し、同じ会話を続ける")
    r.add_argument("--manifest2", help="2 段目の資材の SHA-256 の一覧")
    for c in ("pack",):
        sub.add_parser(c).add_argument("name")
    cl = sub.add_parser("clean")
    cl.add_argument("name")
    cl.add_argument("--sha", required=True)
    cl.add_argument("--keep-work", action="store_true")
    sc = sub.add_parser("score")
    sc.add_argument("name")
    sc.add_argument("--tests", required=True)
    sc.add_argument("--entry", required=True, help="隠した試験の入口のファイルの名（B の鍵の名のまま）")
    a = ap.parse_args(argv)
    if x is None:
        x = Host()
        x.root = ""                                               # 本物の置き場の根（試験は偽の根を渡す）
    try:
        if os.environ.get("CLAUDECODE"):
            raise Stop("Claude の会話の中では流さない（承認した文の中で、試験用のホストの root でだけ）")
        need_root(x)
        host_guard(x)
        if a.cmd == "setup":
            setup(x)
        elif a.cmd == "net-on":
            missing = [c for c in NET_CMDS if not x.which(c)]
            if missing:                                            # 何も起こす前に（#201 G 7500121543：iptables が無かった）
                raise Stop("命令が無い（何も起こしていない）：" + "・".join(missing) + "。段 1 の setup で入れる")
            conf, allow = proxy_conf()
            with open(os.path.join(BASE, "proxy.conf"), "w", encoding="utf-8") as f:
                f.write(conf)
            with open(os.path.join(BASE, "proxy-allow"), "w", encoding="utf-8") as f:
                f.write(allow)
            try:
                x.call(["tinyproxy", "-c", os.path.join(BASE, "proxy.conf")]).check_returncode()
                for rule in net_rules(True):
                    x.call(rule).check_returncode()
                bad = net_ready(x)                                 # owner の照合が入れ物の中で効かない時（U1）もここで
                if bad:
                    raise Stop("通信の絞りを入れた後の確かめが通らない：" + "；".join(bad))
            except BaseException:                                  # どの失敗でも、入れた物（中継を含む）を全て外す
                undo_net(x)                                        # （#201 G 7500121543：命令が無い時に中継が残った）
                raise
            print("== 通信の絞り：arh-trial は中継（" + "・".join(ALLOW) + "）だけ、arh-score は全て拒む")
        elif a.cmd == "net-off":
            errs = undo_net(x)
            print("== 中継を止めた（番号で。番号のファイルを消した）")
            if errs:
                raise Stop("規則の取り消しで失敗：" + "；".join(errs))
            print("== 通信の絞りを外した")
        elif a.cmd == "reset-after-login":
            gone = reset_after_login(x)
            print("== 消した（名を固定した物だけ）：" + ("・".join(gone) if gone else "無い"))
            bad = leftovers(home(TRIAL), uid_of(TRIAL), x.tmp, x.proc, x.root)
            if bad:
                raise Stop("名を固定した物の外に残る（消していない）：" + "；".join(bad))
            print("== 前の本の物：無い")
        elif a.cmd == "check":
            bad = leftovers(home(TRIAL), uid_of(TRIAL), x.tmp, x.proc, x.root)
            print("== 前の本の物：" + ("無い" if not bad else "；".join(bad)))
            return 1 if bad else 0
        elif a.cmd == "run":
            run(a, x)
        elif a.cmd == "pack":
            print(f"== 回収の物：{BASE}/out/{a.name}.tar.gz SHA-256 {pack(a.name, x)}")
        elif a.cmd == "clean":
            clean(a.name, a.sha, x, a.keep_work)
            print(f"== {a.name} の物を全て消した（前の本の物：無い）")
        elif a.cmd == "score":
            score(a.name, a.tests, a.entry, x)
        elif a.cmd == "teardown":
            for u in (TRIAL, SCORE):
                if pids_of(uid_of(u), x.proc):
                    raise Stop(f"{u} の処理が残っている：消さない")
            bad = [e for e in undo_net(x) if e.startswith("中継")]
            if bad:
                raise Stop("；".join(bad) + "：後始末を止めた（場所を消さない）")
            print("== 既定の中継：" + restore_default_proxy(x))
            for u in (TRIAL, SCORE):
                x.call(["userdel", "-r", u])
            shutil.rmtree(BASE, ignore_errors=True)
            shutil.rmtree(need_root(x) + OPT, ignore_errors=True)
            print("== 後始末：利用者・場所・規則を消した")
        return 0
    except (Stop, OSError, subprocess.CalledProcessError, KeyError) as e:
        print(f"=== EXP201 STOP：{e} ===")
        return 1


if __name__ == "__main__":
    sys.exit(main())
