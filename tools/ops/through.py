#!/usr/bin/env python3
"""v0.5 の T4（ai-research-harness #206 の 5 節）：通しの貼る文の本体。段の状態を読んで、既に在る命令を順に呼ぶだけ。

    python3 -I tools/ops/through.py research --form alpha|beta     （今の研究の環境の root の端末。貼る文 R）
    python3 -I tools/ops/through.py backup                         （予備の環境の root の端末。貼る文 P）

人が貼る文の中でだけ流す。Claude の会話の中（環境の変数 CLAUDECODE）では止まる（技術の強制ではない：変数を外せば越えられる。
`--old-stopped` が人の申告であるのと同じ既知の制約）。止めを外す引数は無い。
段の進みは <作業>/.arh-through/<側>.json（0600）に残し、流し直すと済んだ段は飛ばす（端末が閉じたら、同じ文をもう 1 回）。
手放しの取り消しは、この命令ではしない（止まりの行に `envmark.py release --cancel` を出す）。
待つのは機械（GitHub と印を 60 秒ごとに読む）。待つ仕組みを置く理由：人の操作を、どちらの側も 1 回の貼り付けに保つため。

research（S2・S6・S7）：
  1 準備を待つ：#1 に F の「通しの準備」の 1 行目が在るまで待つ（印の文は、書き手が OWNER・MEMBER・COLLABORATOR の物だけ数える）。
  2 人の確かめ 3 つ（端末で 1 回だけ。いいえなら何も変えずに止まる）。
  3 取りこぼし（switch.py の段 5）が 0 である事。橋（claude rc）を番号と起動の時刻を照らして止め（SIGTERM）、橋の子を含む
    このホストの全ての claude の処理が消えるまで待つ（60 秒。消えなければ止まる。SIGKILL はしない）。
  4 最後の保全（preserve.py）→ 5 印を手放す（envmark.py release --snapshot）。
  6 予備の側が手放すまで待つ → 7 予備の写しから差を戻す（restore.py --update --expect-base <4 の写し>。空流しの後）。
  8 印を取る（envmark.py claim --from <予備の名> --old-stopped：根拠は 2 の人の確かめと、予備が書いた手放しの機械の読み）。
  9 形：beta は role.py start <x> --ask を 7 つ。alpha は、人が橋を起こして会話を開く事を出す。
backup（S0・S3・S5）：
  1 前の確かめ：印が別の環境を指す（envmark status＝2）。switch.py check を出す（読むだけ）。各クローンの push の前の門と
    pin を restore.py --check-gates で読み、無い・合わなければ止まる（読むだけ）。
  2 信頼の答え：まだの役割ごとに、その作業の場所で claude を端末の前に開く。人が信頼の問いに答え、/exit で閉じる（道具は答えない・
    設定のファイルを読まない・書かない）。「はい」でなかった役割は 6 で起こさずに数え、3 の待ちの前なら、流し直すたびに
    その役割だけ聞き直す。
  3 今の側が手放すまで待つ → 4 その写しから差を戻す（空流しの後）→ 5 印を取る（claim --from <今の側の名> --old-stopped）。
  6 role.py start <x> --ask を 7 つ（起こせない役割は飛ばして数える）。
  7 #1 に B の「確かめ終わり」の 1 行目が在るか、起こしてから 4 時間まで待つ → 8 role.py stop を全て → 9 保全 → 10 手放す。
終了の値：0 = 最後まで済んだ、1 = 止まった（止まりの行に、その時の状態と戻り方）。
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import signal
import subprocess
import sys
import time
from typing import Any, Callable

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import role  # noqa: E402
import switch  # noqa: E402
from verdict import TRUSTED  # noqa: E402  （waits.py・verdict.py と同じ書き手の絞り）

HERE = os.path.dirname(os.path.abspath(__file__))
ISSUE = "t0m0h1r0/ai-research-harness/issues/1"
READY = "【F 研究執行】v0.5 通しの準備：済み"
DONE = "【B 総監督】v0.5 通しの確かめ：終わり"
POLL = 60
CAP = 4 * 3600
FAILS = 60                     # 待ちの読みが続けて失敗した時に止まる回数（60 秒ごとで 1 時間）
SNAP_LINE = re.compile(r"=== PRESERVE (?:DONE：snapshots/|SAME：最新の写し snapshots/)(\d{8}T\d{6}Z)")
QUESTIONS = ("待ちの記録に載っていない計算（包みを通さずに流した物）が無いか、確かめましたか",
             "claude.ai の会話の一覧に、ほかに動いている会話が無いか、確かめましたか",
             "役割の外の後ろの処理（このホストの処理の一覧）が無いか、確かめましたか")


class Stop(Exception):
    pass


def tty_ask(text: str, path: str = "/dev/tty") -> str:
    """端末で問う。書きと読みを別に開く（"r+" の 1 つで開くと、端末は seek できず落ちる：E の #216 の Major 1）。"""
    with open(path, "w", encoding="utf-8") as w:
        w.write(text + "（はい／いいえ）：")
        w.flush()
    with open(path, encoding="utf-8") as r:
        return r.readline().strip()


