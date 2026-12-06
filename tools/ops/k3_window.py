#!/usr/bin/env python3
"""K3 の影の回の比べ（F 7453092493 の確かめ、#81 7453247352 の案を F が採った）：判定を、区間の中で判定の間隔ごとに
再生し、役割ごとに「区間の中で一度でも仕事に入った項目」の和を出す。読み取りだけ（`gh api` の GET。本文・題名は取らない）。

    python3 tools/ops/k3_window.py --profile <profile.toml> [--local <local.toml>] [--step 5min] \
        [--since <時刻>] <始め>..<終わり> [<始め>..<終わり> ...]
    python3 tools/ops/k3_window.py --profile <profile.toml> --self-check

なぜ：影の回は「判定（回の時刻 1 点）」と「実際（前の回からの区間）」を比べていた。区間の中で開いて閉じた PR は、時刻 1 点の
写しに表れないので、判定が見落としたように数えた（第 6 回の c の「仕事 0」の多くがこの型）。本物の判定は timer で
`dispatch.interval` ごとに流れるので、同じ間隔で再生した和と比べる。

写しの作り方：キューのリポジトリごとに、いま開いている物と `--since`（既定は最初の区間の始めの日の 0 時 UTC）の後に更新された物を
候補にし、各項目の出来事（labeled・unlabeled・closed・merged・reopened）を時刻の順に、その時刻まで再生する。区間の始めより前に
閉じた物は、閉じた時に更新の時刻が変わるので、`--since` が区間の始め以前なら漏れない（`--since` が区間の始めより後なら止める）。
既知の答え（--self-check）：時刻を「いま」にした再生が、いまの開いている一覧とラベルまで一致すること。違えば終了 1。
限り：判定に渡すセッションの状態は「確かめていない」（sessions=None）で、仕事の一覧だけを使う（起こす・起こさないは見ない）。
更新の時刻は最後の出来事の時刻で代える（仕事の一覧には使われない）。ラベルの名を後から変えた物は、出来事の名のまま数える。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
from arh import config, queue  # noqa: E402

FMT = "%Y-%m-%dT%H:%M:%SZ"
ISSUE_JQ = ".[] | {number, created_at, pr: (.pull_request != null), labels: [.labels[].name]}"
EVENT_JQ = ".[] | {event, created_at, label: (.label.name // null)}"


class Stop(Exception):
    pass


def ts(s: str) -> datetime:
    try:
        return datetime.strptime(s, FMT).replace(tzinfo=timezone.utc)
    except ValueError:
        raise Stop(f"時刻の形が違う（{FMT}）：{s}") from None


def gh_lines(path: str, jq: str, run: Callable[..., Any] = subprocess.run) -> list[dict]:
    """1 行に 1 つの JSON（--jq で要る欄だけ）。失敗は Stop（部分の結果を使わない）。"""
    p = run(["gh", "api", "--paginate", path, "--jq", jq], capture_output=True, text=True, timeout=300)
    if p.returncode != 0:
        raise Stop(f"読めない：{path}（終了 {p.returncode}）")
    try:
        return [json.loads(line) for line in p.stdout.splitlines() if line.strip()]
    except ValueError:
        raise Stop(f"読めない応答：{path}") from None


def replay(created_at: str, events: list[dict], t: str) -> tuple[bool, frozenset[str], str] | None:
    """時刻 t の (開いているか, ラベル, 最後の出来事の時刻)。t より後に作られた物は None。events は時刻の順に並べ直す。"""
    if created_at > t:
        return None
    labels: set[str] = set()
    is_open, last = True, created_at
    for e in sorted(events, key=lambda e: e["created_at"]):
        if e["created_at"] > t:
            break
        ev = e.get("event")
        if ev == "labeled" and e.get("label"):
            labels.add(e["label"])
        elif ev == "unlabeled" and e.get("label"):
            labels.discard(e["label"])
        elif ev in ("closed", "merged"):
            is_open = False
        elif ev == "reopened":
            is_open = True
        last = e["created_at"]
    return is_open, frozenset(labels), last


def fetch(cfg: dict, since: str, run: Callable[..., Any] = subprocess.run) -> dict[str, dict]:
    """キューのリポジトリのキー → {"open": {番号: ラベル}, "rows": [(項目, 出来事)]}。"""
    keys = sorted({q["repo"] for r in cfg["roles"].values() for q in r.get("queue", [])})
    out = {}
    for key in keys:
        slug = queue.owner_repo(cfg["repositories"][key]["url"])
        live = gh_lines(f"repos/{slug}/issues?state=open&per_page=100", ISSUE_JQ, run)
        cand = {d["number"]: d for d in live}
        for d in gh_lines(f"repos/{slug}/issues?state=all&since={since}&per_page=100", ISSUE_JQ, run):
            cand.setdefault(d["number"], d)
        rows = [(d, gh_lines(f"repos/{slug}/issues/{n}/events?per_page=100", EVENT_JQ, run)) for n, d in sorted(cand.items())]
        out[key] = {"open": {d["number"]: sorted(d["labels"]) for d in live}, "rows": rows}
    return out


def reads_at(data: dict[str, dict], t: str) -> dict[str, queue.RepoRead]:
    reads = {}
    for key, v in data.items():
        items = []
        for d, evs in v["rows"]:
            st = replay(d["created_at"], evs, t)
            if st and st[0]:
                items.append(queue.Item(key, d["number"], "pr" if d["pr"] else "issue", st[1], st[2]))
        reads[key] = queue.RepoRead(True, items)
    return reads


def window(cfg: dict, data: dict[str, dict], start: str, end: str, step: timedelta) -> dict:
    """[start, end] を step ごとに（両端を含む）判定し、役割ごとの仕事の和と、終わりの時刻 1 点の仕事を出す。"""
    t, stop_t = ts(start), ts(end)
    if stop_t < t:
        raise Stop(f"区間の終わりが始めより前：{start}..{end}")
    union: dict[str, set[str]] = {r: set() for r in cfg["roles"]}
    point: dict[str, list[str]] = {}
    n = 0
    while True:
        doc = queue.judge(cfg, reads_at(data, t.strftime(FMT)), None)
        for r in doc["roles"]:
            names = [("r" if w["repo"] == "research" else w["repo"][0]) + str(w["number"]) for w in r["work"]]
            union[r["role"]].update(names)
            if t == stop_t:
                point[r["role"]] = names
        n += 1
        if t == stop_t:
            break
        t = min(t + step, stop_t)
    key = lambda x: (x[0], int(x[1:]))  # noqa: E731
    return {"区間": [start, end], "回": n, "和": {r: sorted(v, key=key) for r, v in sorted(union.items())},
            "終わりの時刻の仕事": dict(sorted(point.items()))}


def self_check(data: dict[str, dict], now: str) -> list[str]:
    """既知の答え：時刻 now の再生が、いまの開いている一覧（ラベルまで）と同じか。違いの文の一覧（空なら一致）。"""
    bad = []
    for key, v in data.items():
        rep = {d["number"]: sorted(st[1]) for d, evs in v["rows"] if (st := replay(d["created_at"], evs, now)) and st[0]}
        for n in sorted(set(rep) | set(v["open"])):
            if rep.get(n) != v["open"].get(n):
                bad.append(f"{key}#{n}：再生 {rep.get(n)}、いま {v['open'].get(n)}")
    return bad


def main(argv: list[str] | None = None, run: Callable[..., Any] = subprocess.run,
         now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--profile", required=True)
    ap.add_argument("--local")
    ap.add_argument("--step", help="再生の間隔（既定は設定の dispatch.interval）")
    ap.add_argument("--since", help="候補に入れる更新の時刻の下限（既定は最初の区間の始めの日の 0 時 UTC）")
    ap.add_argument("--self-check", action="store_true")
    ap.add_argument("windows", nargs="*", help="<始め>..<終わり>（UTC、例 2026-12-06T04:17:00Z..2026-12-06T06:18:00Z）")
    a = ap.parse_args(argv)
    try:
        cfg = config.load(a.profile, a.local)
        step = timedelta(seconds=queue._duration(a.step or cfg.get("dispatch", {}).get("interval", "5min")))
        if step.total_seconds() <= 0:
            raise Stop("--step は正の長さ")
        if a.self_check:
            if a.windows:
                raise Stop("--self-check と区間は一緒に使わない")
            t = now().strftime(FMT)
            data = fetch(cfg, t[:10] + "T00:00:00Z", run)
            bad = self_check(data, t)
            print(json.dumps({"既知の答え": "一致" if not bad else "不一致", "時刻": t,
                              "件数": {k: len(v["open"]) for k, v in data.items()}, "違い": bad}, ensure_ascii=False))
            return 0 if not bad else 1
        if not a.windows:
            raise Stop("区間が無い")
        wins = []
        for w in a.windows:
            if w.count("..") != 1:
                raise Stop(f"区間の形が違う（<始め>..<終わり>）：{w}")
            s, e = w.split("..")
            ts(s), ts(e)
            wins.append((s, e))
        since = a.since or min(s for s, _ in wins)[:10] + "T00:00:00Z"
        ts(since)
        if since > min(s for s, _ in wins):
            raise Stop("--since が区間の始めより後（区間の中で閉じた物を漏らす）")
        data = fetch(cfg, since, run)
        for s, e in wins:
            print(json.dumps(window(cfg, data, s, e, step), ensure_ascii=False))
        return 0
    except (Stop, config.ConfigError) as ex:
        print(f"=== K3 WINDOW STOP：{ex} ===", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
