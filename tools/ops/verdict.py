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
RESULT = re.compile(r"^\s*(?:-\s*)?(\S+?)[：:]\s*`?([^\s`]+)`?\s+`?([0-9a-f]{7,40})`?\s*$", re.M)      # 独立：<結果のファイル> <commit>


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
    for names in need[m.group(1)]:                                # どれか 1 組の行がそろえばよい
        if all(len(rows.get(n, [])) == 1 for n in names):
            return "ok", [(n, *rows[n][0]) for n in names]
    return "unread", []


FIELD = {k: re.compile(rf"^\s*(?:[-*#]+\s*)?\**{k}\**\s*[：:]\s*(\S.*)$", re.M) for k in ("副", "枝", "先に見た物")}


def results_ok(rows: list[tuple[str, str, str]], pr: dict, text, on_branch) -> tuple[bool, str]:
    """結果のファイルの照らし（ユーザーの決め、#294 8093127252 の 3）：どのファイルにも「副：」「枝：」「先に見た物：」の欄が在り、
    副・枝・commit・ファイルの全部が互いに違い、その commit が名指した枝の上に在り、PR の書き手（PR の枝と、枝の名に当たる副）の物でない。
    text(ファイル, commit) は文、on_branch(枝, commit) は真偽を返す（読めなければ例外）。"""
    seen: dict[str, list[str]] = {"副": [], "枝": [], "commit": [], "ファイル": []}
    head = str((pr.get("head") or {}).get("ref") or "")
    writer = head.replace("/", "-").lower()                         # 枝 v/885-dokuritsu ↔ 副 V-885-dokuritsu（rules.md の 3 節）
    for name, path, sha in rows:
        try:
            body = text(path, sha)
        except Exception as e:                                       # noqa: BLE001
            return False, f"「{name}」の結果のファイルが読めない（{path}・{sha[:7]}：{type(e).__name__}）"
        got = {k: rx.search(body) for k, rx in FIELD.items()}
        lack = [k for k, m in got.items() if not m]
        if lack:
            return False, f"「{name}」の結果のファイルに、{'・'.join(lack)} の欄が無い"
        sub, branch = (got[k].group(1).strip().strip("`") for k in ("副", "枝"))
        if branch == head or sub.lower() == writer:
            return False, f"「{name}」は書き手の物（{sub}・{branch}）。書き手の確かめは数えない"
        try:
            there = on_branch(branch, sha)
        except Exception as e:                                       # noqa: BLE001
            return False, f"「{name}」の枝が読めない（{branch}：{type(e).__name__}）"
        if not there:
            return False, f"「{name}」の commit {sha[:7]} が、名指した枝 {branch} の上に無い"
        for k, v in (("副", sub.lower()), ("枝", branch), ("commit", sha), ("ファイル", path)):
            if any(v == w or (k == "commit" and (v.startswith(w) or w.startswith(v))) for w in seen[k]):
                return False, f"「{name}」と、ほかの結果の{k}が同じ（別の物だけを 2 つと数える）"
            seen[k].append(v)
    return True, f"結果のファイル {len(rows)} つを照らした" if rows else "結果の行は要らない重さ"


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
            and c.get("author_association") in TRUSTED and word(c.get("body") or "") is not None]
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


def approvals(comments: list[dict], head: str, file_sha: str, branch: str = "") -> tuple[bool, list[str]]:
    """利用者に渡す文・試験用のホストの文の承認の一致（#1 G 7527691127 の 1）。どの本文にも、head のその文のファイルの
    SHA-256 の全桁（64 字）が在る事。読むだけ。省いた SHA-256（頭の 8 字など）は数えない。次のどちらかがそろえば通る：
    - 監修が 2 役の体制（前の役。受ける間だけ）：2 役の最新の判定が OK で 1 行目に今の head を名指し、マージの役の最新の「承認します」が編集されていない。
    - 監修が 1 役の体制（ユーザーの決め、#294 8093127252 の 3）：検証・マージ・ユーザーとの窓口の 3 役のうち、**文を書いた役
      （PR の枝の頭の字）を除く 2 役**の OK。検証の役は判定、ほかは「承認します」。書き手が読めなければ、3 役の全部。"""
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
        seats = [(ids, f) for ids, f in ((math, judged), (t.duty("merge", among), said), (t.duty("user", among), said)) if writer not in tuple(ids)]
        lines.append(f"文を書いた役：{writer.upper() or '読めない'}（その役を除く {'2' if writer in t.current and writer else '3'} 役の OK が要る）")
        got = [f(ids) for ids, f in seats]
        results.append(sum(got) >= (2 if writer and writer in t.current else 3))
    lines.append(f"文のファイル（head {head[:7]}）の SHA-256：{file_sha}")
    return any(results), lines


def approved(comments: list[dict], head: str, file_sha: str, who: str, prefix: tuple[str, ...], word_: str) -> tuple[bool, list[str]]:
    """1 つの役の最新の「承認します」（1 行目）が、編集されておらず、文のファイルの SHA-256 の全桁を名指すか。"""
    mine = [c for c in comments if (c.get("body") or "").lstrip().startswith(prefix)
            and c.get("author_association") in TRUSTED and word_ in first_line(c.get("body") or "")]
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
            and c.get("author_association") in TRUSTED and word(c.get("body") or "") is not None]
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
    """reader は (text, on_branch)：重さつきの判定の、結果のファイルを照らす。無ければ、行の要る重さは通さない。"""
    lines, ok = [], True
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
    for body in dict.fromkeys((last_verdict(comments, p) or {}).get("body") or "" for k, p in DESK.reviewers.items()
                              if k in slots or any("|" in x for x in slots)):
        if not (DESK.team.verdicts and body.lstrip().startswith(DESK.team.heads(DESK.team.current))):
            continue
        rows = weighed(body, DESK.team.verdicts)[1]
        good, why = results_ok(rows, pr, *(reader or (None, None))) if reader or not rows else (False, "結果のファイルを照らしていない")
        ok = ok and good
        lines.append(f"根拠：{why}")
    return ok, lines


def api_reader(get, repo: str):
    """get(道) が JSON を返す時の、結果のファイルと枝の読み（repo は owner/name）。"""
    def text(path: str, sha: str) -> str:
        return base64.b64decode(get(f"repos/{repo}/contents/{urllib.parse.quote(path)}?ref={sha}")["content"]).decode("utf-8")

    def on_branch(branch: str, sha: str) -> bool:
        d = get(f"repos/{repo}/compare/{urllib.parse.quote(branch, safe='')}...{sha}")
        return d.get("status") in ("identical", "behind")
    return text, on_branch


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
