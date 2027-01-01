#!/usr/bin/env python3
"""C・E の判定のコメントの読み（1 つの実装）と、CI の判定の確かめ（B の #145 その 34 の 4）。

研究のリポジトリへは、このファイルと `.github/workflows/verdict.yml` を写すだけ（2 つの実装を作らない）。
手で流す `tools/ops/check_merge_ready.py` も、この読みを使う。

判定の読み（研究側 #501 の 8a0f943 と同じ規則。F の #137 7348018349 の書式）：
- 数えるのは、先頭が監修の役（project.toml の review_math・review_quality。移す間は前の役も）の頭のコメントで、書き手が OWNER・MEMBER・COLLABORATOR の物。
- 判定のコメント＝本文に「判定」の語か 7 字以上の 16 進がある物。無い物（引き継ぎの連絡）は数えない。
- **1 行目だけ**を読む。1 行目の最初の `判定：` の直後が `OK`、閉じの `**` と空白は許し、続くのは行末・（・(・。だけ
  → OK。要修正・不成立・NG・差し戻し・保留・取り下げ → NG。ほか（1 行目に `判定：` が無いを含む）→ 読めない＝OK でない。
- **編集された判定のコメント**（updated_at ≠ created_at）は、読めない＝OK でない（B その 34 の 4 (b)）。新しいコメントで取り直す。
- **今の役の判定**（project.toml に [verdicts] が在る時）は、重さつきの形だけを読む（weighed）。前の役は、上の形のまま。
- 時刻で最新の判定のコメントが OK で、**1 行目に今の head の SHA**（手の道具は頭からの 7 字以上、CI は 40 字の全体）。

CI（`python3 -I tools/ops/verdict.py ci`。verdict.yml が、既定の枝の定義で、PR のコードを取らずに流す）：
PR の head の完全な SHA に、check run `arh-verdict` を作る（success／failure）。要る担当は、変えたファイルの場所から
決める（PATH_RULES。当たらない場所は両方）。ラベル・本文の「要る監修：」・環境の変数 `ARH_VERDICT_REVIEWERS` は足すだけ。push の後の新しい head には、
新しい OK が出るまで success が無い。標準ライブラリだけ（urllib）。トークンは環境の GH_TOKEN（GitHub Actions の物）。
"""

from __future__ import annotations

import base64
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import roles as _roles  # noqa: E402

CHECK_NAME = "arh-verdict"
MATH, QUALITY = "math", "quality"                   # 要る監修の枠：数学の検証・測りと道具の検証


class Desk:
    """判定・承認の役（project.toml の duties から。環境の変数では替えられない）。
    枠の名は、受ける役の頭文字（前の役だけなら C・E。移す間は V/C・V/E。V だけなら、2 つの枠は 1 つの V）。"""

    def __init__(self, team: _roles.Team):
        self.team = team
        if team.lead("review_math") == team.lead("review_quality") and not team.verdicts:
            raise ValueError("監修が 1 役なのに、判定の重さの表（[verdicts]）が project.toml に無い")
        ids = {MATH: team.duty("review_math"), QUALITY: team.duty("review_quality")}
        self.key = {k: "/".join(v.upper()) for k, v in ids.items()}
        self.reviewers = {self.key[k]: team.heads(v) for k, v in ids.items()}
        self.members = {self.key[k]: v for k, v in ids.items()}
        self.either = "|".join(self.reviewers)                                  # 1 つの枠なら、その枠そのもの

    def slots(self, letters: list[str]) -> list[str]:
        """役割の文字（ラベル・本文・環境の変数）が指す枠。"""
        return [k for k, v in self.members.items() if any(x.lower() in v for x in letters if len(x) == 1)]


DESK = Desk(_roles.load(env=False))
REVIEWERS = DESK.reviewers
HANDOVER = (f"{'・'.join(DESK.reviewers)} とも今の head で OK なのに owner:{DESK.team.lead('merge')}・status:decision でない"
            "（最後に OK を出した側が付け替える）")
TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}        # 公開のリポジトリ：誰でも【C…と書けるので、書き手を限る
JUDGE = re.compile(r"判定[：:][\s*]*(.*)")             # 1 行目の最初の「判定：」の直後
HEX = re.compile(r"(?<![0-9a-fA-F])[0-9a-f]{7,40}(?![0-9a-fA-F])")
OK_RE = re.compile(r"^OK(?:\*\*)?\s*(?:$|[（(。])")   # 研究側 #501（8a0f943）と同じ：「、」「*」「`」・語は読めない
NG_RE = re.compile(r"^(要修正|不成立|NG|差し戻し|保留|取り下げ)")
PROTECTED_PATHS = (".github/", "tools/ops/")             # これを変える PR は E の判定が必須（B その 34 の 4 (c)）
# 変えたファイルの場所から、要る監修を決める（ユーザーの確認その 42 の 4、F の harness #65 7353592403。研究の側の規約 2.1 の
# 分担の表）。上から順に、最初に当たった行を使う。"math"・"quality"＝その枠、"math,quality"＝両方、"math|quality"＝どちらか 1 つの OK で足りる。
# 当たらない場所は両方（決められない場所は両方）。ラベル・PR の本文・環境の変数は、担当を足すことだけができ、減らせない。
PATH_RULES = (
    ("basilisk_cupy/", "math"),                       # ライブラリの本体（加えて全ての試験：規約）
    ("design/", "math"), ("docs/checks/", "math"), ("tools/derive_", "math"),          # 設計・導出・その自己点検
    (".github/", "quality"), ("tools/ops/", "quality"), ("tests/", "quality"),                  # CI・評価の道具・試験
    ("docs/notes/", "math,quality"), ("docs/figures/", "math,quality"),                          # 正式の本の結果・試作の段の合否の記録
    ("docs/operations.md", "math|quality"), ("docs/development.md", "math|quality"), ("README.md", "math|quality"),   # 規約
)
BODY_NEED = re.compile(r"^\s*要る監修\s*[：:]\s*(.+)$", re.M)               # PR の本文の「要る監修：C・E」（足すだけ）


def first_line(body: str) -> str:
    return (body or "").lstrip().split("\n", 1)[0]


WEIGHED = re.compile(r"^【[^】\n]+】\s*(\S+)\s*[|｜]\s*対象\s*`?[0-9a-f]{40}`?\s*[|｜]\s*\**(成る|要修正|言えない)\**\s*(?:$|[（(。])")
RESULT = re.compile(r"^[ \t]*(?:-[ \t]*)?([^\s：:]+)[ \t]*[：:][ \t]*`?([^\s`]+)`?[ \t]+`?([0-9a-f]{7,40})`?[ \t]*$", re.M)      # 独立：<結果のファイル> <commit>


def rows_of(body: str) -> dict[str, list[tuple[str, str]]]:
    """結果の行：名 → [(ファイル, commit)]。"""
    out: dict[str, list[tuple[str, str]]] = {}
    for name, path, sha in RESULT.findall(body or ""):
        out.setdefault(name, []).append((path, sha))
    return out


def weighed(body: str, need: dict) -> tuple[str, list[tuple[str, str, str]]]:
    """重さつきの判定（今の役の形。project.toml の [verdicts]）：(ok・ng・unread, 数える結果の行 [(名, ファイル, commit)])。
    1 行目が「【役】<重さ> | 対象 <40 桁> | 成る」で、その重さに要る行が全部在る時だけ ok。重さの選び方は見ない（検証の役の責任）。
    結果のファイルの中と枝は、results_ok が GitHub で照らす。"""
    m = WEIGHED.match(first_line(body))
    if not m or m.group(1) not in need:
        return "unread", []
    if m.group(2) != "成る":
        return "ng", []
    rows = rows_of(body)
    every = {n for groups in need.values() for g in groups for n in g}
    for names in need[m.group(1)]:                                # どれか 1 組の行がそろえばよい
        if all(len(rows.get(n, [])) == 1 for n in names) and not (set(rows) & every - set(names)):   # 別の組の行が混ざれば読めない
            return "ok", [(n, *rows[n][0]) for n in names]
    return "unread", []


