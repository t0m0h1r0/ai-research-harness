#!/usr/bin/env python3
"""v0.3.1（ai-research-harness #1、B 7480854347・7481429272）：「いま書いてよい環境」の印。環境をまたぐ重複の起動・書き込みの防ぎ。

    python3 -I tools/ops/envmark.py init
    python3 -I tools/ops/envmark.py status
    python3 -I tools/ops/envmark.py claim --from <前の環境の名 | none | vanished> --old-stopped [--note <短い文>]
    python3 -I tools/ops/envmark.py claim --from <旧環境名> --old-stopped --lost-host --note <理由>
    python3 -I tools/ops/envmark.py confirm-compute --generation <新世代> --inventory <照合値>
    python3 -I tools/ops/envmark.py release --snapshot <写しの名> [--note <短い文>]
    python3 -I tools/ops/envmark.py release --cancel

環境の名：作業の場所の `.arh-env`（0600、`env-` と 8 桁の 16 進）。init が 1 回だけ作る（在れば作らない）。識別なので公開の場所に書かない。
印：保全と同じ非公開の置き先（preserve.DEST）の `active/writer.json`＝{環境の名・いつから・短い文}。印は `active/` の下だけに置き、
  保全の写し（`snapshots/`）には触れない。印に認証・内部の場所・会話の識別を書かない（短い文は 100 字まで、認証の形の門を通す）。
status（読むだけ）：「この環境が書いてよい」（終了 0）／「別の環境 <名>（いつから）」（2）／「印が無い」（3）／読めない（1）。
claim（切り替えの手順の 1 段。人が流す：道具が自分で取らない〔時間切れ・応答なしを理由にしない〕。前の環境の役割を止めた・定期の
  起動を無効にした事を人が確かめた印の引数 --old-stopped が要る〔無ければ止まる〕。印に世代の番号〔claim のたびに 1 増える〕）：印が `--from` と合う時だけ（印が無い時は `--from none`）、この環境の名に替える。書く前と書く直前に
  置き先が非公開である事を読み（保全と同じ門）、書く時は今の印の版（sha）を渡す（その間に替わっていれば GitHub が断る：2 つの環境が
  同時に取れない）。照合中は旧環境の手放し記録と照合値が必要。
  --lost-host は照合有効な旧環境の印が残り、旧機喪失を人が確認した場合だけ。計算保留を付ける。
  confirm-compute は喪失後の担当と世代・新しい台帳を再照合して保留を外す。計算は投入しない。
  印消失・未移行の場合の復旧と承認条件は experiments/codex-lab/HANDOVER.md を参照。
release（v0.5 の T1、#206 の 5 節。切り替えの手順の 1 段。人が貼る文の中で流す）：印がこの環境を指し、まだ手放していない時だけ、
  印に「手放した」＝{いつ・写しの名〔最後の保全の snapshots/<名>〕・短い文} を条件つきの置き換え（今の版の sha）で足す。世代は
  変えない。手放す前に、このホストで役割が動いていない事（橋・印の生きた役割・窓・作業の場所が合う claude の処理・そのほかの全ての
  claude の処理〔橋の子を含む〕。switch.py の段 1・2 と同じ読み）を見て、動いていれば止まる。手放した後は、どの環境も書いてよくない：この環境の role.py start も止まる。
  次の環境は今までどおり `claim --from <この環境の名> --old-stopped` で取る（手放した事は、新しい印に after_release として残る）。
  `release --cancel`：印がこの環境を指して手放している時だけ、手放しを消して、この環境が書いてよい形に戻す（ほかの環境が取った
  後は、印がこの環境を指さないので止まる）。同じ写しの名で release をもう 1 回流しても、何も変えない（流し直せる）。
status の終了の値：この環境が手放した＝4（ほかは上のまま）。
role.py の start は、印が別の環境なら・手放した印なら・読めなければ起こさない（印が無ければ注意の 1 行）。
"""

from __future__ import annotations