class Through:
    def __init__(self, work: str, side: str, run: Callable[..., Any], out, ask: Callable[[str], str],
                 now: Callable[[], _dt.datetime], wait: Callable[[float], None], proc: str, kill: Callable[[int, int], None],
                 fg: Callable[[list[str], str], int], tmux_socket: str | None):
        self.work, self.side, self.run, self.out, self.ask = work, side, run, out, ask
        self.now, self.wait, self.proc, self.kill, self.fg, self.sock = now, wait, proc, kill, fg, tmux_socket
        self.path = os.path.join(work, ".arh-through", f"{side}.json")
        self.st = self.load()

    # 段の進み（このホストだけ。保全の写しに入らない）
    def load(self) -> dict[str, Any]:
        try:
            fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError:
            return {"done": []}
        except OSError:
            raise Stop(f"段の進みのファイルを読めない（{self.path}。リンクか）") from None
        with os.fdopen(fd, encoding="utf-8") as f:
            st = json.load(f)
        if not (isinstance(st, dict) and isinstance(st.get("done"), list)):
            raise Stop(f"段の進みのファイルが壊れている（{self.path}）")
        return st

    def save(self) -> None:
        d = os.path.dirname(self.path)
        os.makedirs(d, mode=0o700, exist_ok=True)
        tmp = self.path + ".new"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(self.st, f, ensure_ascii=False)
        os.replace(tmp, self.path)

    def step(self, name: str, fn: Callable[[], None]) -> None:
        if name in self.st["done"]:
            print(f"== 済み（飛ばす）：{name}", file=self.out)
            return
        print(f"== 段：{name}", file=self.out)
        fn()
        self.st["done"].append(name)
        self.save()

    def say(self, text: str) -> None:
        print(text, file=self.out)

    def stamp(self) -> str:
        return self.now().strftime("%Y-%m-%dT%H:%M:%SZ")

    # 既に在る命令を呼ぶ
    def tool(self, name: str, *args: str, ok: tuple[int, ...] = (0,), timeout: int = 3600) -> subprocess.CompletedProcess:
        p = self.run([sys.executable, "-I", os.path.join(HERE, name), *args], capture_output=True, text=True, timeout=timeout)
        for ln in (p.stdout or "").splitlines():
            print("  | " + ln, file=self.out)
        if p.returncode not in ok:
            raise Stop(f"{name} {' '.join(args[:2])} が止まった（終了 {p.returncode}）")
        return p

    def mark(self) -> tuple[dict[str, Any] | None, str | None]:
        mark, _ = role.read_mark(self.run)
        return mark, role.env_name(self.work)

    def comment_first_lines(self, since: str) -> list[str]:
        """#1 のコメントの 1 行目（書き手が TRUSTED の物だけ。公開のリポジトリ：誰でも印の文を書ける。C の #211）。"""
        p = self.run(["gh", "api", "--paginate", f"repos/{ISSUE}/comments?since={since}&per_page=100",
                      "--jq", '.[] | [.author_association, (.body | split("\\n")[0])] | @tsv'],
                     capture_output=True, text=True, timeout=60)
        if p.returncode != 0:
            raise Stop(f"#1 のコメントを読めない（gh の終了 {p.returncode}）")
        out = []
        for ln in p.stdout.splitlines():
            who, _, first = ln.partition("\t")
            if who in TRUSTED:
                out.append(first.strip())
        return out

    def until(self, what: str, cond: Callable[[], bool], cap_at: _dt.datetime | None = None) -> bool:
        """cond が真になるまで POLL 秒ごとに読む。cap_at を過ぎたら偽。読めない時は次の回に読み直す（止めない。続けて
        FAILS 回読めない時だけ止まる：E の #211 の Major 3）。"""
        n, bad = 0, 0
        while True:
            try:
                if cond():
                    return True
                bad = 0
            except (role.Stop, Stop) as e:
                bad += 1
                self.say(f"== 読めない（{e}）：次の回に読み直す（続けて {bad} 回）")
                if bad >= FAILS:
                    raise Stop(f"続けて {FAILS} 回読めない：{what}") from None
            if cap_at is not None and self.now() >= cap_at:
                return False
            if n % 10 == 0:
                self.say(f"== 待つ：{what}（{self.stamp()}。60 秒ごとに読む）")
            n += 1
            self.wait(POLL)

    def snapshot(self) -> str:
        p = self.tool("preserve.py", "--work", self.work, timeout=3600)
        m = SNAP_LINE.search(p.stdout or "")
        if not m:
            raise Stop("保全の出力から写しの名を読めない")
        return m.group(1)

    def update(self, snap: str, base: str | None) -> None:
        args = ["--update", "--snapshot", snap, "--work", self.work] + (["--expect-base", base] if base else [])
        self.tool("restore.py", *args, "--dry-run")
        self.tool("restore.py", *args)

    def stime(self, pid: int) -> str | None:
        try:
            with open(os.path.join(self.proc, str(pid), "stat"), encoding="utf-8", errors="replace") as f:
                s = f.read()
        except OSError:
            return None
        return s[s.rindex(")") + 2:].split()[19]

    def busy(self) -> list[str]:
        found, broken = role.busy(self.work, role.Tmux(self.run, self.sock), role.procs(self.proc))
        return found + [f"読めない印 {'・'.join(broken)}"] * bool(broken)

    def start_roles(self, only: list[str] | None = None) -> None:
        bad = []
        for r in role.ROLES:
            lk = role.read_lock(self.work, r)
            if lk and role.alive(lk):
                continue
            if only is not None and r not in only:                # 信頼の答えが無い：起こすと窓が問いで止まる
                bad.append(r)
                continue
            p = self.tool("role.py", "--work", self.work, *(["--tmux-socket", self.sock] if self.sock else []),
                          "start", r, "--ask", ok=(0, 1))
            if p.returncode != 0:
                bad.append(r)
        self.st["not_started"] = bad
        self.say(f"== 起こせなかった役割：{'・'.join(bad) if bad else 'なし'}（照らしの表で「起こせなかった」と数える）")