FIELD = {k: re.compile(rf"^[ \t]*(?:[-*#]+[ \t]*)?\**{k}\**[ \t]*[：:][ \t]*(\S.*)$", re.M) for k in ("副", "枝", "先に見た物")}   # 値は同じ行に
LIGHT, LIGHT_PLACES = "軽", re.compile(r"(?:docs/.+|README)\.md")      # 軽（字だけ）で通る場所。ほかを変える PR は中以上
THEOREM, HEAVY, PROOFS = "重・定理", "重", "formal/"                   # 証明を変える PR の重は、定理の形だけ


def outside(body: str) -> bool:
    """1 行目の頭が外の書き手の名（project.toml の [external_writer]）の投稿。「【Codex」は前の役「【C」の頭と同じ字で始まるので、
    OK と承認には数えない（要修正は今までどおり数える）。"""
    name = DESK.team.external
    return bool(name) and (body or "").lstrip().lower().startswith("【" + name)


OUTSIDE = "codex"       # [external_writer] の欄が無い時も、この頭の枝は拒む（守りが欄と一緒に黙って外れない）


def named_in_head(body: str, name: str) -> bool:
    """1 行目の頭の【】の中に、その名が在るか。名を書かない判定が誰の物かは、機械では分からない。"""
    m = re.match(r"【([^】\n]*)】", (body or "").lstrip())
    return bool(m) and name in m.group(1).lower()


