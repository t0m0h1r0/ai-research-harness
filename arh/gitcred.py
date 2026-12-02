"""git の資格情報の手伝い `arh git-credential`（#128 の案 A その 2）。

- git が `credential.helper` として呼ぶ。標準の入力の `key=value` の行を読み、**`get` の時だけ**、次の全てを満たす時に限り
  `username=x-access-token` と `password=<GH_TOKEN>` を返す：`protocol=https`、`host=github.com`、`path` が環境の
  `ARH_GIT_CRED_PATHS`（空白で区切った `owner/repo` か `owner/repo.git`）のどれか（`credential.useHttpPath=true` が要る：C）。
- トークンは環境の `GH_TOKEN`（systemd が root の所有の `<config>/secrets` から渡す。この道具はファイルを読まない）。
- `store`・`erase` と、条件に合わない `get` には何も返さない（終了 0。git はほかの手段に移る）。出力のほかには何も書かない。
- 1 つの値の鍵（`protocol`・`host`・`path` など）が 2 回来たら答えない。配列の鍵（名が `[]` で終わる物：`capability[]`・
  `wwwauth[]`）は、git の約束で複数の行が正しい形なので、読み飛ばす（git 2.46 以後の入力。#128 の S2c）。
"""

from __future__ import annotations

import os
import sys

MAX_INPUT = 64 * 1024


def answer(action: str, text: str, env: dict) -> str:
    if action != "get":
        return ""
    kv: dict[str, str] = {}
    for line in text.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            if k.endswith("[]"):         # 配列の鍵（capability[]・wwwauth[] など）は、git の約束で複数の行が正しい形。
                continue                 # 使わないので読み飛ばす（git 2.46 以後は capability[] を 2 行送る：#128 の S2c）
            if k in kv:                  # 1 つの値の鍵が 2 回来たら答えない（どちらを信じるかを決めない：E の軽微）
                return ""
            kv[k] = v
    allowed = set()
    for p in (env.get("ARH_GIT_CRED_PATHS") or "").split():
        p = p.strip("/")
        allowed |= {p, p[:-4] if p.endswith(".git") else p + ".git"}
    token = (env.get("GH_TOKEN") or "").strip()
    path = (kv.get("path") or "").strip("/")
    if kv.get("protocol") != "https" or kv.get("host") != "github.com" or not path or path not in allowed or not token:
        return ""
    if "\n" in token or "\r" in token:
        return ""
    return f"username=x-access-token\npassword={token}\n"


def main(argv: list[str]) -> int:
    action = argv[0] if argv else ""
    text = sys.stdin.read(MAX_INPUT)
    out = answer(action, text, dict(os.environ))
    if out:
        sys.stdout.write(out)
    return 0