def research(t: Through, form: str) -> None:
    mark, me = t.mark()
    if me is None:
        raise Stop("この環境の名が無い（envmark.py init の後の環境で流す）")
    if "since" not in t.st:
        t.st["since"] = (t.now() - _dt.timedelta(hours=48)).strftime("%Y-%m-%dT%H:%M:%SZ")
        t.save()

    def ready():
        if not t.until("#1 の F の「通しの準備：済み」", lambda: any(x.startswith(READY) for x in t.comment_first_lines(t.st["since"]))):
            raise Stop("準備を読めない")

    def asked():
        for q in QUESTIONS:
            if t.ask(q) != "はい":
                raise Stop("人の確かめが「はい」でない：何も変えていない（橋も止めていない）")

    def close():
        mark, _ = t.mark()
        if not mark or mark["env"] != me or role.released(mark):
            raise Stop("印がこの環境を指していない・既に手放している：段の進みと印が合わない（envmark.py status を見る）")
        left, bad, _ = switch.unsaved(t.work, t.run)
        if left or bad:
            raise Stop("取りこぼしが在る・読めない（switch.py check の段 5）：何も変えていない。" + "；".join(left))
        br = role.bridge(role.procs(t.proc))
        seen = {pid: t.stime(pid) for pid in br}
        for pid, st in seen.items():
            if st is None or t.stime(pid) != st:
                raise Stop(f"橋の番号 {pid} の起動の時刻を読めない・替わった：止めない")
            t.kill(pid, signal.SIGTERM)
            t.say(f"== 橋を止めた（番号 {pid}、SIGTERM）")
        for _ in range(60):                                       # 橋と、その子（作業の場所が <作業> の claude）が消えるまで
            b = t.busy()
            if not b:
                break
            t.wait(1)
        else:
            raise Stop("橋か claude の処理が 60 秒で止まらない（" + "・".join(b) + "）：番号で確かめる（SIGKILL はしない）。"
                       "戻すなら橋を起こし直す")
        left, bad, _ = switch.unsaved(t.work, t.run)
        if left or bad:
            raise Stop("橋を止めた後に取りこぼしが在る：戻すなら橋を起こし直して、役割に push させる。" + "；".join(left))

    def keep():
        t.st["mine"] = t.snapshot()

    def release():
        t.tool("envmark.py", "--work", t.work, "release", "--snapshot", t.st["mine"])

    def wait_backup():
        def cond():
            m, _ = t.mark()
            if m and m["env"] != me and role.released(m):
                t.st["other"], t.st["theirs"] = m["env"], role.released(m)["snapshot"]
                return True
            return False
        t.until("予備の側が印を手放す", cond)

    def back():
        t.update(t.st["theirs"], t.st["mine"])

    def claim():
        t.tool("envmark.py", "--work", t.work, "claim", "--from", t.st["other"], "--old-stopped",
               "--note", "v0.5 の通し：戻し")

    def go():
        if form == "beta":
            t.start_roles()
        else:
            t.say("== 形 alpha：橋（作業の場所で claude rc）を起こし、claude.ai から役割ごとに新しい会話を開いて、始めの文と問いの 7 つを"
                  "送る（#206 の S7）。B・F は自分の新しい会話に定期の起動を作り直す")

    for name, fn in (("準備", ready), ("人の確かめ", asked), ("今の側を閉じる", close), ("最後の保全", keep),
                     ("手放す", release), ("予備を待つ", wait_backup), ("差を戻す", back), ("印を取る", claim),
                     (f"続ける（{form}）", go)):
        t.step(name, fn)