def results_ok(body: str, pr: dict, files: list[str] | None, reader, outer: bool = False) -> tuple[bool, str]:
    """重さつきの判定の根拠の照らし（ユーザーの決め、#294 8093127252 の 3）。reader は (text, status)：text(ファイル, commit) は文、
    status(もと, 先) は GitHub の比べの語（identical・behind・ahead・diverged）。読めない時は通さない。落とす物：
    - 判定の役が書いた PR（PR の枝の頭の字）・書き手の役が読めない PR。outer が真の時（PR の点検だけ）は、外の書き手の枝も
      読める書き手に数える。枝の名は誰でも付けられるので、書いた者の真正さは保証しない。
    - 軽が、字だけの場所の外を変える PR。証明（formal/）を変える PR の重が、定理の形でない。
    - 結果のファイルに「副：」「枝：」「先に見た物：」の欄（値は同じ行）が無い／副・枝・commit・ファイルのどれかが、ほかの行と同じ／
      副か枝が、判定の役の物でない／commit が、名指した枝の上に無い・対象と同じ・ほかの行の commit を含むか含まれる。"""
    judge_ = body.lstrip()[1:2].lower()                                # 判定の役の字
    head = pr.get("head") or {}
    ref, target = str(head.get("ref") or ""), str(head.get("sha") or "")
    writer = ref.split("/")[0].lower() if "/" in ref else ""
    readable = writer in tuple(DESK.team.known) or (outer and bool(DESK.team.external) and writer == DESK.team.external)
    if not readable or writer == judge_:
        return False, f"PR の書き手の役が読めないか、判定の役と同じ（枝 {ref or '不明'}）。書き手の確かめは数えない"
    m = WEIGHED.match(first_line(body))
    weight = m.group(1) if m else ""
    if weight == LIGHT and not (files and all(LIGHT_PLACES.fullmatch(f) for f in files)):
        return False, "軽は、docs/ の下と README の .md だけを変える PR に限る（中以上で確かめる）"
    if weight.startswith(HEAVY) and weight != THEOREM and any(f.startswith(PROOFS) for f in files or []):
        return False, f"証明（{PROOFS}）を変える PR の重は、{THEOREM} の形だけ"
    rows, seen = weighed(body, DESK.team.verdicts)[1], []
    if rows and reader is None:
        return False, "結果のファイルを照らしていない"
    for name, path, sha in rows:
        try:
            got = {k: rx.search(reader[0](path, sha)) for k, rx in FIELD.items()}
            lack = [k for k, x in got.items() if not x]
            if lack:
                return False, f"「{name}」の結果のファイルに、{'・'.join(lack)} の欄が無い"
            sub, branch = (got[k].group(1).strip().strip("`").strip() for k in ("副", "枝"))
            if not re.fullmatch(rf"{judge_}/[\w./-]+", branch) or ".." in branch or not sub.lower().startswith(judge_ + "-"):
                return False, f"「{name}」が、判定の役の副・枝の物でない（{sub}・{branch}）"
            if writer == DESK.team.external and writer and writer in f"{sub} {branch}".lower():
                return False, f"「{name}」の副か枝が外の書き手の名を持つ（{sub}・{branch}）。書き手の確かめは数えない"
            if target.startswith(sha):
                return False, f"「{name}」の commit が、判定の対象と同じ"
            if reader[1](branch, sha) not in ("identical", "behind"):
                return False, f"「{name}」の commit {sha[:7]} が、名指した枝 {branch} の上に無い"
            for other, *old in seen:
                for k, a, b in zip(("副", "枝", "ファイル"), old, (sub.lower(), branch, path)):
                    if a == b:
                        return False, f"「{other}」と「{name}」の{k}が同じ（別の物だけを 2 つと数える）"
                if reader[1](old[3], sha) != "diverged":
                    return False, f"「{other}」と「{name}」の commit が同じか、一方が他方を含む（見ないで書いたと数えない）"
        except Exception as e:                                       # noqa: BLE001
            return False, f"「{name}」の結果のファイルか枝が読めない（{path}・{sha[:7]}：{type(e).__name__}）"
        seen.append((name, sub.lower(), branch, path, sha))
    return True, f"結果のファイル {len(rows)} つを照らした" if rows else "結果の行は要らない重さ（字だけ）"


def standing_no(comments: list[dict], ids: str, head: str) -> str:
    """枠の役のうち、最新の判定が今の head を名指して OK でない役（別の役の後の OK で、否を消さない）。"""
    out = []
    for r in ids:
        last = last_verdict(comments, DESK.team.heads(r))
        if last and any(head.lower().startswith(n) for n in HEX.findall(first_line(last["body"]).lower())) and (word(last["body"]) != "ok" or edited(last)):
            out.append(r.upper())
    return "・".join(out)


def word(body: str) -> str | None:
    """ok・ng・unread（読めない＝OK でない）・None（判定のコメントでない：「判定」の語もハッシュも無い）。"""
    body = body or ""
    if DESK.team.verdicts and body.lstrip().startswith(DESK.team.heads(DESK.team.current)):
        return weighed(body, DESK.team.verdicts)[0] if "判定" in body or HEX.search(body) else None
    if "判定" not in body and not HEX.search(body):
        return None
    m = JUDGE.search(first_line(body))
    if not m:
        return "unread"
    if OK_RE.match(m.group(1)):
        return "ok"
    return "ng" if NG_RE.match(m.group(1)) else "unread"


def edited(c: dict) -> bool:
    return bool(c.get("updated_at")) and c.get("updated_at") != c.get("created_at")


