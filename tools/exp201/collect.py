#!/usr/bin/env python3
"""#201：試験用の LXC から取った回収の物（runner.py pack の tar.gz を base64 にした物）を、研究のホストで開く（G だけ）。

    python3 -I tools/exp201/collect.py <base64 のファイル> --sha <pack が出した SHA-256> --into <新しい場所>

信頼しない入力として扱う（C の #219 の 6）：base64 の大きさの上限・SHA-256 の照らし・メンバーの数と展開の総量の上限・
リンク（記号・硬い）と通常でない物と絶対パス・`..` を 1 つでも含めば何も開かない。開くのは、新しく作る 0700 の場所だけ
（在れば止まる）。tarfile の filter="data" も重ねる。中身は文として読むだけ（流さない）。
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import os
import sys
import tarfile

MAX_B64 = 300 * 1024 * 1024
MAX_MEMBERS = 20000
MAX_TOTAL = 500 * 1024 * 1024


class Stop(Exception):
    pass


def open_safely(raw: bytes, into: str) -> int:
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as t:
        members = t.getmembers()
        if len(members) > MAX_MEMBERS:
            raise Stop(f"メンバーが多すぎる（{len(members)}）")
        total = 0
        for m in members:
            parts = m.name.split("/")
            if m.name.startswith("/") or ".." in parts or not (m.isfile() or m.isdir()):
                raise Stop(f"開かない物が在る（{m.name[:80]}：リンク・通常でない物・絶対パス・..）")
            total += m.size
            if total > MAX_TOTAL:
                raise Stop("展開の総量が上限を超える")
        os.makedirs(into, mode=0o700)
        os.chmod(into, 0o700)
        t.extractall(into, filter="data")
    return len(members)


def main(argv: list[str] | None = None, out=sys.stdout) -> int:
    ap = argparse.ArgumentParser(prog="collect.py")
    ap.add_argument("b64")
    ap.add_argument("--sha", required=True)
    ap.add_argument("--into", required=True)
    a = ap.parse_args(argv)
    try:
        if os.path.lexists(a.into):
            raise Stop(f"開く場所が既に在る（{a.into}）")
        if os.path.getsize(a.b64) > MAX_B64:
            raise Stop("base64 が大きすぎる")
        with open(a.b64, "rb") as f:
            raw = base64.b64decode(f.read(), validate=False)
        got = hashlib.sha256(raw).hexdigest()
        if got != a.sha:
            raise Stop(f"SHA-256 が合わない（{got}）：開かない。試験用のホストの物は消さない（clean は流さない）")
        n = open_safely(raw, a.into)
        print(f"== 開いた：{n} 個（SHA-256 {got} が合った）。次は漏えいの検査、その後に試験用のホストで clean --sha {got}",
              file=out)
        return 0
    except (Stop, OSError, ValueError, tarfile.TarError) as e:
        print(f"=== COLLECT STOP：{e} ===", file=out)
        return 1


if __name__ == "__main__":
    sys.exit(main())
