#!/usr/bin/env python3
"""利用枠の使用率とリセットの時刻を、Claude Code の出力から読む（#305、親 #303 の 6 節の 4）。

    python3 -I tools/ops/usage_now.py > <ファイル>        # plan.py --usage に渡す

小さい問いを 1 回だけ `claude -p --output-format stream-json` で流し、出力の `rate_limit_event` の数字だけを写す（遠隔の会話からも同じに
取れる）。**認証情報・利用者の設定ファイルは読まない。** 1 回分の小さい利用が掛かるので、見回りの時だけ流す。出ない枠は書かない（plan.py は
「不明」と読む）。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import engines  # noqa: E402

CMD, windows = engines.first().USAGE_ARGV, engines.first()._windows


def main(run=subprocess.run, out=sys.stdout, now=time.time) -> int:
    got: dict = {}
    try:
        with tempfile.TemporaryDirectory(prefix="arh-usage-") as d:       # 作業の場所の決まりの文・hook を読ませない
            got = engines.first().usage(engines.Source(run=run), d)
    except (OSError, engines.Trouble) as e:
        why = e if isinstance(e, OSError) else e.__cause__
        if why is not None or not isinstance(e, engines.Unknown):      # 流せたが枠の行が無い時は、下で時刻だけを出す（終了 1）
            print(f"利用枠が読めない（{type(why or e).__name__}）", file=sys.stderr)
            return 1
    print(json.dumps({"at": now(), **got}), file=out)
    return 0 if got else 1


if __name__ == "__main__":
    sys.exit(main())
