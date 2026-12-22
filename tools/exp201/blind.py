#!/usr/bin/env python3
"""#201 第 3 段：回収した本から、採点に渡す物（腕を伏せた答え）と、後で渡す数を分けて作る（研究のホストの G。GitHub も通信も使わない）。

    python3 -I tools/exp201/blind.py <collect.py が開いた本の場所> --name <本の名> --into <採点に渡す場所> --metrics <数の場所>

採点に渡す物（E 7930430631 の 5 節・E 7931490406）：<into>/<本の名>.md の 1 つだけ。
  - 1 行目「形：完結｜形が違う｜打ち切り｜失敗」。続けて、最後の答えの `## 判定`・`## 指摘`・`## 根拠` の節だけ（全ての腕の頼みの文が
    同じ 3 つの節を求める）。会話の途中・2 段目の始めの行・道具の呼び出し・手順の文は入れない。
  - 節がそろわない答えと、節の外の字が 200 を超える答えは「形が違う」とし、最後の答えの全文を渡す（採点者が「判定不能」かを決める。黙って捨てない）。
  - 節の外に在って省いた字の数と、腕を示しうる語の当たりは、G の画面にだけ出す（文は変えない：指摘を書き換えない）。
数（トークン・秒・道具の呼び出し・応答の数・止まり）は腕を示しうるので <metrics>/<本の名>.json に分け、採点の表が確定した後に渡す。
既に在る物は上書きしない。終了の値：0 作った／1 止まった。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from typing import Any

SECTIONS = ("判定", "指摘", "根拠")
HEAD = re.compile(r"^(#{1,2})[ \t]+(.+?)[ \t]*#*[ \t]*$")
FENCE = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})")
NAME = re.compile(r"r[0-9a-f]{8}")
ARM_WORDS = ("先に置", "照合", "answer1", "phase2", "段目", "登録簿", "relations", "citecheck", "引用の照らし", "claim/")
KEEP = ("exit", "capped", "weighted", "usage", "responses", "seconds", "tools_outside", "kind", "model")
OUTSIDE_MAX = 200                                           # 節の外の字の線（E 7942442103 の 1。結果の前に固定）
MAX_STREAM = 200 * 1024 * 1024


class Stop(Exception):
    pass


def read_stream(path: str) -> dict[str, Any]:
    """最後の答え・終わり方・道具の呼び出しの数。壊れた行は数える。"""
    if os.path.islink(path) or not os.path.isfile(path):
        raise Stop("stream.jsonl が無いか、リンク")
    if os.path.getsize(path) > MAX_STREAM:
        raise Stop("stream.jsonl が大きすぎる")
    last: dict[str, Any] | None = None
    texts: list[str] = []
    after: list[str] = []                                  # 最後の result の後に書かれた文（途中で止めた本）
    calls: set[str] = set()
    broken = 0
    with open(path, encoding="utf-8", errors="replace") as f:
        for ln in f:
            if not ln.strip():
                continue
            try:
                d = json.loads(ln)
            except ValueError:
                broken += 1
                continue
            if not isinstance(d, dict):
                broken += 1
                continue
            if d.get("type") == "result":
                last, after = d, []
            m = d.get("message")
            if d.get("type") == "assistant" and isinstance(m, dict) and isinstance(m.get("content"), list):
                for b in m["content"]:
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "text" and isinstance(b.get("text"), str):
                        texts.append(b["text"])
                        after.append(b["text"])
                    elif b.get("type") == "tool_use":
                        calls.add(str(b.get("id")))
    return {"last": last, "texts": texts, "after": after, "calls": len(calls), "broken": broken}


def sections(text: str) -> tuple[str | None, int]:
    """3 つの節（順は決めた順）と、省いた字の数。どれかが無い・2 つ在る・空なら None。コードの囲みの中の # は見出しと読まない。"""
    got: dict[str, list[str]] = {}
    cur: list[str] | None = None
    dropped, fence, twice = 0, None, False
    for ln in text.replace("\r\n", "\n").split("\n"):
        f = FENCE.match(ln)
        if fence is None and f:
            fence = f.group(1)
        elif fence is not None and f and f.group(1)[0] == fence[0] and len(f.group(1)) >= len(fence) and not ln[f.end():].strip():
            fence = None
            (cur.append(ln) if cur is not None else None)
            dropped += len(ln.strip()) if cur is None else 0
            continue
        h = HEAD.match(ln) if fence is None else None
        if h:
            name = h.group(2).strip("*： :")
            if name in SECTIONS and len(h.group(1)) == 2:
                twice = twice or name in got
                cur = got.setdefault(name, [])
                continue
            cur = None
        if cur is None:
            dropped += len(ln.strip())
        else:
            cur.append(ln)
    body = {k: "\n".join(v).strip() for k, v in got.items()}
    if twice or any(not body.get(k) for k in SECTIONS):
        return None, dropped
    return "\n\n".join(f"## {k}\n{body[k]}" for k in SECTIONS) + "\n", dropped