import argparse
import base64
import datetime as _dt
import json
import os
import re
import secrets
import subprocess
import sys
from typing import Any, Callable

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from preserve import DEST, Stop, gate_bytes, visibility  # noqa: E402

from role import ENV_FILE, MARK, NAME, SNAP_NAME, env_name, read_mark, released, writer_state  # noqa: E402  （role.py は 1 つのファイルで動く）
import role  # noqa: E402

assert role.MARK_DEST == DEST, "印の置き先は保全と同じ非公開のリポジトリ"


def put_mark(run: Callable[..., Any], body_d: dict[str, Any], sha: str | None, message: str) -> None:
    body = json.dumps(body_d, ensure_ascii=False).encode("utf-8")
    if gate_bytes([(MARK, body)]):
        raise Stop("印の文が認証の形の門に当たった")
    visibility(run)                                               # 書く直前にもう一度
    args = ["gh", "api", "-X", "PUT", f"repos/{DEST}/contents/{MARK}", "-f", f"message={message}",
            "-f", "content=" + base64.b64encode(body).decode("ascii")] + (["-f", f"sha={sha}"] if sha else [])
    p = run(args, capture_output=True, text=True, timeout=60)
    if p.returncode != 0:
        raise Stop(f"印を書けない（gh の終了 {p.returncode}。その間に印が替わったか、権限）")


def inventory_digest(work, mark, expected=None, *, not_before=0):
    import handover
    try:
        return handover.reconcile(work,mark["gen"],expected,not_before=not_before)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError, subprocess.SubprocessError) as e:
        raise Stop("引き継ぎ記録が不一致・未確定・取得不能。印を替えない") from e


def lost_confirmation(previous, generation):
    """Operator acknowledgement, not proof of identity or decommissioning."""
    if not sys.stdin.isatty():
        return False
    phrase = f"{previous}/{generation}"
    try:
        return input(f"旧環境を隔離済み、照合を省略し計算保留。確認のため {phrase} を入力：") == phrase
    except EOFError:
        return False


def confirm_compute(work, me, args, run, out):
    mark, sha = read_mark(run)
    if (not mark or mark["env"] != me or released(mark) or mark.get("gen") != args.generation
            or not mark.get("lost_host") or not re.fullmatch(r"[0-9a-f]{64}", args.inventory)):
        raise Stop("喪失後の担当・世代・照合値を確認できない")
    if "compute_hold" not in mark:
        if mark.get("checked_inventory") == args.inventory:
            return 0
        raise Stop("計算保留が無い")
    since = mark["compute_hold"]
    if type(since) is not int or since <= 0:
        raise Stop("計算保留の記録が不正")
    inventory_digest(work, mark, args.inventory, not_before=since)
    updated = dict(mark, checked_inventory=args.inventory)
    del updated["compute_hold"]
    put_mark(run, updated, sha, f"印：{me} の計算台帳を照合")
    print("== 台帳・実行中の計算の照合を記録。投入は行っていない", file=out)
    return 0