def verdict(comments: list[dict], prefix: str | tuple[str, ...], head: str, min_len: int = 7) -> tuple[bool, str]:
    """その書き手の、時刻で最新の判定のコメントが ok で、編集されておらず、1 行目で今の head を名指すか。"""
    mine = [c for c in comments if (c.get("body") or "").lstrip().startswith(prefix)
            and c.get("author_association") in TRUSTED and word(c.get("body") or "") is not None
            and not (outside(c.get("body")) and word(c.get("body") or "") == "ok")]
    if not mine:
        return False, "判定のコメント（持ち主・協力者の書いた物）が無い"
    last = max(mine, key=lambda c: c.get("created_at", ""))
    if edited(last):
        return False, "最新の判定のコメントが編集されている（数えない。新しいコメントで取り直す）"
    w = word(last["body"])
    if w != "ok":
        return False, f"最新の判定が OK でない（{'読めない' if w == 'unread' else 'NG'}）"
    names = [n for n in HEX.findall(first_line(last["body"]).lower()) if len(n) >= min_len]
    if not any(head.lower().startswith(n) for n in names):
        what = " head の完全な SHA" if min_len >= 40 else " head"
        return False, f"最新の OK の 1 行目が今の{what}（{head[:7]}）を名指していない"
    return True, f"最新の OK が今の head（{head[:7]}）を名指す"


SHA256 = re.compile(r"(?<![0-9a-fA-F])[0-9a-f]{64}(?![0-9a-fA-F])")


def approvals(comments: list[dict], head: str, file_sha: str, branch: str = "", files: list[str] | None = None,
              reader=None) -> tuple[bool, list[str]]:
    """利用者に渡す文・試験用のホストの文の承認の一致（#1 G 7527691127 の 1）。どの本文にも、head のその文のファイルの
    SHA-256 の全桁（64 字）が在る事。読むだけ。省いた SHA-256（頭の 8 字など）は数えない。次のどちらかがそろえば通る：
    - 監修が 2 役の体制（前の役。受ける間だけ）：2 役の最新の判定が OK で 1 行目に今の head を名指し、マージの役の最新の「承認します」が編集されていない。
    - 監修が 1 役の体制（ユーザーの決め、#294 8093127252 の 3）：検証・マージ・ユーザーとの窓口の 3 役のうち、**文を書いた役
      （PR の枝の頭の字）を除く 2 役**の OK。検証の役は判定（中以上で、結果のファイルの照らしも通る物：results_ok）で、
      自分が書いた時のほかは必ず要る。ほかの役は「承認します」。書き手が
      読めなければ、3 役の全部。"""
    file_sha = (file_sha or "").lower()
    if not re.fullmatch(r"[0-9a-f]{64}", file_sha):
        return False, ["文のファイルの SHA-256 が読めない"]
    t, results, lines = DESK.team, [], []

    def judged(ids: str) -> bool:
        prefix = t.heads(ids)
        good, why = verdict(comments, prefix, head)
        shas = SHA256.findall((last_verdict(comments, prefix) or {}).get("body") or "")
        lines.append(f"{'/'.join(ids.upper())}：{why}。SHA-256 の全桁：" + ("一致" if file_sha in shas else ("違う値だけ" if shas else "無い")))
        return good and file_sha in shas

    def checked(ids: str) -> bool:
        body = (last_verdict(comments, t.heads(ids)) or {}).get("body") or ""
        m = WEIGHED.match(first_line(body))
        if not m or m.group(1) == LIGHT:
            lines.append(f"{'/'.join(ids.upper())} の根拠：利用者に渡す文の判定は、中以上だけを数える")
            return False
        good, why = results_ok(body, {"head": {"ref": branch, "sha": head}}, files, reader)
        lines.append(f"{'/'.join(ids.upper())} の根拠：{why}")
        return good

    def said(ids: str) -> bool:
        good, more = approved(comments, head, file_sha, "/".join(ids.upper()), t.heads(ids), "承認します")
        lines.extend(more)
        return good
    for among in dict.fromkeys((t.current, t.active[len(t.current):])):
        if not among:
            continue
        math, quality = t.duty("review_math", among), t.duty("review_quality", among)
        if math != quality:
            results.append(all([judged(math), judged(quality), said(t.duty("merge", among))]))
            continue
        writer = branch.split("/")[0].lower() if "/" in branch else ""
        known = writer in tuple(t.current)
        lines.append(f"文を書いた役：{writer.upper() if known else '読めない'}（その役を除く {2 if known else 3} 役の OK が要る。検証の役は、書いた時のほかは必ず）")
        first = judged(math) and checked(math) if writer != math[0] else None
        rest = [said(ids) for ids in (t.duty("merge", among), t.duty("user", among)) if writer not in tuple(ids)]
        results.append(first is not False and sum(rest) + bool(first) >= (2 if known else 3))
    lines.append(f"文のファイル（head {head[:7]}）の SHA-256：{file_sha}")
    return any(results), lines


