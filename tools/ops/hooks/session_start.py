#!/usr/bin/env python3
"""会話の始め・/clear の後・圧縮の後に、正本の一覧を文脈に足す SessionStart の hook（ユーザーの判断その 40 の 1 の (c)、
F の harness #65）。規約・研究の目的・いまのタスク・未解決の事項・承認の事項・安全の制約を、圧縮や会話の記憶に頼らず、
正本から読み直させる。何も読まず・書かず、決まった文を出すだけ（10,000 字の上限より十分に短い）。
入力が読めない時も、同じ文を出す（足すのは文脈だけで、止める物ではない）。
"""

from __future__ import annotations

import json
import sys

TEXT = """【正本から立ち上がる（基盤の hook。会話の始め・/clear・圧縮の後に毎回出す）】
この会話は、始まったか、空になったか、要約で置き換わった。会話の中だけで言われた指示・約束は残っていない前提で、仕事の前に次の正本を読む。
1. 研究のリポジトリの運用の規約 docs/operations.md：2 節の先頭の表の自分の役割の行（使命・成果・権限・してはならないこと）、6.1a 節（事故の扱い）、7 節（試験用のホストと研究のホストの守り）。
2. 自分の役割の記憶：自動の記憶の索引 MEMORY.md から、自分の役割の行と、それが指す記憶のファイル。
3. 自分のキュー：gh api "repos/<owner>/<repo>/issues?labels=owner:<役割>&state=open"（PR も出る。gh issue list は PR を出さない）と、needs:<役割> の物。
4. 未解決の指摘・承認の事項・合否の基準は、Issue・PR の本文とコメントにある（会話の中ではない）。承認は Issue のコメントの文（SHA-256・head を名指す物）だけを数える。
5. 大きい出力は、前もって絞って読む（基盤の tools/ops/ghview.py：要る欄と前回の後のコメントだけ）。"""


def output() -> dict:
    return {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": TEXT}}


def main() -> int:
    try:
        json.load(sys.stdin)                     # 入力は読むだけで使わない（どの始まり方でも同じ文）
    except (ValueError, OSError):
        pass
    print(json.dumps(output(), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
