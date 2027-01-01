#!/usr/bin/env python3
"""v0.2.0-2（ai-research-harness #1、B 7459402711 の (1)・(6)・(5) の最小、F の順）：予備の環境で、役割を名指して起こす・
止める・状態を見る 1 つの命令。役割ごとに端末の多重（tmux）の窓を 1 つ作り、その中で claude を起こす。

    python3 -I tools/ops/role.py status [--queue]
    python3 -I tools/ops/role.py start <役割> [--task <owner/repo#番号>] [--trial] [--ask]
    python3 -I tools/ops/role.py first <役割>
    python3 -I tools/ops/role.py stop <役割> [--kill]

起こす（start）：
  - 作業の場所 <作業>/session-<x> で、始めの文（v0.1 の起動の表と同じ）に、--task の名指し（「最初に <名> を開き、そこから
    再開する」）と、--trial の頼み（GitHub に書かない）を足して claude を起こす。窓は tmux の `arh-roles` の `role-<x>`。
  - 起こした処理の番号と起動の時刻（/proc の starttime）を <作業>/.arh-roles/<x>.json（場所 0700、ファイル 0600）に書く。
重複の防ぎ（(6)）：次のどれかなら起こさない（止まる）。
  - 「いま書いてよい環境」の印（envmark.py、v0.3.1）が別の環境を指す・読めない（印が無い時は注意の 1 行だけ）。
  - その役割の印が在り、印の処理が生きている（番号と起動の時刻が合う）。生きていない印は、古い印として退けて続ける。
  - tmux に `role-<x>` の窓が在る。
  - 作業の場所が <作業>/session-<x> の claude の処理が在る（手で起こした物も見つける）。
  - この環境で Remote Control の橋（`claude rc`・`claude remote-control`）が動いている：橋の子は作業の場所で役割を
    見分けられない（どれも <作業>）ので、混ぜると重複を見つけられない。今の研究の環境はこの形なので、start は止まる。
記録（v0.2.0-4、(3)）：start は <作業>/session-<x>/handover/（0700）に、その起動の日時の名で画面の記録を作る。
  - <日時>-screen.log（0600）：窓の画面の出力を tmux の pipe-pane で機械で残す（最初の答えを含む。画面に出た物が全て入るので、
    この環境の外へ写さない：保全の許す一覧の外）。
  - stop は、止めた後に画面の記録から機械で 2 つを作る（役割に書かせる頼みに依らない：#1 B 7460126462）。
    <日時>-first.md：画面に出た行を、出た順に重ねずに並べた文（端末の制御を解いた物。最初の答えを含む）。
    <日時>-handover.md：止めた時の事実（日時・番号・信号・名指しの仕事）と、最後の画面。どちらも 0600、既に在れば上書きしない。
止める（stop）：印の処理を、番号で止める（SIGTERM、--kill の時は SIGKILL）。番号と起動の時刻と作業の場所が印と合う時だけ。
  止まったのを確かめてから印を消す。名でまとめて止めない。印の無い処理（手で起こした物）は番号を出すだけで止めない。
止めた印と再開（v0.2.1-1）：stop は、止めた後に <作業>/.arh-roles/<x>.stopped.json（0600）に、止めた日時・理由（--reason）・
  信号・名指しの仕事・引き継ぎ（画面の記録から作った handover.md）の場所・その時のキューの行を残す。印の処理が自分で終わって
  いた（利用枠の枯渇・処理の終了。印は古い）時は、start が同じ物を、古い印の画面の記録から作る。start は、止めた印を見つけると、
  始めの文に「前回の止まり方と、引き継ぎ・止めた印の場所」を添え、--task が無ければ前回の名指しの仕事を引き継ぐ。起こせたら、
  止めた印を消さずに .used-<日時> に名を替える。1 つの命令（start <x>）で戻れる。
引き継ぎの問い（v0.5 の T3、#206 の 4 節）：start --ask は、始めの文に問いの紙（docs/v0.5-handover-questions.md）の 7 つを
  添える（答えるだけで、答えは GitHub に書かない頼み。答えた後は 7 の 1 手から続ける。--trial と違い、仕事は続ける）。
  first <x>：動いている（か止めた）役割の、今の画面の記録から「画面に出た行」を作って出す（読むだけ。ファイルを作らない・
  書かない。止める時の first.md と同じ取り出し）。照らし（B）が、止める前に最初の答えを読むため。
作業の紙（v0.5）：<作業>/session-<x>/handover/now.md が在れば（リンクでない）、始めの文に「最初に読む」を添える（memo.py）。
状態（status）：役割ごとに、印・生きているか・窓・作業の場所が合う claude の処理・橋の有無。読むだけ。壊れた印は、その役割の行に
  「読めない」と出して続ける。--queue（v0.2.0-3）：研究と基盤のリポジトリの開いている Issue・PR を 1 回ずつ読み（gh、読むだけ）、
  役割ごとに owner:<x>・needs:<x> の物を並べる。ラベルは今の最優先を表さない事が在る（v0.1 の既知の制約）。
終了の値：0 = できた、3 = 起動後に確認が失敗（役は止めていない）、1 = 止まった（止まる前にした事は、止まりの行に書く。起こす前の確かめで止まった時は何も変えていない）。
"""

from __future__ import annotations

import argparse
import base64
import datetime as _dt
import json
import os
import shlex
import re
import shutil
import signal
import stat
import unicodedata
import subprocess
import sys
import time
from typing import Any, Callable

SESSION = "arh-roles"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import roles as _roles  # noqa: E402

TEAM = _roles.load()
ROLES = TEAM.active
LOCKDIR = ".arh-roles"


class Stop(Exception):
    pass


def start_time(pid: int) -> str | None:
    """処理の起動の時刻（/proc/<pid>/stat の 22 番目。番号の使い回しを見分ける）。無ければ None。"""
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as f:
            s = f.read()
    except OSError:
        return None
    return s[s.rindex(")") + 2:].split()[19]


def procs(proc: str = "/proc", *, include_codex: bool = False) -> list[dict[str, Any]]:
    """claude の処理（argv[0] の名が claude か、claude の版の場所の物）：番号・引数・作業の場所。"""
    out = []
    for n in os.listdir(proc):
        if not n.isdigit():
            continue
        try:
            with open(os.path.join(proc, n, "cmdline"), "rb") as f:
                argv = [a.decode("utf-8", "replace") for a in f.read().split(b"\0") if a]
            try:
                cwd = os.readlink(os.path.join(proc, n, "cwd"))
            except OSError:
                if not include_codex:
                    continue
                cwd = ""
        except OSError:
            continue
        if not argv:
            continue
        name = os.path.basename(argv[0])
        if include_codex and (name == "codex" or name.startswith("codex-") or
                               (name == "node" and any(os.path.basename(a) in ("codex","codex.js") for a in argv[1:3]))):
            out.append({"pid": int(n), "argv": argv, "cwd": cwd, "engine": "codex"})
        elif name == "claude" or "/claude/versions/" in argv[0]:
            out.append({"pid": int(n), "argv": argv, "cwd": cwd})
    return out


def bridge(ps: list[dict[str, Any]]) -> list[int]:
    return [p["pid"] for p in ps if len(p["argv"]) > 1 and p["argv"][1] in ("rc", "remote-control")]


class Tmux:
    def __init__(self, run: Callable[..., Any], socket: str | None):
        flag = "-S" if socket and "/" in socket else "-L"           # 場所（/ を含む）なら -S、名なら -L
        self.run, self.base = run, ["tmux"] + ([flag, socket] if socket else [])

    def __call__(self, *args: str) -> subprocess.CompletedProcess:
        return self.run(self.base + list(args), capture_output=True, text=True, timeout=30)

    def windows(self) -> dict[str, int]:
        p = self("list-panes", "-s", "-t", SESSION, "-F", "#{window_name} #{pane_pid}")
        if p.returncode != 0:
            return {}
        out = {}
        for ln in p.stdout.splitlines():
            name, _, pid = ln.partition(" ")
            if pid.isdigit():
                out[name] = int(pid)
        return out


ASK = ("続けて、次の 7 つに答えてください（答えるだけ。この答えは GitHub に書かない）。"
       "1. 研究の目的と、必須の要件（正本：ccd-two-phase #145 の先頭・docs/notes/111_new_policy_r0_r4.md）。"
       "2. ユーザーの承認と、その条件（今、自分の役割に効いている物）。"
       "3. 未完了の仕事と、その順（自分の owner・needs、PR を含む）。"
       "4. 監修の結果（自分の PR の C・E の最新の判定と、名指した head）。"
       "5. 未解決の指摘（自分の物に付いた、まだ直していない指摘）。"
       "6. 実験の状態（流れている物・終わりの印・記録の場所。無ければ「無い」）。"
       "7. 次に行う具体の 1 手（どの Issue・PR で、何をするか）。"
       "答えた後は、7 の 1 手から仕事を続けてください。")


def start_text(role: str, work: str, task: str | None, trial: bool, ask: bool = False) -> str:
    t = (f"あなたは役割 {role.upper()}。{work}/CLAUDE.md と、{TEAM.reading(role)}"
         f"読み、自分のキュー（GitHub の owner:{role}・needs:{role}、PR を含む）から始めてください。")
    if task:
        t += f"最初に {task} を開き、そこから再開してください（名指しの仕事。ほかのキューは、その後に）。"
    if trial:
        t += ("これは確かめの起動です。GitHub に書かないでください（コメント・ラベル・Issue・PR・push をしない）。"
              "読んで、何から再開するかを答えるだけにしてください。")
    if ask:
        t += ASK
    return t


_ESC = re.compile(r"\x1b(?:\[([0-?]*)([ -/]*)([@-~])|[\]P^_][^\x07\x1b]*(?:\x07|\x1b\\)?|[()#%][0-9A-Za-z@]|([0-9=><@-Z\\`-~]))")
MAX_LINES = 5000
MAX_COL = 1000                    # 桁の上限（端末の幅より広い。C・E の #178：大きな移動の数で幅の大きい行を作らない）
HEIGHT = 200                      # 写しの高さ（端末の行数より高い。はみ出した上の行は、文に移してから捨てる：E の #178）
HEAD, TAIL = 8 << 20, 1 << 20     # 読む大きさ：先頭 8 MB（最初の答え。1 分 37 KB の実物の割合で約 3.6 時間）と末尾 1 MB（最後の画面）


class _Screen:
    """小さな端末の写し。高さ HEIGHT・幅 MAX_COL。描き終わりの時に、変わった行だけを文に足す（全行を組み直さない）。"""

    def __init__(self) -> None:
        self.rows: list[dict[int, str]] = [{} for _ in range(HEIGHT)]
        self.dirty: set[int] = set()
        self.row = self.col = 0
        self.saved = (0, 0)
        self.seen: dict[str, None] = {}

    @staticmethod
    def line(cells: dict[int, str]) -> str:
        if not cells:
            return ""
        return "".join(cells.get(c, " ") for c in range(max(cells) + 1)).replace("\0", "").rstrip()

    def keep(self, text: str) -> None:
        if text.strip() and len(self.seen) < MAX_LINES:
            self.seen.setdefault(text, None)

    def snap(self) -> None:
        for r in sorted(self.dirty):
            self.keep(self.line(self.rows[r]))
        self.dirty.clear()

    def scroll(self) -> None:                                     # 最下の行から下へ：上の行を文に移して捨てる
        if 0 in self.dirty:
            self.keep(self.line(self.rows[0]))
        self.rows.pop(0)
        self.rows.append({})
        self.dirty = {r - 1 for r in self.dirty if r > 0}

    def down(self, n: int) -> None:
        for _ in range(min(n, HEIGHT)):
            if self.row == HEIGHT - 1:
                self.scroll()
            else:
                self.row += 1

    def put(self, ch: str) -> None:
        if self.col >= MAX_COL:
            return
        w = 2 if unicodedata.east_asian_width(ch) in "WF" else 0 if unicodedata.combining(ch) else 1
        if w == 0:
            return
        cells = self.rows[self.row]
        cells[self.col] = ch
        if w == 2:
            cells[self.col + 1] = "\0"                           # 全角の右半分（行を作る時に消す）
        self.dirty.add(self.row)
        self.col += w

    def erase(self, rows: range, cond=lambda c: True) -> None:
        for r in rows:
            cells = self.rows[r]
            gone = [c for c in cells if cond(c)]
            if gone:
                for c in gone:
                    del cells[c]
                self.dirty.add(r)

    def feed(self, text: str) -> None:
        i, n = 0, len(text)
        while i < n:
            ch = text[i]
            if ch == "\x1b":
                m = _ESC.match(text, i)
                if not m:
                    i += 1
                    continue
                i = m.end()
                if m.group(4) == "7":                            # カーソルを覚える・戻す
                    self.saved = (self.row, self.col)
                elif m.group(4) == "8":
                    self.row, self.col = self.saved
                if m.group(3) is None:
                    continue
                self.csi(m.group(1), m.group(3))
                continue
            i += 1
            if ch == "\r":
                self.col = 0
            elif ch == "\n":
                self.down(1)
            elif ch == "\b":
                self.col = max(0, self.col - 1)
            elif ch == "\t":
                self.col = min((self.col // 8 + 1) * 8, MAX_COL)
            elif ch >= " " and ch != "\x7f":
                self.put(ch)

    def csi(self, ps_: str, fin: str) -> None:
        nums = [(int(x) if len(x) < 10 else 10 ** 9) if x.isdigit() else 0          # C の #178 の軽微：桁の多い数で落ちない
                for x in ps_.lstrip("?").split(";")] if ps_ else []
        a = min(nums[0] if nums and nums[0] else 1, 1 << 20)
        if fin in "Hf":
            self.row = (nums[0] or 1) - 1 if nums else 0
            self.col = (nums[1] or 1) - 1 if len(nums) > 1 else 0
        elif fin == "A":
            self.row -= a
        elif fin == "B":
            self.row += a
        elif fin == "C":
            self.col += a
        elif fin == "D":
            self.col -= a
        elif fin == "G":
            self.col = a - 1
        elif fin == "d":
            self.row = a - 1
        elif fin == "K":
            k = nums[0] if nums else 0
            col = self.col
            self.erase(range(self.row, self.row + 1),
                       lambda c: (k == 0 and c >= col) or (k == 1 and c <= col) or k == 2)
        elif fin == "J":
            k = nums[0] if nums else 0
            if k in (2, 3):
                self.snap()
                self.rows = [{} for _ in range(HEIGHT)]
            elif k == 0:
                col = self.col
                self.erase(range(self.row, self.row + 1), lambda c: c >= col)
                self.erase(range(self.row + 1, HEIGHT))
        elif fin == "h" and ps_ == "?25":                          # 描き終わり（カーソルを出す）：変わった行を取る
            self.snap()
        self.row = min(max(self.row, 0), HEIGHT - 1)
        self.col = min(max(self.col, 0), MAX_COL)

    def screen(self) -> list[str]:
        return [x for x in (self.line(c) for c in self.rows) if x.strip()]


def screen_text(data: bytes) -> tuple[list[str], list[str]]:
    """画面の記録（tmux pipe-pane の生の出力）を、小さな端末の写しで解く。返す物：(画面に出た行を、出た順に重ねずに並べた物、
    最後の画面の行)。Claude Code の画面は語の間を空白でなく桁の移動（ESC [ n G・C）で描き、描き直しのたびに同じ行が出るので、
    制御の符号を消すだけでは語がつながり、行が重なる（実物の記録で確かめた）。幅の広い字（全角）は 2 桁。
    記録の大きさに比例する時間で解く（変わった行だけを取る）。HEAD + TAIL より大きい記録は、先頭 HEAD（画面の文）と末尾 TAIL
    （最後の画面）だけを解き、省いた事を文の頭に書く。"""
    sc = _Screen()
    if len(data) > HEAD + TAIL:
        sc.feed(data[:HEAD].decode("utf-8", "replace"))
        sc.snap()
        seen = [f"（画面の記録 {len(data)} バイトのうち、先頭 {HEAD} バイトだけを解いた。中と末尾は省いた）"] + list(sc.seen)
        tail = _Screen()
        tail.feed(data[-TAIL:].decode("utf-8", "replace"))
        return seen, [f"（末尾 {TAIL} バイトから写した画面）"] + tail.screen()
    sc.feed(data.decode("utf-8", "replace"))
    sc.snap()
    return list(sc.seen), sc.screen()


def write_new(path: str, text: str) -> bool:
    """新しく作る（0600、リンクをたどらない）。既に在れば書かない。"""
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    return True


def extract(rec: dict[str, str], facts: list[str]) -> list[str]:
    """止めた後に、画面の記録から first（画面の文）と handover（止めた時の事実と最後の画面）を作る。作った物の名を返す。"""
    try:
        fd = os.open(rec["screen"], os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return []
    with os.fdopen(fd, "rb") as f:
        data = f.read()
    seen, last = screen_text(data)
    made = []
    head = f"<!-- 画面の記録 {os.path.basename(rec['screen'])}（{len(data)} バイト）から role.py が機械で取り出した -->\n"
    if write_new(rec["first"], head + "# 画面に出た行（出た順、重ねない）\n\n" + "\n".join(seen) + "\n"):
        made.append("first")
    if write_new(rec["handover"], head + "# 止めた時の事実\n\n" + "\n".join("- " + x for x in facts) +
                 "\n\n# 最後の画面\n\n" + "\n".join(last) + "\n"):
        made.append("handover")
    return made


def records(place: str, stamp: str) -> dict[str, str]:
    """記録の場所を用意する（場所 0700、画面の記録 0600 を新しく作る。リンクは使わない）。"""
    d = os.path.join(place, "handover")
    os.makedirs(d, mode=0o700, exist_ok=True)
    if os.path.islink(d) or not os.path.isdir(d):
        raise Stop(f"記録の場所 {d} がリンクか、場所でない")
    for n in range(1, 100):                                       # 同じ秒の start が重なれば -2、-3 … を付ける
        tag = stamp if n == 1 else f"{stamp}-{n}"
        rec = {k: os.path.join(d, f"{tag}-{k}{ext}") for k, ext in (("screen", ".log"), ("first", ".md"), ("handover", ".md"))}
        try:
            os.close(os.open(rec["screen"], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600))
            return rec
        except FileExistsError:
            continue
    raise Stop(f"記録の名が尽きた（{d} に {stamp} の物が 99 個）")


def lock_path(work: str, role: str) -> str:
    return os.path.join(work, LOCKDIR, f"{role}.json")


def read_lock(work: str, role: str) -> dict[str, Any] | None:
    try:
        with open(lock_path(work, role), encoding="utf-8") as f:
            lk = json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        raise Stop(f"役割 {role} の印を読めない（{type(e).__name__}）：中身を確かめてから退ける")
    pid = lk.get("pid") if isinstance(lk, dict) else 0
    if pid is not None and not (type(pid) is int and pid > 1):     # C の #172 の軽微：番号 1 以下・数でない物は使わない
        raise Stop(f"役割 {role} の印の番号が正しくない（{pid!r}）：中身を確かめてから退ける")
    return lk


def alive(lock: dict[str, Any]) -> bool:
    return lock.get("pid") is not None and start_time(int(lock["pid"])) == lock.get("starttime")


def _lockdir(work: str) -> str:
    d = os.path.join(work, LOCKDIR)
    os.makedirs(d, mode=0o700, exist_ok=True)
    if os.path.islink(d):
        raise Stop("印の場所がリンク")
    return d


def take_lock(work: str, role: str, data: dict[str, Any]) -> None:
    """窓を作る前に、番号なしの印を O_EXCL で先に取る（E の #172 の軽微 1：同時の 2 つの start の片方だけが進む）。"""
    _lockdir(work)
    try:
        fd = os.open(lock_path(work, role), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        raise Stop(f"役割 {role} の印が既に在る（同時に別の start が走ったか）") from None
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)


def fill_lock(work: str, role: str, data: dict[str, Any]) -> None:
    """取った印に、起こした処理の番号を書く（同じ場所に書いてから置き換える）。"""
    tmp = os.path.join(_lockdir(work), f".{role}.json.tmp")
    if os.path.lexists(tmp):                                      # E の #172 の軽微：前の異常終了の残り。消さずに退ける
        os.rename(tmp, f"{tmp}.stale-{int(time.time())}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, lock_path(work, role))


def busy(work: str, tm: Tmux, ps: list[dict[str, Any]]) -> tuple[list[str], list[str]]:
    """このホストで役割が動いている形（橋・印の生きた役割・窓・作業の場所が合う claude の処理・そのほかの全ての claude の処理）と、
    読めない印の役割。そのほかの claude の処理は作業の場所に依らず数える（橋の子は作業の場所が <作業> そのもの：E の #211）。"""
    codex = [p["pid"] for p in ps if p.get("engine") == "codex"]
    ps = [p for p in ps if p.get("engine") != "codex"]
    br = bridge(ps)
    wins = tm.windows()
    alive_, broken = [], []
    for r in ROLES:
        try:
            lk = read_lock(work, r)
        except Stop:
            broken.append(r)
            continue
        if lk and alive(lk):
            alive_.append(r)
    mine = [p for p in ps if os.path.dirname(p["cwd"]) == work and os.path.basename(p["cwd"]).startswith("session-")]
    here = sorted({os.path.basename(p["cwd"])[len("session-"):] for p in mine})
    rest = sorted(p["pid"] for p in ps if p["pid"] not in br and p not in mine)   # E の #211 の Major 1：橋の子（作業の場所＝<作業>）
    found = [f"橋（番号 {'・'.join(map(str, br))}）"] * bool(br) + [f"印の生きた役割 {'・'.join(alive_)}"] * bool(alive_) + \
        [f"窓 {'・'.join(sorted(wins))}"] * bool(wins) + [f"作業の場所が合う claude {'・'.join(here)}"] * bool(here) + \
        [f"そのほかの claude の処理（番号 {'・'.join(map(str, rest))}。橋の子を含む。作業の場所に依らない）"] * bool(rest)
    if codex:
        found.append("Codex の処理が動作中：" + str(len(codex)))
    return found, broken


def status(work: str, tm: Tmux, ps: list[dict[str, Any]], out) -> int:
    wins = tm.windows()
    br = bridge(ps)
    print(f"== 橋（claude rc）：{'動いている（番号 ' + '・'.join(map(str, br)) + '）' if br else '無い'}", file=out)
    print("| 役割 | 印（番号） | 印の処理 | 窓 | 作業の場所が合う claude の処理 |", file=out)
    print("| --- | --- | --- | --- | --- |", file=out)
    for r in ROLES:
        here = [p["pid"] for p in ps if p["cwd"] == os.path.join(work, f"session-{r}")]
        try:
            lk = read_lock(work, r)
        except Stop as e:                                         # C の #172 の軽微：1 つの壊れた印で全体を止めない
            print(f"| {r} | 読めない | {e} | {'在る' if 'role-' + r in wins else 'なし'} | "
                  f"{'・'.join(map(str, here)) if here else 'なし'} |", file=out)
            continue
        state = ("―" if not lk else "起こしている途中か、途中で止まった（番号なし）" if lk.get("pid") is None else
                 "生きている" if alive(lk) else "生きていない（古い印）")
        print(f"| {r} | {lk['pid'] if lk and lk.get('pid') is not None else 'なし'} | {state} | "
              f"{'在る（番号 %d）' % wins['role-' + r] if 'role-' + r in wins else 'なし'} | "
              f"{'・'.join(map(str, here)) if here else 'なし'} |", file=out)
    if br:
        print("== 橋の子は作業の場所で役割を見分けられない（どれも作業の場所の根）：役割ごとの稼働は claude.ai の会話の一覧で見る",
              file=out)
    return 0


REPOS = ("t0m0h1r0/ccd-two-phase", "t0m0h1r0/ai-research-harness")   # 名称の変更の段 2（その 131〜133）：新しい名を明示


def queue_rows(run: Callable[..., Any], repos: tuple[str, ...] = REPOS,
               timeout: int = 120) -> tuple[dict[str, dict[str, list[str]]], list[str]]:
    """役割ごとの owner:<x>・needs:<x> の開いている Issue・PR の行と、読めなかったリポジトリ（gh api、読むだけ）。"""
    rows: dict[str, dict[str, list[str]]] = {r: {"owner": [], "needs": []} for r in ROLES}
    bad = []
    for repo in repos:
        p = run(["gh", "api", "--paginate", f"repos/{repo}/issues?state=open&per_page=100"],
                capture_output=True, text=True, timeout=timeout)
        try:
            items = json.loads(p.stdout) if p.returncode == 0 else None
        except ValueError:
            items = None
        if not isinstance(items, list):
            bad.append(f"{repo}（gh の終了 {p.returncode}）")
            continue
        short = repo.split("/")[1]
        for it in items:
            names = [x.get("name", "") for x in it.get("labels", [])]
            st = next((n[len("status:"):] for n in names if n.startswith("status:")), "―")
            line = (f"{short}#{it['number']}{'（PR）' if 'pull_request' in it else ''} {st} "
                    f"{it.get('title', '')[:50]}")
            for kind in ("owner", "needs"):
                for r in ROLES:
                    if f"{kind}:{r}" in names:
                        rows[r][kind].append(line)
    return rows, bad


def queue(run: Callable[..., Any], out, repos: tuple[str, ...] = REPOS) -> int:
    """役割ごとの owner:<x>・needs:<x> の開いている Issue・PR（v0.2.0-3）。リポジトリごとに 1 回読む。"""
    rows, bad = queue_rows(run, repos)
    print("== キュー（開いている物。ラベルは今の最優先を表さない事が在る）", file=out)
    print("| 役割 | owner | needs |", file=out)
    print("| --- | --- | --- |", file=out)
    for r in ROLES:
        print(f"| {r} | {len(rows[r]['owner'])} | {len(rows[r]['needs'])} |", file=out)
    for r in ROLES:
        for kind in ("owner", "needs"):
            for line in rows[r][kind]:
                print(f"  {r} {kind}：{line}", file=out)
    if bad:
        print("=== ROLE STOP：キューを読めない：" + "・".join(bad) + " ===", file=out)
        return 1
    return 0


def aside(path: str, tag: str) -> str:
    """消さずに名を替える（同じ名が在れば -2、-3 … を付け、前に退けた物を上書きしない：C の #179 の軽微）。新しい名を返す。"""
    for n in range(1, 1000):
        new = f"{path}.{tag}" if n == 1 else f"{path}.{tag}-{n}"
        if not os.path.lexists(new):
            os.rename(path, new)
            return new
    raise Stop(f"{path} を退ける名が尽きた")


def stopped_path(work: str, role: str) -> str:
    return os.path.join(work, LOCKDIR, f"{role}.stopped.json")


def leave_stopped(work: str, role: str, data: dict[str, Any], stamp: str) -> None:
    """止めた印を残す（前の物が在れば、消さずに .old-<日時> に名を替える）。"""
    p = stopped_path(work, role)
    _lockdir(work)
    if os.path.lexists(p):
        aside(p, f"old-{stamp}")
    if not write_new(p, json.dumps(data, ensure_ascii=False, indent=1) + "\n"):
        raise Stop(f"止めた印 {p} を書けない")


def read_stopped(work: str, role: str) -> dict[str, Any] | None:
    try:
        fd = os.open(stopped_path(work, role), os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return None
    except OSError as e:
        raise Stop(f"役割 {role} の止めた印を読めない（{type(e).__name__}）") from None
    with os.fdopen(fd, encoding="utf-8") as f:
        try:
            d = json.load(f)
        except ValueError:
            raise Stop(f"役割 {role} の止めた印が壊れている：中身を確かめてから退ける") from None
    if not isinstance(d, dict):
        raise Stop(f"役割 {role} の止めた印が壊れている：中身を確かめてから退ける")
    return d


def first(work: str, role: str, out) -> int:
    """今の画面の記録から「画面に出た行」を出す（読むだけ）。印が無い・記録の場所が handover の下でない時は止まる。"""
    lk = read_lock(work, role)
    if not lk:
        raise Stop(f"役割 {role} の印が無い（動いていない）：止めた後は handover の下の first.md を読む")
    rec = lk.get("records") or {}
    hd = os.path.join(work, f"session-{role}", "handover")
    if not (isinstance(rec.get("screen"), str) and os.path.dirname(rec["screen"]) == hd):
        raise Stop(f"印の画面の記録の場所が {hd} の下でない")
    try:
        fd = os.open(rec["screen"], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        raise Stop("画面の記録を読めない（無いかリンク）") from None
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise Stop("画面の記録が通常のファイルでない")
        data = f.read()
    seen, _ = screen_text(data)
    print(f"<!-- 画面の記録 {os.path.basename(rec['screen'])}（{len(data)} バイト）から role.py first が取り出した。"
          f"起こした：{lk.get('started')}、問い：{'はい' if lk.get('ask') else 'いいえ'} -->", file=out)
    print("\n".join(seen), file=out)
    return 0


def after_stop(work: str, role: str, lk: dict[str, Any], reason: str, signal_: str, run: Callable[..., Any] | None,
               out, now: Callable[[], _dt.datetime]) -> None:
    """止めた後（または処理が自分で終わっていた時）に、画面の記録から 2 つを作り、止めた印を残す。失敗は止めを壊さない。"""
    place = os.path.join(work, f"session-{role}")
    rec = lk.get("records") or {}
    hd = os.path.join(place, "handover")
    if rec and not all(isinstance(rec.get(k), str) and os.path.dirname(rec[k]) == hd for k in ("screen", "first", "handover")):
        print(f"== 印の記録の場所が {hd} の下でない：画面の記録から作らない", file=out)   # C の #178 の軽微
        rec = {}
    when = now().strftime("%Y-%m-%dT%H:%M:%SZ")
    if rec:
        try:
            made = extract(rec, [f"止めた：{when}", f"番号：{lk.get('pid')}", f"信号：{signal_}", f"理由：{reason}",
                                 f"起こした：{lk.get('started')}", f"名指しの仕事：{lk.get('task') or 'なし'}",
                                 f"確かめの形：{'はい' if lk.get('trial') else 'いいえ'}"])
            print(f"== 画面の記録から作った：{'・'.join(made) if made else 'なし（画面の記録が無いか、既に在る）'}", file=out)
        except Exception as e:                                    # noqa: BLE001 -- 止めた後の補助が、止めた事を壊さない
            print(f"== 画面の記録から作れなかった（{type(e).__name__}）。役割は止めた", file=out)
        have = [k for k in ("screen", "first", "handover") if os.path.isfile(rec.get(k, "")) and os.path.getsize(rec[k])]
        print(f"== 記録：{os.path.dirname(rec['screen'])}（中身の在る物：{'・'.join(have) if have else 'なし'}）", file=out)
    q: list[str] | str = "読んでいない"
    if run is not None:
        try:
            rows, bad = queue_rows(run, timeout=15)               # E の #179 の軽微：止めた後に長く待たない
            q = [f"{k}：{x}" for k in ("owner", "needs") for x in rows[role][k]] + [f"読めない：{b}" for b in bad]
        except Exception as e:                                    # noqa: BLE001
            q = f"読めない（{type(e).__name__}）"
    try:
        leave_stopped(work, role, {"stopped": when, "reason": reason, "signal": signal_, "pid": lk.get("pid"),
                                   "task": lk.get("task"), "trial": lk.get("trial"),
                                   "handover": rec.get("handover") if rec and os.path.isfile(rec.get("handover", "")) else None,
                                   "queue": q}, now().strftime("%Y%m%dT%H%M%SZ"))
        print(f"== 止めた印を残した：{stopped_path(work, role)}（次の start {role} がこれを読んで再開する）", file=out)
    except Exception as e:                                        # noqa: BLE001
        print(f"== 止めた印を残せなかった（{type(e).__name__}）。役割は止めた", file=out)


MARK_DEST = "t0m0h1r0/ai-research-preserve"   # 保全と同じ非公開の置き先（preserve.DEST と同じ：envmark.py が照らす）
ENV_FILE = ".arh-env"
NAME = re.compile(r"env-[0-9a-f]{8}")
MARK = "active/writer.json"
SNAP_NAME = re.compile(r"\d{8}T\d{6}Z")   # 保全の写しの名（snapshots/<名>）


def released(mark: dict[str, Any] | None) -> dict[str, Any] | None:
    """v0.5 の T1：印を書いた環境が手放した印（{at, snapshot, note}）。無ければ None。形は read_mark が照らす。"""
    return mark.get("released") if isinstance(mark, dict) else None


def env_name(work: str) -> str | None:
    try:
        fd = os.open(os.path.join(work, ENV_FILE), os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return None
    except OSError:
        raise Stop("この環境の名のファイルを読めない（リンクか）") from None
    with os.fdopen(fd, encoding="utf-8") as f:
        name = f.read().strip()
    if not NAME.fullmatch(name):
        raise Stop("この環境の名のファイルが壊れている")
    return name


class Vanished(Stop):
    """印が消えた（置き先の履歴に、印の場所への書き込みが在るのに、今は無い）。last＝消える前の最後の印（読めなければ None）。"""

    def __init__(self, msg: str, last: dict[str, Any] | None):
        super().__init__(msg)
        self.last = last


def mark_history(run: Callable[..., Any]) -> list[dict[str, Any]]:
    """印の場所に触れた置き先のコミット（新しい順、2 つまで）。"""
    p = run(["gh", "api", f"repos/{MARK_DEST}/commits?path={MARK}&per_page=2"], capture_output=True, text=True, timeout=30)
    if p.returncode != 0:
        raise Stop(f"印の履歴を読めない（gh の終了 {p.returncode}）")
    try:
        h = json.loads(p.stdout)
    except ValueError:
        raise Stop("印の履歴を読めない（形が違う）") from None
    if not isinstance(h, list):
        raise Stop("印の履歴を読めない（形が違う）")
    return h


def read_mark(run: Callable[..., Any]) -> tuple[dict[str, Any] | None, str | None]:
    """(印, その版の sha)。初めから印が無ければ (None, None)。運用を始めた後に消えていれば Vanished（その 74 の A：
    「印が無い」と「印が消えた」を、置き先の履歴で分ける。手元の記録では決めない）。読めなければ Stop。"""
    q = run(["gh", "api", f"repos/{MARK_DEST}", "--jq", ".full_name"], capture_output=True, text=True, timeout=30)
    if q.returncode != 0:                                         # C の #184：置き先そのものの 404 を「印が無い」と読まない
        raise Stop(f"印の置き先を読めない（gh の終了 {q.returncode}。無いか、権限が無い）")
    p = run(["gh", "api", f"repos/{MARK_DEST}/contents/{MARK}"], capture_output=True, text=True, timeout=30)
    if p.returncode != 0:
        if '"status":"404"' in (p.stdout or "").replace(" ", ""):   # gh api の実物：本文の JSON に "status":"404"
            h = mark_history(run)
            if not h:
                return None, None
            last = None
            if len(h) > 1 and isinstance(h[1], dict) and isinstance(h[1].get("sha"), str):   # 消える前の最後の書き込み
                q2 = run(["gh", "api", f"repos/{MARK_DEST}/contents/{MARK}?ref={h[1]['sha']}"],
                         capture_output=True, text=True, timeout=30)
                try:
                    last = json.loads(base64.b64decode(json.loads(q2.stdout)["content"]).decode("utf-8")) \
                        if q2.returncode == 0 else None
                except (ValueError, KeyError, TypeError):
                    last = None
            who = (f"最後は {last.get('env')}（世代 {last.get('gen', '―')}）" if isinstance(last, dict) else "最後の中身は読めない")
            raise Vanished(f"印が消えた（前は在った。{who}）：起こさない。戻すのは人の "
                           "envmark.py claim --from vanished --old-stopped だけ", last if isinstance(last, dict) else None)
        raise Stop(f"印を読めない（gh の終了 {p.returncode}）")
    try:
        d = json.loads(p.stdout)
        mark = json.loads(base64.b64decode(d["content"]).decode("utf-8"))
        sha = d["sha"]
    except (ValueError, KeyError, TypeError):
        raise Stop("印を読めない（形が違う）") from None
    if not (isinstance(mark, dict) and isinstance(mark.get("env"), str) and NAME.fullmatch(mark["env"])):
        raise Stop("印の中身が壊れている")
    r = mark.get("released")
    if r is not None and not (isinstance(r, dict) and isinstance(r.get("at"), str)
                              and isinstance(r.get("snapshot"), str) and SNAP_NAME.fullmatch(r["snapshot"])):
        raise Stop("印の中身が壊れている（手放しの形が違う）")
    return mark, sha


def writer_state(work: str, run: Callable[..., Any]) -> tuple[str, str]:
    """("this" | "released" | "other" | "none", 文)。読めない・この環境の名が無い時は Stop（通る側に倒さない）。
    released＝印はこの環境の物だが、この環境が手放した（v0.5 の T1）：どの環境も書いてよくない。次の環境の claim を待つ。"""
    me = env_name(work)
    mark, _ = read_mark(run)
    if mark is None:
        return "none", "印が無い"
    r = released(mark)
    if r:
        who = "この環境" if mark["env"] == me else "別の環境"
        text = (f"{who} {mark['env']} が印を手放した（世代 {mark.get('gen', '―')}、{r['at']}、写し {r['snapshot']}）："
                "どの環境も書いてよくない。取るのは次の環境の envmark.py claim")
        return ("released" if mark["env"] == me else "other"), text
    if me is None:                                                # 名の無い環境は、書いてよい環境ではない（別の環境と同じ扱い）
        return "other", (f"別の環境 {mark['env']} が書いてよい（世代 {mark.get('gen', '―')}、{mark.get('since')} から。"
                         "この環境は名なし）")
    if mark["env"] == me:
        hold = "（喪失後の計算照合待ち。予約・再投入は禁止）" if "compute_hold" in mark else ""
        return "this", f"この環境 {me} が書いてよい{hold}（世代 {mark.get('gen', '―')}、{mark.get('since')} から）"
    return "other", f"別の環境 {mark['env']} が書いてよい（世代 {mark.get('gen', '―')}、{mark.get('since')} から）"


def task_ok(task: str) -> bool:
    return task.count("#") == 1 and task.split("#")[1].isdigit() and "/" in task.split("#")[0]


def start(work: str, role: str, task: str | None, trial: bool, claude: str, tm: Tmux,
          ps: list[dict[str, Any]], out, now: Callable[[], _dt.datetime], run: Callable[..., Any] | None = None,
          *, ask: bool = False) -> int:
    place = os.path.join(work, f"session-{role}")
    if not os.path.isdir(place):
        raise Stop(f"作業の場所 {place} が無い")
    br = bridge(ps)
    if br:
        raise Stop("この環境では Remote Control の橋が動いている（番号 " + "・".join(map(str, br)) + "）：橋の子は役割を見分け"
                   "られないので、この命令では起こさない")
    lk = read_lock(work, role)
    if lk and lk.get("pid") is None:
        raise Stop(f"役割 {role} の印が番号なし（別の start が起こしている途中か、前の start が途中で止まった）："
                   "窓と処理を確かめてから、印を退ける")
    if lk and alive(lk):
        raise Stop(f"役割 {role} は既に動いている（印の番号 {lk['pid']}）")
    if "role-" + role in tm.windows():
        raise Stop(f"tmux に role-{role} の窓が既に在る")
    here = [p["pid"] for p in ps if p["cwd"] == place]
    if here:
        raise Stop(f"作業の場所が {place} の claude の処理が既に在る（番号 {'・'.join(map(str, here))}。手で起こした物か）")
    if task is not None and not task_ok(task):
        raise Stop("--task は <owner/repo#番号> の形")
    try:                                                          # v0.3.1：「いま書いてよい環境」の印（B 7481429272）
        state, mark_text = writer_state(work, run or subprocess.run)
    except Stop as e:
        raise Stop(f"書いてよい環境の印を確かめられない（{e}）：起こさない") from None
    if state in ("other", "released"):
        raise Stop(f"{mark_text}：この環境では起こさない（進む道は、切り替えの手順の envmark.py claim だけ。"
                   "手放しを取り消すのは、手放した環境の envmark.py release --cancel）")
    if state == "none":
        print("== 注意：書いてよい環境の印が無い（envmark.py。今の運用は止めない）", file=out)
    if lk:                                                        # 生きていない印：退けて続ける（消さずに名を替える）
        old = aside(lock_path(work, role), "stale-" + now().strftime("%Y%m%dT%H%M%SZ"))
        print(f"== 古い印を退けた（{os.path.basename(old)}：番号 {lk['pid']} は生きていない）", file=out)
        after_stop(work, role, lk, "処理が自分で終わっていた（利用枠の枯渇・処理の終了など。印は古い）", "なし", run, out, now)
    prev = read_stopped(work, role)
    if prev and task is None and prev.get("task"):
        if not (isinstance(prev["task"], str) and task_ok(prev["task"])):   # C の #179 の軽微：--task と同じ形で照らす
            raise Stop(f"止めた印の名指しの仕事が <owner/repo#番号> の形でない（{prev['task']!r}）：中身を確かめてから退ける")
        task = prev["task"]
        print(f"== 前回の名指しの仕事を引き継ぐ：{task}", file=out)
    started = now().strftime("%Y-%m-%dT%H:%M:%SZ")
    take_lock(work, role, {"pid": None, "starttime": None, "task": task, "trial": trial, "ask": ask, "started": started})
    try:
        rec = records(place, now().strftime("%Y%m%dT%H%M%SZ"))
    except Stop:
        os.remove(lock_path(work, role))                          # 窓を作る前：取った印を返す
        raise
    text = start_text(role, work, task, trial, ask)
    memo = os.path.join(place, "handover", "now.md")             # v0.5：役割ごとの作業の紙（#1 G 7489020594・F 7489029389）
    if os.path.isfile(memo) and not os.path.islink(memo):
        text += f"作業の紙 {memo} を最初に読んでください（この環境の中。GitHub には書かない）。"
    if prev:
        text += (f"前回のこの役割は {prev.get('stopped')} に止まった（理由：{prev.get('reason')}）。"
                 f"止めた時の事実と最後の画面は {prev.get('handover') or '（作れなかった）'}、その時のキューは "
                 f"{stopped_path(work, role)} に在る（この環境の中）。読んでから、続きを始めてください。")
    argv = [claude, text]
    has = tm("has-session", "-t", SESSION).returncode == 0
    p = (tm("new-window", "-d", "-t", SESSION + ":", "-n", f"role-{role}", "-c", place, "--", *argv) if has else
         tm("new-session", "-d", "-s", SESSION, "-n", f"role-{role}", "-c", place, "--", *argv))
    if p.returncode != 0:
        os.remove(lock_path(work, role))                          # 窓が無い：取った印を返す
        raise Stop(f"tmux で窓を作れない（終了 {p.returncode}。印は返した）")
    try:
        pid = tm.windows().get(f"role-{role}")
        st = start_time(pid) if pid else None
        if not st:
            raise Stop(f"role-{role} の窓の処理が見つからない（すぐ終わったか）。番号なしの印を残した：tmux の窓を確かめてから退ける")
        fill_lock(work, role, {"pid": pid, "starttime": st, "task": task, "trial": trial, "ask": ask, "started": started,
                               "records": rec})
        pp = tm("pipe-pane", "-o", "-t", f"{SESSION}:role-{role}", "cat >> " + shlex.quote(rec["screen"]))
        if pp.returncode != 0:                                        # 記録が取れなくても役割は動いている：止めずに知らせる
            print(f"== 注意：画面の記録を始められない（tmux pipe-pane の終了 {pp.returncode}）。役割は起きている", file=out)
        print(f"== 役割 {role} を起こした：tmux の {SESSION}:role-{role}（番号 {pid}）"
              f"{'、名指し ' + task if task else ''}{'、確かめ（書かない頼み）' if trial else ''}", file=out)
        print(f"== 見る：tmux {' '.join(tm.base[1:]) + ' ' if len(tm.base) > 1 else ''}attach -t {SESSION}（窓を替える：Ctrl-b の後に窓の番号）。"
              f"止める：role.py stop {role}", file=out)
        if prev:
            try:                                                      # E の #179 の軽微：役割は起きている。名替えの失敗で止まりにしない
                used = aside(stopped_path(work, role), "used-" + now().strftime("%Y%m%dT%H%M%SZ"))
                print(f"== 前回の止めた印を始めの文に添えた（{os.path.basename(used)} に名を替えた）", file=out)
            except (OSError, Stop) as e:
                print(f"== 注意：前回の止めた印の名を替えられない（{type(e).__name__}）。役割は起きている。次の start も同じ印を読む", file=out)
        print(f"== 記録：{rec['screen']}（画面）。止める時に、ここから {os.path.basename(rec['first'])}（画面の文）と "
              f"{os.path.basename(rec['handover'])}（止めた時の事実と最後の画面）を作る", file=out)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as e:
        print(f"=== 起動後の失敗。役割を止めていない：{e}",file=out)
        return 3
    return 0


def stop(work: str, role: str, kill: bool, ps: list[dict[str, Any]], out,
         wait: Callable[[float], None] = time.sleep,
         now: Callable[[], _dt.datetime] = lambda: _dt.datetime.now(_dt.timezone.utc),
         reason: str = "手で止めた", run: Callable[..., Any] | None = None) -> int:
    lk = read_lock(work, role)
    place = os.path.join(work, f"session-{role}")
    others = [p["pid"] for p in ps if p["cwd"] == place and (not lk or p["pid"] != lk.get("pid"))]
    if not lk:
        raise Stop(f"役割 {role} の印が無い（この命令で起こした物でない）" +
                   (f"。作業の場所が合う claude の処理：番号 {'・'.join(map(str, others))}（止めるなら番号で手で）" if others else ""))
    if lk.get("pid") is None:
        raise Stop(f"役割 {role} の印が番号なし（起こしている途中か、途中で止まった）：止める番号が無い。窓と処理を確かめる")
    pid = int(lk["pid"])
    if not alive(lk):
        raise Stop(f"印の番号 {pid} は生きていない（古い印）。止める物は無い：次の start が退ける")
    try:
        cwd = os.readlink(f"/proc/{pid}/cwd")
    except OSError:
        cwd = None
    if cwd != place:
        raise Stop(f"番号 {pid} の作業の場所が印と合わない（{cwd}）：止めない")
    os.kill(pid, signal.SIGKILL if kill else signal.SIGTERM)
    for _ in range(50):                                           # 最大 10 秒、止まったかを見る（この命令の中だけ）
        if start_time(pid) != lk["starttime"]:
            break
        wait(0.2)
    else:
        raise Stop(f"番号 {pid} に{'SIGKILL' if kill else 'SIGTERM'}を送ったが、10 秒で止まらない（印は残した）。もう一度 --kill で")
    os.remove(lock_path(work, role))
    print(f"== 役割 {role} を止めた（番号 {pid}、{'SIGKILL' if kill else 'SIGTERM'}）。印を消した", file=out)
    after_stop(work, role, lk, reason, "SIGKILL" if kill else "SIGTERM", run, out, now)
    if others:
        print(f"== ほかに作業の場所が合う claude の処理が在る：番号 {'・'.join(map(str, others))}（止めていない）", file=out)
    return 0


def main(argv: list[str] | None = None, run: Callable[..., Any] = subprocess.run, out=sys.stdout,
         proc: str = "/proc", now: Callable[[], _dt.datetime] = lambda: _dt.datetime.now(_dt.timezone.utc),
         wait: Callable[[float], None] = time.sleep) -> int:
    ap = argparse.ArgumentParser(prog="role.py")
    ap.add_argument("--work", default=_roles.work_home())
    ap.add_argument("--tmux-socket", help="tmux の場所（試験用。/ を含めば -S、ほかは -L。既定は既定のサーバ）")
    ap.add_argument("--claude", help="claude の絶対の場所（既定：PATH か ~/.local/bin/claude）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s0 = sub.add_parser("status")
    s0.add_argument("--queue", action="store_true", help="役割ごとの owner・needs の開いている Issue・PR も出す（gh で読む）")
    s1 = sub.add_parser("start")
    s1.add_argument("role")
    s1.add_argument("--task")
    s1.add_argument("--trial", action="store_true")
    s1.add_argument("--ask", action="store_true", help="始めの文に、引き継ぎの問いの 7 つを添える（v0.5 の T3）")
    s3 = sub.add_parser("first")
    s3.add_argument("role")
    s2 = sub.add_parser("stop")
    s2.add_argument("role")
    s2.add_argument("--kill", action="store_true")
    s2.add_argument("--reason", default="手で止めた", help="止めた理由（止めた印に残し、次の start が読む）")
    a = ap.parse_args(argv)
    try:
        if a.cmd != "status" and (len(a.role) != 1 or a.role not in ROLES):
            raise Stop(f"役割は {TEAM.words()} の 1 文字")
        work = os.path.abspath(a.work)
        tm = Tmux(run, a.tmux_socket)
        managed = os.path.lexists(os.path.join(work, ".arh-engine"))
        ps = procs(proc, include_codex=managed and a.cmd=="start")
        if a.cmd == "status":
            code = status(work, tm, ps, out)
            return queue(run, out) if a.queue else code
        if a.cmd == "stop":
            return stop(work, a.role, a.kill, ps, out, wait, now, a.reason, run)
        if a.cmd == "first":
            return first(work, a.role, out)
        claude = a.claude or shutil.which("claude") or os.path.join(os.path.expanduser("~"), ".local", "bin", "claude")
        if not (os.path.isabs(claude) and os.access(claude, os.X_OK)):
            raise Stop(f"claude が見つからない（{claude}）")
        if shutil.which(tm.base[0]) is None:
            raise Stop("tmux が無い（apt-get install tmux）")
        def launch():
            return start(work, a.role, a.task, a.trial, claude, tm, ps, out, now, run, ask=a.ask)
        if managed:
            import writer_guard
            from contextlib import ExitStack
            with ExitStack() as stack:
                try:
                    stack.enter_context(writer_guard.exclusive(work))
                    writer_guard.check_claude(work, run, proc)
                except (writer_guard.Denied, OSError, ValueError, KeyError, TypeError,
                        writer_guard.role.Stop, subprocess.SubprocessError) as e:
                    raise Stop(f"担当権限が確認できない：{e}") from e
                return launch()
        return launch()
    except (OSError, subprocess.SubprocessError) as e:
        print(f"=== ROLE STOP：{e} ===",file=out)
        return 1
    except Stop as e:
        print(f"=== ROLE STOP：{e} ===", file=out)
        return 1


if __name__ == "__main__":
    sys.exit(main())