def release(work: str, me: str, a: argparse.Namespace, run: Callable[..., Any], out, now: Callable[[], _dt.datetime],
            proc: str, tmux_socket: str | None) -> int:
    visibility(run)                                               # 書く前：置き先が非公開か
    try:
        mark, sha = read_mark(run)
    except role.Vanished as v:
        raise Stop(f"{v}（手放す物が無い）") from None
    if mark is None or mark["env"] != me:
        raise Stop(f"印がこの環境 {me} を指していない（{mark['env'] if mark else '印が無い'}）：手放せない・取り消せない")
    if "compute_hold" in mark:
        raise Stop("喪失後の計算台帳の照合が済むまで手放せない")
    r = released(mark)
    if a.cancel:
        if not r:
            print(f"== この環境 {me} は手放していない（替えない）", file=out)
            return 0
        body = {k: v for k, v in mark.items() if k != "released"}
        put_mark(run, body, sha, f"印：{me} の手放しを取り消した")
        print(f"== 手放しを取り消した：この環境 {me} が書いてよい（世代 {mark.get('gen', '―')}。写し {r['snapshot']} の後）",
              file=out)
        return 0
    if r:
        if r["snapshot"] == a.snapshot:
            print(f"== この環境 {me} は既に手放した（{r['at']}、写し {r['snapshot']}。替えない）", file=out)
            return 0
        raise Stop(f"既に手放した（写し {r['snapshot']}）。違う写しで手放し直すなら、先に release --cancel")
    found, broken = role.busy(work, role.Tmux(run, tmux_socket), role.procs(proc, include_codex=os.path.lexists(os.path.join(work, ".arh-engine"))))
    if found or broken:
        raise Stop("このホストで役割が動いている・印を読めない（" +
                   "・".join(found + [f"読めない印 {'・'.join(broken)}"] * bool(broken)) + "）：手放さない")
    body = dict(mark)
    body["released"] = {"at": now().strftime("%Y-%m-%dT%H:%M:%SZ"), "snapshot": a.snapshot, "note": a.note}
    if os.path.lexists(os.path.join(work, ".arh-handover.json")) or mark.get("reconcile"):
        body["released"]["inventory"] = inventory_digest(work,mark)
        body["reconcile"] = True
    put_mark(run, body, sha, f"印：{me} が手放した")
    print(f"== 印を手放した：{me}（世代 {mark.get('gen', '―')}、写し {a.snapshot}）。この環境の role.py start は止まる。"
          f"次の環境が claim --from {me} --old-stopped で取る", file=out)
    return 0


