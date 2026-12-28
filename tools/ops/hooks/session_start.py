#!/usr/bin/env python3
"""会話の始め・/clear の後・圧縮の後に、正本の一覧を文脈に足す SessionStart の hook（ユーザーの判断その 40 の 1 の (c)、
F の harness #65）。規約・研究の目的・いまのタスク・未解決の事項・承認の事項・安全の制約を、圧縮や会話の記憶に頼らず、
正本から読み直させる。決まった文に、**その役割の待ちの今の状態の短い表**を足す（ユーザーの指示その 97、#1 B 7529504915：
始めの hook から、共通の待ちの確かめ〔waits.py table：会話の更新・統合のコマンド・K3 と同じ 1 つの判定〕を呼ぶ）。
- 役割は、入力の cwd（無ければ今の場所）の中の `session-<役割の 1 字>` で読む。分からなければ、表を足さない（文だけ）。
- #332：新しい体制の場所（.arh-team）の中では、**会話の題の頭**（【V …】）の役を先に読み、読めない時だけ場所の名で読む。題は入力の
  `session_title`、無ければ会話の記録（`transcript_path`）の最後の題の行。役と数えるのは、その場所に `session-<ID>` が在る字だけ。
- 呼ぶのは `python3 -I <共有の道具>/tools/ops/waits.py --work <作業の場所> table <役割>` の 1 つだけ。**待ちが無い時は、
  GitHub を読まずに終わる**（table の作り）。書く物は無い。
- **異常の時も立ち上がりを止めない**：決めた時間（TIMEOUT 秒。Claude の設定の hook の上限 SETTINGS_TIMEOUT より 2 秒以上短い：v0.6.3）で打ち切り、GitHub に繋がらない・回数の上限・認証・命令の
  異常な終わりでは「確かめられなかった」と出す。確かめられない待ちは「分からない」で、済みにしない（table の作り）。
- 入力が読めない時も、文を出す（足すのは文脈だけで、止める物ではない）。10,000 字の上限より十分に短く切る。
- #272 の順 4（G 7881423538 の 5 節、B 7881428376 の受け）：役割の次の作業（`waits.py next <役割> --json`）から、主・次・予備の
  それぞれの先頭の READY を足す。table と並んで流し（2 つの糸。それぞれ TIMEOUT 秒）、合わせても設定の上限の内に収める。
  読めない時は「確かめられなかった」で、「作業が無い」とは書かない。各欄は MAX_FIELD 字で切る（コメントの文をそのまま流し込まない）。
- #328：`team.py line <cwd>` の 1 行（動いている規則と道具の版、pin・場所の写し・hook の写しのずれ。網を使わない）を、決まった文の
  すぐ後に足す。ほかの 2 つと並んで流す。`team.py models` が、会話の記録のこの行を読む。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

SETTINGS_TIMEOUT = 10                              # 秒。Claude の設定の SessionStart の hook の上限（研究のホストの実物、#1 7535839345）
TIMEOUT = 7                                        # 秒。設定の上限より 2 秒以上短く：超えると Claude が hook ごと打ち切り、決まった文も入らない
MAX_TABLE = 3000                                   # 表の文字の上限（文脈を大きくしない）
MAX_FIELD = 120                                    # 次の作業の 1 つの欄の字数の上限
PRIOS = ("主", "次", "予備")
SHOW = ("READY", "依存待ち", "RUNNING", "COMPUTING", "WAITING", "REVIEW", "BLOCKED", "FROZEN")
TITLE_HEAD = re.compile(r"\s*[【\[(（]?\s*([A-Z])(?![A-Za-z0-9])")   # 題の頭の役の字（K3 などの語は役と読まない）
TITLE_CHUNK, TITLE_MAX = 1 << 20, 16 << 20          # 記録の末から題を探す、1 回の読みと上限（バイト）

TEXT = """【正本から立ち上がる（基盤の hook。会話の始め・/clear・圧縮の後に毎回出す）】
この会話は、始まったか、空になったか、要約で置き換わった。会話の中だけで言われた指示・約束は残っていない前提で、仕事の前に次の正本を読む。
1. 研究のリポジトリの運用の規約 docs/operations.md：2 節の先頭の表の自分の役割の行（使命・成果・権限・してはならないこと）、6.1a 節（事故の扱い）、7 節（試験用のホストと研究のホストの守り）。
2. 自分の役割の記憶：自動の記憶の索引 MEMORY.md から、自分の役割の行と、それが指す記憶のファイル。
3. 自分のキュー：gh api "repos/<owner>/<repo>/issues?labels=owner:<役割>&state=open"（PR も出る。gh issue list は PR を出さない）と、needs:<役割> の物。
4. 未解決の指摘・承認の事項・合否の基準は、Issue・PR の本文とコメントにある（会話の中ではない）。承認は Issue のコメントの文（SHA-256・head を名指す物）だけを数える。
5. 大きい出力は、前もって絞って読む（基盤の tools/ops/ghview.py：要る欄と前回の後のコメントだけ）。"""


TEXT_TEAM = """【正本から立ち上がる（基盤の hook。会話の始め・/clear・圧縮の後に毎回出す）】
この会話は、始まったか、空になったか、要約で置き換わった。会話の中だけで言われた指示・約束は残っていない前提で、仕事の前に次の正本を読む。
1. 研究のリポジトリの docs/now.md（目的・成果物・区切り）。ユーザーの承認は docs/decisions.md に在る物だけを数える。
2. 体制の決まり {profile}/rules.md と、自分の役の札 {profile}/roles/<ID>.md（ID は会話の題の頭の字で、札が在る物だけ。分からなければ、何もせずにユーザーに 1 行で聞く）。
3. 自分の列：gh api "repos/<owner>/<repo>/issues?labels=owner:<id>&state=open"（id は小文字。PR も出る）と、needs:<id> の票。
4. 作業は {place}/session-<id> の中で行う（待ちの記録・モデルの照らしは、この場所の名で役を読む）。大きい出力は、前もって絞って読む（基盤の tools/ops/ghview.py）。"""


NOTE = ("- 状態が「まだ」「分からない」の待ちに依る作業・マージ・承認済みと見た実行は、始めない（起こす事と、依存を満たさない作業を"
        "行う事を分ける）。「済み」は表の時刻の GitHub の状態で、その後に替わり得る。書き手は 1 行目の役割の頭で読む"
        "（全ての役割が同じ GitHub の利用者：承認者の真正さは保証しない）。")


def role_of(cwd: str) -> tuple[str, str] | None:
    """cwd の中の session-<役割の 1 字> から (役割, 作業の場所)。無ければ None。"""
    parts = os.path.abspath(cwd or ".").split(os.sep)
    for i in range(len(parts) - 1, -1, -1):
        m = re.fullmatch(r"session-([a-z])", parts[i])
        if m:
            return m.group(1), os.sep.join(parts[:i]) or os.sep
    return None


def title_role(title: str) -> str:
    """題の頭の役の字（小文字）。無ければ ""。その役が在るかは、呼ぶ側が見る。"""
    m = TITLE_HEAD.match(title or "")
    return m.group(1).lower() if m else ""


def transcript_title(path: str) -> str:
    """会話の記録の、最後の題（型が custom-title・agent-name の行）。読めない・無い時は ""。本文の中の同じ字は読まない。"""
    try:
        with open(path, "rb") as f:
            end = pos = f.seek(0, os.SEEK_END)
            rest = b""
            while pos > 0 and end - pos < TITLE_MAX:
                n = min(TITLE_CHUNK, pos)
                pos -= n
                f.seek(pos)
                lines = (f.read(n) + rest).split(b"\n")
                rest = lines.pop(0) if pos > 0 else b""          # 先頭の切れた行は、次の読みにつなぐ
                for ln in reversed(lines):
                    if b'"custom-title"' not in ln and b'"agent-name"' not in ln:
                        continue
                    try:
                        d = json.loads(ln)
                    except ValueError:
                        continue
                    if isinstance(d, dict) and d.get("type") in ("custom-title", "agent-name"):
                        return str(d.get("customTitle") or d.get("agentName") or "")
    except (OSError, ValueError):
        pass
    return ""


def talk_role(cwd: str, title: str = "", transcript: str = "") -> tuple[str, str] | None:
    """(役割, 作業の場所)。新しい体制の場所では会話の題が先、読めなければ場所の名（role_of）。"""
    place = in_team(cwd)
    if place:
        r = title_role(title or (transcript_title(transcript) if transcript else ""))
        if r and os.path.isdir(os.path.join(place, f"session-{r}")):
            return r, place
    return role_of(cwd)


def text_for(cwd: str) -> str:
    """新しい体制の親の場所（.arh-team の印）の中なら、その文。ほかは今までの文。"""
    d = in_team(cwd)
    return TEXT if not d else TEXT_TEAM.format(place=d, profile=os.path.join(os.environ.get("ARH_TOOL", "/opt/arh-tool"), "profiles", "basilisk-cupy"))


def waits_table(cwd: str, run=subprocess.run, who: tuple[str, str] | None = None) -> str:
    who = who or role_of(cwd)
    if who is None:
        return ""
    role, work = who
    tool = os.path.join(os.environ.get("ARH_TOOL", "/opt/arh-tool"), "tools", "ops", "waits.py")
    head = f"\n\n【役割 {role.upper()} の待ちの今の状態（基盤の hook：waits.py table）】\n"
    try:
        p = run([sys.executable, "-I", tool, "--work", work, "table", role], capture_output=True, text=True,
                timeout=TIMEOUT, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return head + f"確かめられなかった（{TIMEOUT} 秒で打ち切った）。待ちは全て「分からない」として扱う。\n" + NOTE
    except OSError as e:
        return head + f"確かめられなかった（{type(e).__name__}）。待ちは全て「分からない」として扱う。\n" + NOTE
    if p.returncode != 0:
        return head + f"確かめられなかった（終了 {p.returncode}）。待ちは全て「分からない」として扱う。\n" + NOTE
    table = (p.stdout or "").strip()
    if len(table) > MAX_TABLE:
        table = table[:MAX_TABLE] + "\n（長いので切った：全ては waits.py table で）"
    return head + table + "\n" + NOTE


def _cut(x: object) -> str:
    s = "" if x is None else str(x)
    return s if len(s) <= MAX_FIELD else s[:MAX_FIELD] + "…（切った）"


def work_section(cwd: str, run=subprocess.run) -> str:
    """役割の主・次・予備の先頭の READY（#272 の順 4）。読めなければ「確かめられなかった」。"""
    who = role_of(cwd)
    if who is None:
        return ""
    role, work = who
    tool = os.path.join(os.environ.get("ARH_TOOL", "/opt/arh-tool"), "tools", "ops", "waits.py")
    head = f"\n\n【役割 {role.upper()} の次の作業（基盤の hook：waits.py next。#272）】\n"
    bad = f"。作業が無い、とは読まない：手で `waits.py next {role}` を流す。"
    try:
        p = run([sys.executable, "-I", tool, "--work", work, "next", role, "--json"], capture_output=True, text=True,
                timeout=TIMEOUT, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return head + f"確かめられなかった（{TIMEOUT} 秒で打ち切った）" + bad
    except OSError as e:
        return head + f"確かめられなかった（{type(e).__name__}）" + bad
    if p.returncode != 0:
        return head + f"確かめられなかった（終了 {p.returncode}）" + bad
    try:
        plan = json.loads(p.stdout or "")
        ready, counts = plan["ready"], plan["counts"]
        if not isinstance(ready, list) or not isinstance(counts, dict) or not all(isinstance(x, dict) for x in ready):
            raise TypeError("形")
    except (ValueError, KeyError, TypeError) as e:
        return head + f"確かめられなかった（{type(e).__name__}）" + bad
    out = []
    for pr in PRIOS:
        its = [x for x in ready if x.get("priority") == pr]
        if its:
            t = its[0]
            out.append(f"- {pr}：{_cut(t.get('id'))}（{_cut(t.get('goal'))}・完了＝{_cut(t.get('done_when')) or '―'}）"
                       + (f"。ほかに {len(its) - 1}" if len(its) > 1 else ""))
        else:
            out.append(f"- {pr}：READY は無い")
    out.append("- 内訳：" + "・".join(f"{k} {_cut(counts.get(k, '?'))}" for k in SHOW) + "（読んだ時の物。始める前に next で確かめる）")
    return head + "\n".join(out)


def in_team(cwd: str) -> str:
    """新しい体制の親の場所（.arh-team の印）の中なら、その場所。外なら ""。"""
    d = os.path.abspath(cwd or ".")
    while not os.path.isfile(os.path.join(d, ".arh-team")):
        if os.path.dirname(d) == d:
            return ""
        d = os.path.dirname(d)
    return d


def board(cwd: str, title: str = "", run=subprocess.run, transcript: str = "") -> str:
    """役に関わる「問題」と、始める票（plan.py --brief。#306）。役は talk_role（会話の題が先。#332）。読めなければ全役の分。"""
    who = talk_role(cwd, title, transcript)
    role = who[0] if who else ""
    tool = os.path.join(os.environ.get("ARH_TOOL", "/opt/arh-tool"), "tools", "ops", "plan.py")
    head = f"\n\n【{'役割 ' + role.upper() + ' の' if role else ''}問題と、始める票（基盤の hook：plan.py --brief）】\n"
    bad = "。無い、とは読まない：手で plan.py を流す。"
    try:
        p = run([sys.executable, "-I", tool, "--brief", *(["--role", role] if role else [])], capture_output=True, text=True, timeout=TIMEOUT,
                stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return head + f"確かめられなかった（{TIMEOUT} 秒で打ち切った）" + bad
    except OSError as e:
        return head + f"確かめられなかった（{type(e).__name__}）" + bad
    if p.returncode != 0 or not (p.stdout or "").strip():
        return head + f"確かめられなかった（終了 {p.returncode}）" + bad
    return head + "\n".join(_cut(ln) for ln in p.stdout.strip().splitlines()[:10])


def version_line(cwd: str, run=subprocess.run) -> str:
    """動いている版とずれの 1 行（team.py line。#328）。読めなければ「確かめられなかった」で、「ずれは無い」とは書かない。"""
    tool = os.path.join(os.environ.get("ARH_TOOL", "/opt/arh-tool"), "tools", "ops", "team.py")
    bad = "\n\n【版】確かめられなかった（{}）。ずれが無い、とは読まない。"
    try:
        p = run([sys.executable, "-I", tool, "line", cwd or "."], capture_output=True, text=True, timeout=TIMEOUT,
                stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return bad.format(f"{TIMEOUT} 秒で打ち切った")
    except OSError as e:
        return bad.format(type(e).__name__)
    first = ((p.stdout or "").strip().splitlines() or [""])[0]
    if p.returncode != 0 or not first.startswith("【版】"):
        return bad.format(f"終了 {p.returncode}")
    return "\n\n" + first[:600]


def sections(cwd: str, title: str = "", transcript: str = "") -> str:
    """待ちの表と次の作業を並んで読む（それぞれの異常は、それぞれの節に閉じる）。新しい体制の場所では、次の作業の代わりに board。"""
    def safe(fn, label):
        try:
            return fn(cwd)
        except Exception as e:                   # noqa: BLE001
            return f"\n\n【{label}】確かめられなかった（{type(e).__name__}）。" + ("待ちは全て「分からない」として扱う。\n" + NOTE
                                                                                 if label == "待ちの今の状態" else "ずれが無い、とは読まない。"
                                                                                 if label == "版" else "作業が無い、とは読まない。")
    try:
        who = talk_role(cwd, title, transcript)
    except Exception:                            # noqa: BLE001  読めなければ、場所の名で読む
        who = None
    table = (lambda c: waits_table(c, who=who)) if who and who != role_of(cwd) else waits_table
    with ThreadPoolExecutor(max_workers=3) as ex:
        v = ex.submit(safe, version_line, "版")
        a = ex.submit(safe, table, "待ちの今の状態")
        b = ex.submit(safe, (lambda c: board(c, title, transcript=transcript)) if in_team(cwd) else work_section, "次の作業")
        return v.result() + a.result() + b.result()


def output(extra: str = "", text: str = TEXT) -> dict:
    return {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text + extra}}


def main() -> int:
    transcript = ""
    try:
        d = json.load(sys.stdin)                 # 使うのは cwd・題・会話の記録の場所だけ（どの始まり方でも同じ文と表）
        transcript = str(d.get("transcript_path") or "") if isinstance(d, dict) else ""
        title = str(d.get("session_title") or "") if isinstance(d, dict) else ""
        cwd = d.get("cwd") if isinstance(d, dict) and isinstance(d.get("cwd"), str) else os.getcwd()
    except (ValueError, OSError):
        cwd, title = os.getcwd(), ""
    try:
        extra = sections(cwd, title, transcript)
    except Exception as e:                       # noqa: BLE001  どんな異常でも、立ち上がりを止めない
        extra = f"\n\n【待ちの今の状態】確かめられなかった（{type(e).__name__}）。待ちは全て「分からない」として扱う。\n" + NOTE
    print(json.dumps(output(extra, text_for(cwd)), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
