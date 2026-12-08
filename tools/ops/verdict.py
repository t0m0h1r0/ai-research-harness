#!/usr/bin/env python3
"""C・E の判定のコメントの読み（1 つの実装）と、CI の判定の確かめ（B の #145 その 34 の 4）。

研究のリポジトリへは、このファイルと `.github/workflows/verdict.yml` を写すだけ（2 つの実装を作らない）。
手で流す `tools/ops/check_merge_ready.py` も、この読みを使う。

判定の読み（研究側 #501 の 8a0f943 と同じ規則。F の #137 7348018349 の書式）：
- 数えるのは、先頭が【C・【E のコメントで、書き手が OWNER・MEMBER・COLLABORATOR の物。
- 判定のコメント＝本文に「判定」の語か 7 字以上の 16 進がある物。無い物（引き継ぎの連絡）は数えない。
- **1 行目だけ**を読む。1 行目の最初の `判定：` の直後が `OK`、閉じの `**` と空白は許し、続くのは行末・（・(・。だけ
  → OK。要修正・不成立・NG・差し戻し・保留・取り下げ → NG。ほか（1 行目に `判定：` が無いを含む）→ 読めない＝OK でない。
- **編集された判定のコメント**（updated_at ≠ created_at）は、読めない＝OK でない（B その 34 の 4 (b)）。新しいコメントで取り直す。
- 時刻で最新の判定のコメントが OK で、**1 行目に今の head の SHA**（手の道具は頭からの 7 字以上、CI は 40 字の全体）。

CI（`python3 -I tools/ops/verdict.py ci`。verdict.yml が、既定の枝の定義で、PR のコードを取らずに流す）：
PR の head の完全な SHA に、check run `arh-verdict` を作る（success／failure）。要る担当は、変えたファイルの場所から
決める（PATH_RULES。当たらない場所は両方）。ラベル・本文の「要る監修：」・環境の変数 `ARH_VERDICT_REVIEWERS` は足すだけ。push の後の新しい head には、
新しい OK が出るまで success が無い。標準ライブラリだけ（urllib）。トークンは環境の GH_TOKEN（GitHub Actions の物）。
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request

CHECK_NAME = "arh-verdict"
REVIEWERS = {"C": "【C", "E": "【E"}
TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}        # 公開のリポジトリ：誰でも【C…と書けるので、書き手を限る
JUDGE = re.compile(r"判定[：:][\s*]*(.*)")             # 1 行目の最初の「判定：」の直後
HEX = re.compile(r"(?<![0-9a-fA-F])[0-9a-f]{7,40}(?![0-9a-fA-F])")
OK_RE = re.compile(r"^OK(?:\*\*)?\s*(?:$|[（(。])")   # 研究側 #501（8a0f943）と同じ：「、」「*」「`」・語は読めない
NG_RE = re.compile(r"^(要修正|不成立|NG|差し戻し|保留|取り下げ)")
PROTECTED_PATHS = (".github/", "tools/ops/")             # これを変える PR は E の判定が必須（B その 34 の 4 (c)）
# 変えたファイルの場所から、要る監修を決める（ユーザーの確認その 42 の 4、F の harness #65 7353592403。研究の側の規約 2.1 の
# 分担の表）。上から順に、最初に当たった行を使う。"C"・"E"＝その担当、"C,E"＝両方、"C|E"＝どちらか 1 人の OK で足りる。
# 当たらない場所は両方（決められない場所は両方）。ラベル・PR の本文・環境の変数は、担当を足すことだけができ、減らせない。
PATH_RULES = (
    ("basilisk_cupy/", "C"),                       # ライブラリの本体（加えて全ての試験：規約）
    ("design/", "C"), ("docs/checks/", "C"), ("tools/derive_", "C"),          # 設計・導出・その自己点検
    (".github/", "E"), ("tools/ops/", "E"), ("tests/", "E"),                  # CI・評価の道具・試験
    ("docs/notes/", "C,E"), ("docs/figures/", "C,E"),                          # 正式の本の結果・試作の段の合否の記録
    ("docs/operations.md", "C|E"), ("docs/development.md", "C|E"), ("README.md", "C|E"),   # 規約
)
BODY_NEED = re.compile(r"^\s*要る監修\s*[：:]\s*(.+)$", re.M)               # PR の本文の「要る監修：C・E」（足すだけ）


def first_line(body: str) -> str:
    return (body or "").lstrip().split("\n", 1)[0]


def word(body: str) -> str | None:
    """ok・ng・unread（読めない＝OK でない）・None（判定のコメントでない：「判定」の語もハッシュも無い）。"""
    body = body or ""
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


def verdict(comments: list[dict], prefix: str, head: str, min_len: int = 7) -> tuple[bool, str]:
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
APPROVER = ("F", "【F", "承認します")


def approvals(comments: list[dict], head: str, file_sha: str) -> tuple[bool, list[str]]:
    """利用者に渡す文・試験用のホストの文の承認の一致（#1 G 7527691127 の 1、F の決め）：C・E の最新の判定が OK で
    1 行目に今の head を名指し、F の最新の「承認します」（1 行目）が編集されておらず、**3 つの本文の全てに、head の
    その文のファイルの SHA-256 の全桁（64 字）が在る**か。読むだけ。省いた SHA-256（頭の 8 字など）は数えない。"""
    ok, lines = True, []
    file_sha = (file_sha or "").lower()
    if not re.fullmatch(r"[0-9a-f]{64}", file_sha):
        return False, ["文のファイルの SHA-256 が読めない"]
    for who, prefix in REVIEWERS.items():
        good, why = verdict(comments, prefix, head)
        mine = [c for c in comments if (c.get("body") or "").lstrip().startswith(prefix)
                and c.get("author_association") in TRUSTED and word(c.get("body") or "") is not None]
        last = max(mine, key=lambda c: c.get("created_at", "")) if mine else None
        shas = SHA256.findall((last or {}).get("body") or "")
        has = file_sha in shas
        ok = ok and good and has
        lines.append(f"{who}：{why}。SHA-256 の全桁：" + ("一致" if has else ("違う値だけ" if shas else "無い")))
    who, prefix, word_ = APPROVER
    mine = [c for c in comments if (c.get("body") or "").lstrip().startswith(prefix)
            and c.get("author_association") in TRUSTED and word_ in first_line(c.get("body") or "")]
    if not mine:
        return False, lines + [f"{who}：1 行目に「{word_}」の在るコメントが無い"]
    last = max(mine, key=lambda c: c.get("created_at", ""))
    shas = SHA256.findall(last.get("body") or "")
    names_head = any(head.lower().startswith(n) for n in HEX.findall((last.get("body") or "").lower()) if len(n) >= 7)
    good = not edited(last) and file_sha in shas
    ok = ok and good
    lines.append(f"{who}：最新の承認" + ("が編集されている（数えない）" if edited(last) else "") + "。SHA-256 の全桁：" +
                 ("一致" if file_sha in shas else ("違う値だけ" if shas else "無い")) + "。head：" +
                 ("名指す" if names_head else "名指さない"))
    lines.append(f"文のファイル（head {head[:7]}）の SHA-256：{file_sha}")
    return ok, lines


def rule_for(path: str) -> str:
    for prefix, need in PATH_RULES:
        if path == prefix or path.startswith(prefix):
            return need
    return "C,E"


def required(files: list[str] | None, extra: tuple[str, ...] = ()) -> list[str]:
    """要る監修の枠の並び（"C"・"E"・"C|E"）。files が分からない時は両方。extra（ラベル・本文・環境の変数）は足すだけ。"""
    slots: set[str] = set()
    for f in (files or [""]):
        need = rule_for(f) if files else "C,E"
        slots |= set(need.split(",")) if "|" not in need else {need}
    slots |= {x for x in extra if x in REVIEWERS}
    if "C" in slots and "E" in slots:
        slots.discard("C|E")                         # 両方が要るなら、どちらか 1 人の枠は満たされる
    return [x for x in ("C", "E", "C|E") if x in slots]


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
        out += [x for x in ("C", "E") if x in m.group(1)]
    out += [x.strip() for x in ((env or {}).get("ARH_VERDICT_REVIEWERS") or "").split(",") if x.strip()]
    return tuple(x for x in out if x in REVIEWERS)


def judge(pr: dict, comments: list[dict], *, files: list[str] | None = None, min_len: int = 7,
          need_base_main: bool = True, env: dict | None = None) -> tuple[bool, list[str]]:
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
    lines.append("要る監修：" + "・".join("C か E（どちらか 1 人）" if x == "C|E" else x for x in slots))
    for slot in slots:
        if slot == "C|E":
            # どちらかの OK で足りる。ただし、もう一方の最新の判定が OK でない（要修正・読めない・古い head）なら通さない
            # （E の #144 の重要 2）。判定のコメントが無い担当は数えない
            res = [(w, *verdict(comments, REVIEWERS[w], head, min_len)) for w in ("C", "E")]
            spoke = [(w, g, why) for w, g, why in res if not why.startswith("判定のコメント")]
            good = any(g for _, g, _ in res) and all(g for _, g, _ in spoke)
            ok = ok and good
            lines.append("C か E：" + ("・".join(f"{w} {why}" for w, g, why in res if g) if good
                                       else "通さない（" + "／".join(f"{w}：{why}" for w, _, why in res) + "）"))
            continue
        good, why = verdict(comments, REVIEWERS[slot], head, min_len)
        ok = ok and good
        lines.append(f"{slot}：{why}")
    return ok, lines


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
    ok, lines = judge(pr, comments, files=files, min_len=40, need_base_main=False, env=env)
    sha = pr["head"]["sha"]
    for l in lines:
        print(f"PR {n}：{l}")
    http("POST", f"{api}/repos/{repo}/check-runs", token, {
        "name": CHECK_NAME, "head_sha": sha, "status": "completed",
        "conclusion": "success" if ok else "failure",
        "output": {"title": "判定：C・E の OK が今の head を名指す" if ok else "判定が足りない（merge しない）",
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