def backup(t: Through, claude: str) -> None:
    mark, me = t.mark()
    if me is None:
        raise Stop("この環境の名が無い（envmark.py init の後の環境で流す）")

    def check():
        m, _ = t.mark()
        if m and m["env"] == me:
            raise Stop("印がこの環境を指している：段の進みと印が合わない（envmark.py status を見る）")
        t.tool("switch.py", "--work", t.work, "check", ok=(0, 1))
        # この環境の各クローンに push の前の門が在り、pin と写しの版が合う事（#1 B 7523989988：環境の移しでも門が保たれる）。
        # 無ければ、役割を起こす前に止まる（門を入れるのは各クローンの持ち主か、環境の立ち上げ：restore.py）
        t.tool("restore.py", "--work", t.work, "--check-gates")

    def trust():
        done = t.st.setdefault("trusted", [])
        for r in role.ROLES:
            if r in done:
                continue
            place = os.path.join(t.work, f"session-{r}")
            if not os.path.isdir(place):
                raise Stop(f"作業の場所 {place} が無い")
            t.say(f"== 役割 {r}：claude を開く。「このフォルダを信頼するか」が出たら「Yes, I trust this folder」を選び、"
                  "出なければそのまま。何も送らずに /exit で閉じる")
            t.fg([claude], place)
            if t.ask(f"役割 {r} の作業の場所で、信頼の問いに答えたか、問いが出ずに開けましたか") == "はい":
                done.append(r)
            t.save()

    def wait_research():
        def cond():
            m, _ = t.mark()
            if m and m["env"] != me and role.released(m):
                t.st["other"], t.st["theirs"] = m["env"], role.released(m)["snapshot"]
                return True
            return False
        t.until("今の側が印を手放す", cond)

    def take():
        t.update(t.st["theirs"], None)
        t.tool("envmark.py", "--work", t.work, "claim", "--from", t.st["other"], "--old-stopped", "--note", "v0.5 の通し")

    def start():
        t.st["started_at"] = t.stamp()
        t.start_roles(t.st.get("trusted", []))

    def wait_done():
        at = _dt.datetime.strptime(t.st["started_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=_dt.timezone.utc)
        if not t.until("#1 の B の「確かめ終わり」（上限 4 時間）",
                       lambda: any(x.startswith(DONE) for x in t.comment_first_lines(t.st["started_at"])), at + _dt.timedelta(seconds=CAP)):
            t.st["capped"] = True
            t.say("== 上限の 4 時間を過ぎた：打ち切って閉じる（記録に残す）")

    def stop():
        for r in role.ROLES:
            lk = role.read_lock(t.work, r)
            if lk:
                t.tool("role.py", "--work", t.work, *(["--tmux-socket", t.sock] if t.sock else []),
                       "stop", r, "--reason", "v0.5 の通しの終わり", ok=(0, 1))
        b = t.busy()
        if b:
            raise Stop("役割が止まらない（" + "・".join(b) + "）：role.py status で見て、番号で止める")

    def keep():
        t.st["mine"] = t.snapshot()

    def release():
        t.tool("envmark.py", "--work", t.work, "release", "--snapshot", t.st["mine"])

    if "今の側を待つ" not in t.st["done"]:                          # 信頼の答えは、待つ前なら流し直すたびに、まだの役割だけ聞き直す
        t.step("前の確かめ", check)
        print("== 段：信頼の答え（まだの役割だけ）", file=t.out)
        trust()
    for name, fn in (("今の側を待つ", wait_research), ("差を戻して取る", take),
                     ("役割を起こす", start), ("確かめを待つ", wait_done), ("役割を止める", stop), ("保全", keep),
                     ("手放す", release)):
        t.step(name, fn)


def main(argv: list[str] | None = None, run: Callable[..., Any] = subprocess.run, out=sys.stdout,
         ask: Callable[[str], str] = tty_ask, now: Callable[[], _dt.datetime] = lambda: _dt.datetime.now(_dt.timezone.utc),
         wait: Callable[[float], None] = time.sleep, proc: str = "/proc", kill: Callable[[int, int], None] = os.kill,
         fg: Callable[[list[str], str], int] = lambda argv, cwd: subprocess.run(argv, cwd=cwd).returncode,
         environ: dict[str, str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="through.py")
    ap.add_argument("--work", default=os.path.join(os.path.expanduser("~"), "work"))
    ap.add_argument("--tmux-socket")
    sub = ap.add_subparsers(dest="side", required=True)
    s1 = sub.add_parser("research")
    s1.add_argument("--form", choices=("alpha", "beta"), required=True)
    sub.add_parser("backup")
    a = ap.parse_args(argv)
    env = os.environ if environ is None else environ
    try:
        if env.get("CLAUDECODE"):
            raise Stop("Claude の会話の中では流さない（人が貼る文の中でだけ。技術の強制ではない）")
        work = os.path.abspath(a.work)
        t = Through(work, a.side, run, out, ask, now, wait, proc, kill, fg, a.tmux_socket)
        if a.side == "research":
            research(t, a.form)
        else:
            claude = os.path.join(os.path.expanduser("~"), ".local", "bin", "claude")
            backup(t, claude)
        print(f"=== THROUGH DONE：{a.side} ===", file=out)
        return 0
    except (Stop, role.Stop) as e:
        print(f"=== THROUGH STOP：{e} ===", file=out)
        print("== 流し直し：同じ文をもう 1 回（済んだ段は飛ばす）。手放した後・相手が取る前に元へ戻すなら、"
              "この環境で envmark.py release --cancel", file=out)
        return 1


if __name__ == "__main__":
    sys.exit(main())