def approved(comments: list[dict], head: str, file_sha: str, who: str, prefix: tuple[str, ...], word_: str) -> tuple[bool, list[str]]:
    """1 つの役の最新の「承認します」（1 行目）が、編集されておらず、文のファイルの SHA-256 の全桁を名指すか。"""
    mine = [c for c in comments if (c.get("body") or "").lstrip().startswith(prefix)
            and c.get("author_association") in TRUSTED and word_ in first_line(c.get("body") or "") and not outside(c.get("body"))]
    if not mine:
        return False, [f"{who}：1 行目に「{word_}」の在るコメントが無い"]
    last = max(mine, key=lambda c: c.get("created_at", ""))
    shas = SHA256.findall(last.get("body") or "")
    names_head = any(head.lower().startswith(n) for n in HEX.findall((last.get("body") or "").lower()) if len(n) >= 7)
    return not edited(last) and file_sha in shas, [f"{who}：最新の承認" + ("が編集されている（数えない）" if edited(last) else "") + "。SHA-256 の全桁：" +
                 ("一致" if file_sha in shas else ("違う値だけ" if shas else "無い")) + "。head：" +
                 ("名指す" if names_head else "名指さない")]


def rule_for(path: str) -> str:
    for prefix, need in PATH_RULES:
        if path == prefix or path.startswith(prefix):
            return need
    return "math,quality"


def last_verdict(comments: list[dict], prefix: str | tuple[str, ...]) -> dict | None:
    mine = [c for c in comments if (c.get("body") or "").lstrip().startswith(prefix)
            and c.get("author_association") in TRUSTED and word(c.get("body") or "") is not None
            and not (outside(c.get("body")) and word(c.get("body") or "") == "ok")]
    return max(mine, key=lambda c: c.get("created_at", "")) if mine else None


def required(files: list[str] | None, extra: tuple[str, ...] = ()) -> list[str]:
    """要る監修の枠の並び（枠の名か、「どちらか」）。files が分からない時は両方。extra（ラベル・本文・環境の変数の役割の文字）は足すだけ。"""
    slots: set[str] = set()
    for f in (files or [""]):
        need = rule_for(f) if files else "math,quality"
        slots |= {DESK.key[x] for x in need.split(",")} if "|" not in need else {DESK.either}
    slots |= set(DESK.slots(list(extra)))
    if all(k in slots for k in DESK.reviewers) and len(DESK.reviewers) > 1:
        slots.discard(DESK.either)                   # 両方が要るなら、どちらか 1 人の枠は満たされる
    return [x for x in dict.fromkeys([*DESK.reviewers, DESK.either]) if x in slots]


def changed_paths(entries: list[dict]) -> list[str]:
    """PR の変えたファイルの場所。改名・移動は、元の場所（previous_filename）も数える（E の #144 の重要 1：守る場所の
    ファイルを別の場所へ移して、要る監修を外せないように）。"""
    out = []
    for e in entries:
        out.append(e["filename"])
        if e.get("previous_filename"):
            out.append(e["previous_filename"])
    return out


