"""段の進みの印（#54：M5 の強制終了の試験が、段の開始を待ってから止められるように）。

環境の変数 ARH_PROGRESS_FILE が指定されたときだけ、そのファイルに「<時刻> <段> <出来事>」の 1 行を足して fsync する。
書けなくても、展開・管理者の段の結果には響かせない（印は観測のための物）。指定が無ければ何もしない。
dry-run では呼ばない（呼ぶ側が確かめる）。通常のファイルだけに書き、FIFO などで止まらない（O_NONBLOCK で開いて
fstat で確かめる）。最後の要素のリンクはたどらない。**指定する場所は、root だけが書ける場所にする**（途中の
ディレクトリをほかの利用者が書けると、名前を付け替えられる。C の判定 PR #96 の軽微 2）。
"""

from __future__ import annotations

import os
import stat
import time

ENV = "ARH_PROGRESS_FILE"


def mark(stage: str, event: str) -> None:
    path = os.environ.get(ENV)
    if not path:
        return
    try:
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):     # FIFO・装置などには書かない（C の軽微 1）
                return
            os.write(fd, f"{time.time():.3f} {stage} {event}\n".encode())
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass
