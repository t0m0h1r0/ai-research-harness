#!/usr/bin/env python3
"""v0.3.1（ai-research-harness #1、B 7480854347・7481429272）：「いま書いてよい環境」の印。環境をまたぐ重複の起動・書き込みの防ぎ。

    python3 -I tools/ops/envmark.py init
    python3 -I tools/ops/envmark.py status
    python3 -I tools/ops/envmark.py claim --from <前の環境の名 | none | vanished> --old-stopped [--note <短い文>]

環境の名：作業の場所の `.arh-env`（0600、`env-` と 8 桁の 16 進）。init が 1 回だけ作る（在れば作らない）。識別なので公開の場所に書かない。
印：保全と同じ非公開の置き先（preserve.DEST）の `active/writer.json`＝{環境の名・いつから・短い文}。印は `active/` の下だけに置き、
  保全の写し（`snapshots/`）には触れない。印に認証・内部の場所・会話の識別を書かない（短い文は 100 字まで、認証の形の門を通す）。
status（読むだけ）：「この環境が書いてよい」（終了 0）／「別の環境 <名>（いつから）」（2）／「印が無い」（3）／読めない（1）。
claim（切り替えの手順の 1 段。人が流す：道具が自分で取らない〔時間切れ・応答なしを理由にしない〕。前の環境の役割を止めた・定期の
  起動を無効にした事を人が確かめた印の引数 --old-stopped が要る〔無ければ止まる〕。印に世代の番号〔claim のたびに 1 増える〕）：印が `--from` と合う時だけ（印が無い時は `--from none`）、この環境の名に替える。書く前と書く直前に
  置き先が非公開である事を読み（保全と同じ門）、書く時は今の印の版（sha）を渡す（その間に替わっていれば GitHub が断る：2 つの環境が
  同時に取れない）。古い環境が失われた時も、status が出す前の環境の名で `claim --from <その名>` すれば取れる（止めを外す引数は無い）。
role.py の start は、印が別の環境なら・読めなければ起こさない（印が無ければ注意の 1 行）。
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

from role import ENV_FILE, MARK, NAME, env_name, read_mark, writer_state  # noqa: E402  （role.py は 1 つのファイルで動く）
import role  # noqa: E402

assert role.MARK_DEST == DEST, "印の置き先は保全と同じ非公開のリポジトリ"


def main(argv: list[str] | None = None, run: Callable[..., Any] = subprocess.run, out=sys.stdout,
         now: Callable[[], _dt.datetime] = lambda: _dt.datetime.now(_dt.timezone.utc)) -> int:
    ap = argparse.ArgumentParser(prog="envmark.py")
    ap.add_argument("--work", default=os.path.join(os.path.expanduser("~"), "work"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    sub.add_parser("status")
    s3 = sub.add_parser("claim")
    s3.add_argument("--from", dest="frm", required=True)
    s3.add_argument("--note", default="")
    s3.add_argument("--old-stopped", action="store_true",
                    help="前の環境の役割を止め、定期の起動を無効にした事を、人が確かめた（無ければ止まる）")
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
            return {"this": 0, "other": 2, "none": 3}[state]
        me = env_name(work)
        if me is None:
            raise Stop("この環境の名が無い（先に init）")
        if not (a.frm in ("none", "vanished") or NAME.fullmatch(a.frm)):
            raise Stop("--from は前の環境の名（env-…）か none（初めて）か vanished（消えた印を戻す）")
        if not a.old_stopped:
            raise Stop("--old-stopped が要る（前の環境の役割を止め・定期の起動を無効にした事を、人が確かめてから）")
        if len(a.note) > 100:
            raise Stop("--note は 100 字まで")
        visibility(run)                                           # 書く前：置き先が非公開か
        try:
            mark, sha = read_mark(run)
            have = mark["env"] if mark else "none"
        except role.Vanished as v:                                # その 74 の A：消えた印は --from vanished でだけ戻す
            mark, sha, have = v.last, None, "vanished"
            print(f"== {v}", file=out)
        if have == me:
            print(f"== この環境 {me} が既に書いてよい（替えない）", file=out)
            return 0
        if have != a.frm:                                         # 取り合いに負けた時も、取り直さずに止まる（その 74 の A）
            raise Stop(f"印は {have}（--from {a.frm} と合わない）。status で今の印を確かめる")
        gen = (mark.get("gen") if mark and isinstance(mark.get("gen"), int) else 0) + 1
        body = json.dumps({"env": me, "gen": gen, "since": now().strftime("%Y-%m-%dT%H:%M:%SZ"), "note": a.note},
                          ensure_ascii=False).encode("utf-8")
        if gate_bytes([(MARK, body)]):
            raise Stop("印の文が認証の形の門に当たった")
        visibility(run)                                           # 書く直前にもう一度
        args = ["gh", "api", "-X", "PUT", f"repos/{DEST}/contents/{MARK}", "-f", f"message=印：{a.frm} → {me}",
                "-f", "content=" + base64.b64encode(body).decode("ascii")] + (["-f", f"sha={sha}"] if sha else [])
        p = run(args, capture_output=True, text=True, timeout=60)
        if p.returncode != 0:
            raise Stop(f"印を書けない（gh の終了 {p.returncode}。その間に印が替わったか、権限）")
        print(f"== 印を替えた：{a.frm} → {me}（世代 {gen}）", file=out)
        print("== 前の環境を止めた事は、人の申告（--old-stopped）で確かめた。技術の強制ではない（既知の制約）", file=out)
        return 0
    except (Stop, role.Stop) as e:
        print(f"=== ENVMARK STOP：{e} ===", file=out)
        return 1


if __name__ == "__main__":
    sys.exit(main())