def extra_from(pr: dict, env: dict | None = None) -> tuple[str, ...]:
    """足す担当：needs: のラベル、本文の「要る監修：」、環境の変数 ARH_VERDICT_REVIEWERS。どれも減らせない。"""
    out = [l["name"].split(":", 1)[1].upper() for l in pr.get("labels", []) if l.get("name", "").startswith("needs:")]
    for m in BODY_NEED.finditer(pr.get("body") or ""):
        out += [x.upper() for x in DESK.team.known if x.upper() in m.group(1)]
    out += [x.strip() for x in ((env or {}).get("ARH_VERDICT_REVIEWERS") or "").split(",") if x.strip()]
    return tuple(x for x in out if DESK.slots([x]))


def judge(pr: dict, comments: list[dict], *, files: list[str] | None = None, min_len: int = 7,
          need_base_main: bool = True, env: dict | None = None, reader=None) -> tuple[bool, list[str]]:
    """reader は (text, status)：重さつきの判定の、結果のファイルを照らす（results_ok）。無ければ、行の要る重さは通さない。"""
    lines, ok = [], True
    ref, external = str((pr.get("head") or {}).get("ref") or ""), DESK.team.external
    writer = ref.split("/")[0].lower() if "/" in ref else ""
    if not external and writer == OUTSIDE:
        ok = False
        lines.append(f"project.toml に [external_writer] の欄が無いので、{OUTSIDE}/ の枝は通さない")
    if external and writer == external:              # 外の書き手の PR では、その名を頭に持つ判定の OK を根拠に数えない
        comments = [c for c in comments if not (named_in_head(c.get("body"), external) and word(c.get("body") or "") == "ok")]
    if pr.get("state") != "open":
        ok = False
        lines.append(f"PR が開いていない（{pr.get('state')}）")
    if need_base_main and (pr.get("base") or {}).get("ref") != "main":
        ok = False
        lines.append("base が main でない")
    needs = [l["name"] for l in pr.get("labels", []) if l.get("name", "").startswith("needs:")]
    if needs:
        ok = False
        lines.append("needs のラベルが残る：" + "、".join(needs))
    head = (pr.get("head") or {}).get("sha") or ""
    if not re.fullmatch(r"[0-9a-f]{40}", head):
        ok = False
        lines.append("head の完全な SHA が読めない")
    slots = required(files, extra_from(pr, env))
    lines.append("要る監修：" + "・".join(" か ".join(DESK.reviewers) + "（どちらか 1 人）" if "|" in x else x for x in slots))
    for slot in slots:
        if "|" in slot:
            # どちらかの OK で足りる。ただし、もう一方の最新の判定が OK でない（要修正・読めない・古い head）なら通さない
            # （E の #144 の重要 2）。判定のコメントが無い担当は数えない
            res = [(w, *verdict(comments, p, head, min_len)) for w, p in DESK.reviewers.items()]
            spoke = [(w, g, why) for w, g, why in res if not why.startswith("判定のコメント")]
            good = any(g for _, g, _ in res) and all(g for _, g, _ in spoke)
            ok = ok and good
            lines.append(" か ".join(DESK.reviewers) + "：" + ("・".join(f"{w} {why}" for w, g, why in res if g) if good
                                       else "通さない（" + "／".join(f"{w}：{why}" for w, _, why in res) + "）"))
            continue
        good, why = verdict(comments, DESK.reviewers[slot], head, min_len)
        ok = ok and good
        lines.append(f"{slot}：{why}")
    for slot in DESK.reviewers if any("|" in x for x in slots) else slots:
        no = standing_no(comments, DESK.members[slot], head)
        if no and len(DESK.members[slot]) > 1:
            ok = False
            lines.append(f"{slot}：{no} の、今の head への OK でない判定が残る（本人の新しい判定で取り直す）")
        body = (last_verdict(comments, DESK.reviewers[slot]) or {}).get("body") or ""
        if DESK.team.verdicts and body.lstrip().startswith(DESK.team.heads(DESK.team.current)) and word(body) == "ok":
            good, why = results_ok(body, pr, files, reader, outer=True)
            ok = ok and good
            lines.append(f"{slot} の根拠：{why}")
    return ok, lines