def main(argv: list[str] | None = None, run: Callable[..., Any] = subprocess.run, out=sys.stdout,
         now: Callable[[], _dt.datetime] = lambda: _dt.datetime.now(_dt.timezone.utc), proc: str = "/proc") -> int:
    ap = argparse.ArgumentParser(prog="envmark.py")
    ap.add_argument("--work", default=os.path.join(os.path.expanduser("~"), "work"))
    ap.add_argument("--tmux-socket")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    sub.add_parser("status")
    s3 = sub.add_parser("claim", allow_abbrev=False)
    s3.add_argument("--from", dest="frm", required=True)
    s3.add_argument("--note", default="")
    s3.add_argument("--lost-host", action="store_true",
                    help="旧環境を喪失し隔離済みの場合のみ。対話確認し、計算は保留")
    confirmation = sub.add_parser("confirm-compute")
    confirmation.add_argument("--generation", type=int, required=True)
    confirmation.add_argument("--inventory", required=True)
    s3.add_argument("--old-stopped", action="store_true",
                    help="前の環境の役割を止め、定期の起動を無効にした事を、人が確かめた（無ければ止まる）")
    s4 = sub.add_parser("release")
    g4 = s4.add_mutually_exclusive_group(required=True)
    g4.add_argument("--snapshot")
    g4.add_argument("--cancel", action="store_true")
    s4.add_argument("--note", default="")
    a = ap.parse_args(argv)
    work = os.path.abspath(a.work)
    try:
        if a.cmd == "init":
            name = env_name(work)
            if name:
                print(f"== この環境の名は既に在る：{name}", file=out)
                return 0
            name = "env-" + secrets.token_hex(4)
            fd = os.open(os.path.join(work, ENV_FILE), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(name + "\n")
            print(f"== この環境の名を作った：{name}", file=out)
            return 0
        if a.cmd == "status":
            state, text = writer_state(work, run)
            print(f"== {text}（この環境：{env_name(work) or '名なし'}）", file=out)
            return {"this": 0, "other": 2, "none": 3, "released": 4}[state]
        me = env_name(work)
        if me is None:
            raise Stop("この環境の名が無い（先に init）")
        if a.cmd == "confirm-compute":
            return confirm_compute(work, me, a, run, out)
        if len(a.note) > 100:
            raise Stop("--note は 100 字まで")
        if a.cmd == "release":
            if a.snapshot is not None and not SNAP_NAME.fullmatch(a.snapshot):
                raise Stop("--snapshot は保全の写しの名（YYYYMMDDTHHMMSSZ）")
            import writer_guard
            from contextlib import ExitStack
            with ExitStack() as stack:
                try:
                    stack.enter_context(writer_guard.exclusive(work))
                except (writer_guard.Denied, OSError) as e:
                    raise Stop(f"書き込み中またはロック取得失敗：{e}") from e
                return release(work, me, a, run, out, now, proc, a.tmux_socket)
        if not (a.frm in ("none", "vanished") or NAME.fullmatch(a.frm)):
            raise Stop("--from は前の環境の名（env-…）か none（初めて）か vanished（消えた印を戻す）")
        if not a.old_stopped:
            raise Stop("--old-stopped が要る（前の環境の役割を止め・定期の起動を無効にした事を、人が確かめてから）")
        visibility(run)                                           # 書く前：置き先が非公開か
        try:
            mark, sha = read_mark(run)
            have = mark["env"] if mark else "none"
        except role.Vanished as v:                                # その 74 の A：消えた印は --from vanished でだけ戻す
            mark, sha, have = v.last, None, "vanished"
            print(f"== {v}", file=out)
        if have == me:
            if released(mark):                                    # 手放した自分の印を claim で戻さない（戻すのは release --cancel）
                raise Stop(f"この環境 {me} は印を手放している：戻すなら release --cancel（claim では戻さない）")
            print(f"== この環境 {me} が既に書いてよい（替えない）", file=out)
            return 0
        if have != a.frm:                                         # 取り合いに負けた時も、取り直さずに止まる（その 74 の A）
            raise Stop(f"印は {have}（--from {a.frm} と合わない）。status で今の印を確かめる")
        gen = (mark.get("gen") if mark and isinstance(mark.get("gen"), int) else 0) + 1
        body_d = {"env": me, "gen": gen, "since": now().strftime("%Y-%m-%dT%H:%M:%SZ"), "note": a.note}
        if released(mark):
            body_d["after_release"] = released(mark)              # 前の環境が手放した後に取った事を残す
        receipt = released(mark) or {}
        if a.lost_host:
            if (not mark or not NAME.fullmatch(have) or type(mark.get("gen")) is not int
                    or mark["gen"] <= 0 or not a.note.strip() or not mark.get("reconcile")
                    or not lost_confirmation(have, mark["gen"])):
                raise Stop("旧環境喪失の明示確認・記録が無い")
            body_d.update(lost_host=dict(env=have, generation=mark["gen"], inventory_skipped=True),
                          reconcile=True, compute_hold=int(now().timestamp())+1)
            print("== 旧環境喪失の申告。照合を省略、N の台帳確認まで再投入禁止", file=out)
        elif mark and "compute_hold" in mark:
            raise Stop("喪失後の計算台帳の照合が済んでいない")
        elif (os.path.lexists(os.path.join(work, ".arh-handover.json")) or
                (mark and mark.get("reconcile")) or "inventory" in receipt):
            if have == "vanished" and mark is None:
                raise Stop("前の印の照合情報が読めない")
            if mark is not None:
                if not receipt.get("inventory"):
                    raise Stop("引き継ぎ記録付きの手放しが必要")
                inventory_digest(work,mark,receipt["inventory"])
            body_d["reconcile"] = True
        put_mark(run, body_d, sha, f"印：{a.frm} → {me}")
        print(f"== 印を替えた：{a.frm} → {me}（世代 {gen}{'。前の環境が手放した後' if released(mark) else ''}）", file=out)
        print("== 前の環境を止めた事は、人の申告（--old-stopped）で確かめた。技術の強制ではない（既知の制約）", file=out)
        return 0
    except (Stop, role.Stop) as e:
        print(f"=== ENVMARK STOP：{e} ===", file=out)
        return 1


if __name__ == "__main__":
    sys.exit(main())
