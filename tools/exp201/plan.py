#!/usr/bin/env python3
"""#201 の段の本の組（研究のホストで G が流す。読むのは G だけ）。

    python3 -I tools/exp201/plan.py make --stage 1 --out <G の私的な場所>
    python3 -I tools/exp201/plan.py show --out <G の私的な場所> --stage 1

make：腕 × 課題 × 回の本に、乱数の名（r と 8 桁の 16 進。腕の名を含めない）を付け、流す順を乱数で入れ替える（E の v201-1.0 の 1 節・
  E 7495263517 の 1）。乱数の種・対応表（本の名 → 腕・課題・回）は <out>/stage<n>.json（0600、場所 0700）にだけ置く。
  #201 に載せてよい物（流す順・本の名・課題）と、対応表の SHA-256（約束：後で E に渡す時に照らす）を出す。腕は出さない。
  既に在れば作り直さない（結果を見てから組み直さない）。
show：載せてよい物だけを、もう 1 回出す。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import secrets
import sys

STAGES = {1: {"arms": ("A", "B"), "tasks": ("S1", "S2", "L1"), "reps": 2},
          2: {"arms": ("B", "C"), "tasks": None, "reps": 2},     # 第 2 段の課題は B が第 1 段の後に出す
          # 第 3 段（#65 の施策の比べ。E 7930430631・G 7930464654）：P 今の運用／V (8)／V7 (8)+(7)／V6 (8)+(6)
          3: {"arms": ("P", "V", "V7", "V6"), "tasks": None, "reps": 2}}


class Stop(Exception):
    pass


def make(stage: int, tasks: tuple[str, ...], seed: int, skip: frozenset[tuple[str, str]] = frozenset()) -> dict:
    cfg = STAGES[stage]
    rng = random.Random(seed)
    runs, used = [], set()
    for arm in cfg["arms"]:
        for task in tasks:
            if (task, arm) in skip:
                continue
            for rep in range(1, cfg["reps"] + 1):
                while True:
                    name = "r%08x" % rng.getrandbits(32)
                    if name not in used:
                        used.add(name)
                        break
                runs.append({"name": name, "arm": arm, "task": task, "rep": rep})
    rng.shuffle(runs)
    for i, r in enumerate(runs, 1):
        r["order"] = i
    return {"stage": stage, "seed": seed, "runs": runs}


def public(plan: dict) -> list[str]:
    return [f"| {r['order']} | {r['name']} | {r['task']} |" for r in plan["runs"]]


def main(argv: list[str] | None = None, out=sys.stdout, seed_source=lambda: secrets.randbits(64)) -> int:
    ap = argparse.ArgumentParser(prog="plan.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for c in ("make", "show"):
        s = sub.add_parser(c)
        s.add_argument("--stage", type=int, choices=sorted(STAGES), required=True)
        s.add_argument("--out", required=True)
        if c == "make":
            s.add_argument("--tasks", help="第 2 段・第 3 段の課題（B が出した名を , で）")
            s.add_argument("--skip", action="append", default=[], metavar="課題:腕", help="流さない組（例 c1:V。E 7942395704）")
    a = ap.parse_args(argv)
    path = os.path.join(a.out, f"stage{a.stage}.json")
    try:
        if a.cmd == "make":
            tasks = STAGES[a.stage]["tasks"] or tuple(x for x in (a.tasks or "").split(",") if x)
            if not tasks:
                raise Stop("この段の課題が無い（--tasks で B の出した名を）")
            skip = frozenset(tuple(x.split(":", 1)) for x in a.skip)
            bad = [x for x in a.skip if tuple(x.split(":", 1)) not in {(t, m) for t in tasks for m in STAGES[a.stage]["arms"]}]
            if bad:
                raise Stop("--skip の組が無い：" + "・".join(bad))
            if os.path.lexists(path):
                raise Stop(f"既に在る（{path}）：作り直さない（結果を見てから組み直さない）")
            os.makedirs(a.out, mode=0o700, exist_ok=True)
            os.chmod(a.out, 0o700)
            plan = make(a.stage, tasks, seed_source(), skip)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(plan, f, ensure_ascii=False, indent=2)
        with open(path, encoding="utf-8") as f:
            plan = json.load(f)
        with open(path, "rb") as f:
            digest = hashlib.sha256(f.read()).hexdigest()
        print(f"第 {a.stage} 段の本（{len(plan['runs'])} 本）。流す順・本の名・課題（腕は伏せる）", file=out)
        print("| 順 | 本の名 | 課題 |", file=out)
        print("| --- | --- | --- |", file=out)
        for ln in public(plan):
            print(ln, file=out)
        print(f"対応表（乱数の種を含む）の SHA-256：{digest}（E が採点の表を確定し、その SHA-256 を #201 に書いた後に、"
              "G が対応表を渡す。E はこの値と照らす）", file=out)
        return 0
    except (Stop, OSError, ValueError) as e:
        print(f"=== PLAN STOP：{e} ===", file=out)
        return 1


if __name__ == "__main__":
    sys.exit(main())