def api_reader(get, repo: str):
    """get(道) が JSON を返す時の、結果のファイルと枝の読み（repo は owner/name）。"""
    def text(path: str, sha: str) -> str:
        return base64.b64decode(get(f"repos/{repo}/contents/{urllib.parse.quote(path)}?ref={sha}")["content"]).decode("utf-8")

    def status(base: str, sha: str) -> str:
        return str(get(f"repos/{repo}/compare/{urllib.parse.quote(base, safe='')}...{sha}").get("status"))
    return text, status


# ---------------------------------------------------------------- CI（GitHub の REST を urllib で）

def _http(method: str, url: str, token: str, body: dict | None = None) -> tuple[object, dict]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Accept": "application/vnd.github+json", "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "arh-verdict"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or b"null"), dict(r.headers)


def _all(http, url: str, token: str) -> list:
    out = []
    while url:
        page, hdr = http("GET", url, token)
        out += page
        nxt = [p.split(";")[0].strip("<> ") for p in (hdr.get("Link") or hdr.get("link") or "").split(",")
               if 'rel="next"' in p]
        url = nxt[0] if nxt else ""
    return out


def ci(env: dict, http=None) -> int:
    """出来事の PR を読み、head の完全な SHA に check run を作る。PR でない・閉じた PR は何もしない（終了 0）。"""
    http = http or _http
    with open(env["GITHUB_EVENT_PATH"]) as f:
        ev = json.load(f)
    if "pull_request" in ev:
        n = ev["pull_request"]["number"]
    elif "pull_request" in (ev.get("issue") or {}):                    # PR へのコメント（Issue へのコメントには無い鍵）
        n = ev["issue"]["number"]
    else:
        print("PR でない（Issue のコメント）：何もしない")
        return 0
    api = env.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")
    repo, token = env["GITHUB_REPOSITORY"], env["GH_TOKEN"]
    pr, _ = http("GET", f"{api}/repos/{repo}/pulls/{n}", token)          # 出来事の中の head でなく、今の head を読む
    if pr.get("state") != "open":
        print(f"PR {n}：閉じている：何もしない")
        return 0
    comments = _all(http, f"{api}/repos/{repo}/issues/{n}/comments?per_page=100", token)
    files = changed_paths(_all(http, f"{api}/repos/{repo}/pulls/{n}/files?per_page=100", token))
    ok, lines = judge(pr, comments, files=files, min_len=40, need_base_main=False, env=env,
                      reader=api_reader(lambda path: http("GET", f"{api}/{path}", token)[0], repo))
    sha = pr["head"]["sha"]
    for l in lines:
        print(f"PR {n}：{l}")
    http("POST", f"{api}/repos/{repo}/check-runs", token, {
        "name": CHECK_NAME, "head_sha": sha, "status": "completed",
        "conclusion": "success" if ok else "failure",
        "output": {"title": f"判定：{'・'.join(DESK.reviewers)} の OK が今の head を名指す" if ok else "判定が足りない（merge しない）",
                   "summary": "\n".join(f"- {l}" for l in lines)}})
    print(f"PR {n}：{sha} に {CHECK_NAME} = {'success' if ok else 'failure'}")
    return 0


def main(argv: list[str]) -> int:
    if argv[:1] == ["ci"]:
        try:
            return ci(dict(os.environ))
        except (urllib.error.URLError, KeyError, ValueError, OSError) as e:
            print(f"確かめられない（{type(e).__name__}）：check run を作らない（success は出ない）", file=sys.stderr)
            return 1
    print("使い方：verdict.py ci（GitHub Actions の中で）", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