def build(place: str) -> tuple[str, dict[str, Any], list[str]]:
    """(採点に渡す文, 数, G にだけ見せる行)。"""
    st = read_stream(os.path.join(place, "out", "stream.jsonl"))
    rp = os.path.join(place, "out", "result.json")
    if os.path.islink(rp) or not os.path.isfile(rp):
        raise Stop("result.json が無いか、リンク")
    with open(rp, encoding="utf-8") as f:
        try:
            res = json.load(f)
        except ValueError as e:
            raise Stop("result.json が読めない") from e
    missing = [k for k in KEEP if k not in res]
    if missing:
        raise Stop("result.json に鍵が無い（前の版の本）：" + "・".join(missing))
    last = st["last"]
    answer = last.get("result") if last else None
    notes: list[str] = []
    if res["capped"]:
        shape, body = "打ち切り", "\n\n".join(st["after"]) or (answer if isinstance(answer, str) else "")
    elif not last or last.get("is_error") or res["exit"] != 0 or not isinstance(answer, str):
        shape, body = "失敗", answer if isinstance(answer, str) else "\n\n".join(st["after"] or st["texts"][-1:])
    else:
        got, dropped = sections(answer)
        whole = got is not None and dropped <= OUTSIDE_MAX
        shape, body = ("完結", got) if whole else ("形が違う", answer)
        if whole and dropped:
            notes.append(f"3 つの節の外を省いた：{dropped} 字")
    hits = {w: body.count(w) for w in ARM_WORDS if w in body}
    if hits:
        notes.append("腕を示しうる語が残る（文は変えていない）：" + "・".join(f"{w} {n}" for w, n in hits.items()))
    if st["broken"]:
        notes.append(f"読めない行：{st['broken']}")
    metrics = {k: res[k] for k in KEEP}
    metrics.update({"cost_usable": res["usage"] is not None,         # 偽の本は費用の比べに入れず、数えて報告する（E の 3）
                    "tool_calls": st["calls"], "broken_lines": st["broken"]})
    return f"形：{shape}\n\n{body.strip()}\n", metrics, notes


def put(where: str, name: str, text: str) -> None:
    os.makedirs(where, mode=0o700, exist_ok=True)
    fd = os.open(os.path.join(where, name), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="blind.py")
    ap.add_argument("place")
    ap.add_argument("--name", required=True)
    ap.add_argument("--into", required=True)
    ap.add_argument("--metrics", required=True)
    a = ap.parse_args(argv)
    try:
        if not NAME.fullmatch(a.name):
            raise Stop("本の名は r と 8 桁の 16 進")
        into, metrics_at = os.path.realpath(a.into), os.path.realpath(a.metrics)
        if os.path.commonpath([into, metrics_at]) in (into, metrics_at):      # 同じ・どちらかがもう一方の下（C の #287 の注意）
            raise Stop("採点に渡す場所と数の場所は分ける（一方をもう一方の下に置かない）")
        text, metrics, notes = build(a.place)
        for where, n in ((a.into, a.name + ".md"), (a.metrics, a.name + ".json")):
            if os.path.lexists(os.path.join(where, n)):
                raise Stop(f"既に在る（{n}）：上書きしない")
        put(a.into, a.name + ".md", text)
        put(a.metrics, a.name + ".json", json.dumps(metrics, ensure_ascii=False, indent=2) + "\n")
    except (Stop, OSError) as e:
        print(f"=== BLIND STOP：{e} ===")
        return 1
    print(f"== {a.name}：{text.splitlines()[0]}・{len(text)} 字")
    for n in notes:
        print(f"   G だけ：{n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
