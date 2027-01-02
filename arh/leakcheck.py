"""公開の前の漏えいの検査（#17。読み取りだけ）。

  python3 -m arh.leakcheck text [FILE|-]          投稿の前の本文（Issue・PR・コメント）
  python3 -m arh.leakcheck files PATH...           試験のログ・出力のファイル
  python3 -m arh.leakcheck push [--range A..B]     これから push するコミット（既定：どのリモートにも無いコミット）
  python3 -m arh.leakcheck pre-push                git の pre-push のフック（標準入力の ref の組を全て検査。枝・タグの名前、注釈つきタグの本文を含む）
  python3 -m arh.leakcheck history [--rev REV] [--max N]   公開済みの履歴（件数と種類だけ）
  python3 -m arh.leakcheck binary-hash FILE...      目で確かめた二進のファイルの SHA-256（許可の一覧に足すため）
  共通：--local FILE（禁止の値の一覧。既定 ~/.config/arh/leak-local.toml、無くてもよい）

規則は arh/leak_rules.toml（public。規則の形だけ）。禁止の値そのもの（ホスト名・作業の根のパスなど）は、
リポジトリの外のローカルの設定に置く：
    forbidden = ["<禁止の値>", ...]
    binary_allow = ["<目で確かめた二進のファイルの SHA-256>", ...]   # 二進のファイルの許可の一覧
ホストの名前（socket.gethostname）は、ローカルの設定が無くても検査する。ただし一般の語と同じ名前がありうるので、
アドレスの形（`@<ホスト名>`、`<ホスト名>.localdomain`・`.local`・`.lan`・`.internal`・`.home`）だけで検出する（規則 hostname）。

出力は、検出した場所（ファイル・行・コミットの短いハッシュ・欄）と規則の名前だけ。**検出した値を写さない。**
ファイルの名前・枝の名前そのものが規則に当たる場合は、場所の表示を「伏せた名前 n」にする。
誤りの文にも、ファイルの名前・git の出力・例外の中身を入れない。一時のファイルを作らない。
終了の状態：0 = 検出なし、1 = 検出あり、2 = 検査できない（規則・設定・git・ファイルの誤り）。
読み取りだけ：ファイル・リポジトリ・GitHub に書かない。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import tomllib
import zlib
from dataclasses import dataclass
from typing import Iterable

RULES_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "leak_rules.toml")
DEFAULT_LOCAL = "~/.config/arh/leak-local.toml"
MAX_FILE_BYTES = 20 << 20
MAX_BLOB_BYTES = 50 << 20        # これより大きい blob は検査できない（検出として止める）
DEFAULT_TIMEOUT = 300.0          # 検査の全体の時間の上限（秒）。超えたら検査できない（終了 2）
_DEADLINE: float | None = None


def _check_deadline() -> None:
    import time
    if _DEADLINE is not None and time.monotonic() > _DEADLINE:
        raise CheckError("時間の上限を超えた（検査できない。通さない）")


class CheckError(Exception):
    """検査できない（終了の状態 2）。"""


@dataclass(frozen=True)
class Rule:
    name: str
    rx: re.Pattern
    allow: tuple[re.Pattern, ...] = ()

    def hits(self, text: str) -> int:
        n = 0
        for m in self.rx.finditer(text):
            if not any(a.search(m.group(0)) for a in self.allow):
                n += 1
        return n


@dataclass(frozen=True)
class Finding:
    where: str
    rule: str

    def to_dict(self) -> dict[str, str]:
        return {"where": self.where, "rule": self.rule}


# ---------------------------------------------------------------- 規則と設定

def load_rules(path: str = RULES_PATH) -> list[Rule]:
    try:
        with open(path, "rb") as f:
            d = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise CheckError(f"規則を読めない（{type(e).__name__}）") from None
    if d.get("schema_version") != 1 or not isinstance(d.get("rule"), list) or not d["rule"]:
        raise CheckError("規則の形が違う")
    rules = []
    for i, r in enumerate(d["rule"]):
        if not isinstance(r, dict) or set(r) - {"name", "pattern", "allow"} or "name" not in r or "pattern" not in r:
            raise CheckError(f"規則 {i + 1} 番目の形が違う")
        try:
            rules.append(Rule(str(r["name"]), re.compile(r["pattern"]),
                              tuple(re.compile(a) for a in r.get("allow", []))))
        except re.error:
            raise CheckError(f"規則 {r['name']} の正規表現が誤り") from None
    return rules


def load_local(local: str | None) -> dict:
    """ローカルの設定（検査される側の外）。明示の指定のファイルが無ければ誤り、既定の場所に無ければ空。"""
    path = os.path.expanduser(local or DEFAULT_LOCAL)
    if not os.path.exists(path):
        if local:
            raise CheckError("指定のローカルの設定が無い")
        return {}
    try:
        with open(path, "rb") as f:
            d = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError):
        raise CheckError("ローカルの設定を読めない") from None
    if set(d) - {"forbidden", "binary_allow"}:
        raise CheckError("ローカルの設定に未知の項目がある")
    return d


def load_forbidden(local: str | None) -> list[str]:
    vals = load_local(local).get("forbidden", [])
    if not isinstance(vals, list) or not all(isinstance(v, str) for v in vals):
        raise CheckError("ローカルの設定の forbidden は文字列の一覧にする")
    return [v for v in vals if len(v) >= 3]


def load_binary_allow(local: str | None) -> set[str]:
    """目で確かめた二進のファイルの内容の SHA-256（ローカルの設定の binary_allow）。"""
    vals = load_local(local).get("binary_allow", [])
    if not isinstance(vals, list) or not all(isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v) for v in vals):
        raise CheckError("ローカルの設定の binary_allow は SHA-256（小文字の 16 進 64 字）の一覧にする")
    return set(vals)


# ---------------------------------------------------------------- 二進のファイル
# 方針：黙って通さない。(1) 内容の SHA-256 が許可の一覧（検査される側の外）にあれば通す。
# (2) PNG は、文字列を持ちうる塊（tEXt・zTXt・iTXt）を取り出して検査し、ほかの塊が画像の標準の塊だけなら通す。
# (3) gzip（研究の記録の .json.gz など）は展開して、中身を文として検査する。全ての部分の見出しの欄
#     （FEXTRA・FNAME・FCOMMENT）にも規則を当てる。見出しの形が違う・予約の旗も gz-not-checked。展開の大きさに上限を置き、壊れた・
#     途中で切れた・後ろに gzip でない物が付いた・上限を超えた・中身が二進のものは gz-not-checked（検出あり。通さない）。
# (4) それ以外は binary-not-checked（検出あり）。
BINARY_ALLOW: set[str] = set()
PNG_SIG = b"\x89PNG\r\n\x1a\n"
PNG_IMAGE_CHUNKS = {b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"gAMA", b"cHRM", b"sRGB", b"bKGD", b"pHYs",
                    b"sBIT", b"tIME", b"hIST"}   # sPLT は名前の欄（自由な文字列）を持つので含めない（C の軽微）
PNG_TEXT_MAX = 1 << 20   # 文字の塊の展開の上限（E の Minor 2）
PNG_TEXT_CHUNKS = {b"tEXt", b"zTXt", b"iTXt"}
GZ_SIG = b"\x1f\x8b"
GZ_TEXT_MAX = 64 << 20   # gzip の展開の上限（展開の爆弾で止まらない・メモリを使い切らない）
GZ_RULE = "gz-not-checked"


def _after_zlib(b: bytes) -> bytes:
    """zlib の圧縮データの終わりの後ろのバイト（展開の結果は捨てる）。壊れていれば全体を返す（生のまま検査）。"""
    d = zlib.decompressobj()
    try:
        d.decompress(b, 1 << 20)
        while d.unconsumed_tail:
            d.decompress(d.unconsumed_tail, 1 << 20)
    except zlib.error:
        return b
    return d.unused_data if d.eof else b


def _inflate(b: bytes) -> bytes:
    d = zlib.decompressobj()
    out = d.decompress(b, PNG_TEXT_MAX)
    if d.unconsumed_tail or not d.eof:
        raise ValueError("展開の上限を超えた・壊れている")
    return out


def png_texts(data: bytes) -> tuple[list[str], bytes] | None:
    """PNG の (文字列の塊の中身の一覧, 生のまま検査するバイト)。PNG でない・壊れている・知らない塊がある → None。
    生のまま検査するバイト = 画素の圧縮データ（IDAT）以外の塊の中身と、圧縮データの終わりの後ろに付いたバイト
    （圧縮データそのものは、偶然に規則の形になる並びがあるので検査しない）。"""
    if not data.startswith(PNG_SIG):
        return None
    pos, texts, raw, idat = len(PNG_SIG), [], [], []
    try:
        while pos < len(data):
            n = int.from_bytes(data[pos:pos + 4], "big")
            kind = data[pos + 4:pos + 8]
            body = data[pos + 8:pos + 8 + n]
            if len(body) != n:
                return None
            pos += 12 + n
            if kind in PNG_IMAGE_CHUNKS:
                if kind == b"IDAT":
                    idat.append(body)
                elif kind == b"IEND":
                    if pos != len(data):
                        return None
                    return texts, b"".join(raw) + _after_zlib(b"".join(idat))
                else:
                    raw.append(body)
                continue
            if kind not in PNG_TEXT_CHUNKS:
                return None
            key, _, rest = body.partition(b"\0")
            if kind == b"tEXt":
                text = rest
            elif kind == b"zTXt":
                text = _inflate(rest[1:])
            else:  # iTXt：圧縮の旗、方式、言語\0、訳した鍵\0、本文
                flag = rest[0]
                lang_rest = rest[2:].split(b"\0", 2)
                if len(lang_rest) != 3:
                    return None
                text = _inflate(lang_rest[2]) if flag else lang_rest[2]
            texts.append(key.decode("latin-1") + "\n" + text.decode("utf-8", "replace"))
    except (zlib.error, IndexError, ValueError):
        return None
    return None  # IEND が無い


def gzip_header_fields(member: bytes) -> list[bytes] | None:
    """1 つの部分の見出しの、自由な文字を持てる欄（FEXTRA・FNAME・FCOMMENT）の中身。形が違う・途中で切れた・
    予約の旗が立っていれば None（検査できない）。見出しの欄も規則を当てる（C の判定 PR #88 の重要）。"""
    if len(member) < 10 or not member.startswith(GZ_SIG) or member[2] != 8:
        return None
    flg, i, out = member[3], 10, []
    if flg & 0xE0:
        return None
    if flg & 0x04:                                   # FEXTRA：長さ（2 バイト）と中身
        if i + 2 > len(member):
            return None
        n = int.from_bytes(member[i:i + 2], "little")
        if i + 2 + n > len(member):
            return None
        out.append(member[i + 2:i + 2 + n])
        i += 2 + n
    for bit in (0x08, 0x10):                         # FNAME・FCOMMENT：NUL で終わる文字列
        if flg & bit:
            j = member.find(b"\0", i)
            if j < 0:
                return None
            out.append(member[i:j])
            i = j + 1
    if flg & 0x02 and i + 2 > len(member):           # FHCRC
        return None
    return out


def gunzip_text(data: bytes, limit: int | None = None) -> tuple[str | None, str, list[str]]:
    """gzip（複数の部分のつながりを含む）を上限つきで展開する。(中身の文 or None, 理由, 見出しの欄の文の一覧)。
    壊れた・途中で切れた・見出しの形が違う・後ろに gzip でない物がある・上限を超えた・中身が二進なら None。"""
    import zlib
    limit = GZ_TEXT_MAX if limit is None else limit
    out = bytearray()
    heads: list[str] = []
    rest = data
    while rest:
        if not rest.startswith(GZ_SIG):
            return None, "gzip の後ろに gzip でない物がある", heads
        fields = gzip_header_fields(rest)
        if fields is None:
            return None, "gzip の見出しの形が違う", heads
        # latin-1（全てのバイトを残す）と UTF-8（ASCII でない禁止の値を読む）の両方で検査する（C・E の判定 PR #88 の軽微）
        # 欄ごとに 1 つ（番号は欄の順）。規則の重なりは欄の中でまとめる
        heads += [f.decode("latin-1") + "\n" + f.decode("utf-8", "replace") for f in fields]
        d = zlib.decompressobj(16 + zlib.MAX_WBITS)
        buf = rest
        while buf:
            try:
                chunk = d.decompress(buf, limit + 1 - len(out))
            except zlib.error:
                return None, "壊れた gzip", heads
            out += chunk
            if len(out) > limit:
                return None, "展開の大きさが上限を超える", heads
            buf = d.unconsumed_tail
            _check_deadline()
        if not d.eof:
            return None, "途中で切れた gzip", heads
        rest = d.unused_data
    body = bytes(out)
    if b"\0" in body[:8192] or body.startswith(PNG_SIG) or body.startswith(GZ_SIG):
        return None, "中身が二進（入れ子は展開しない）", heads
    return body.decode("utf-8", "replace"), "", heads


def scan_binary(data: bytes, rules: list[Rule], where: str) -> list[Finding]:
    if hashlib.sha256(data).hexdigest() in BINARY_ALLOW:
        return []
    if data.startswith(GZ_SIG):
        text, _why, heads = gunzip_text(data)
        # 見出しの欄（FEXTRA・FNAME・FCOMMENT）には、展開できない場合も含めて規則を当てる
        out = [Finding(f"{where}:gz-header-{i}", r) for i, h in enumerate(heads, start=1)
               for r in sorted({f.rule for f in scan_text(h, rules, "x")})]
        if text is None:
            return out + [Finding(where, GZ_RULE)]
        return out + [Finding(f"{where}:gz:{f.where.rsplit(':', 1)[1]}", f.rule) for f in scan_text(text, rules, "x")]
    parsed = png_texts(data)
    if parsed is None:
        return [Finding(where, BINARY_RULE)]
    texts, raw = parsed
    out = []
    for i, t in enumerate(texts, start=1):
        out += [Finding(f"{where}:png-text-{i}", f.rule) for f in scan_text(t, rules, "x")]
    # 文字の塊以外の塊・圧縮データの後ろに生のまま入れた値にも規則を当てる（E の Minor 1）
    raw_rules = sorted({f.rule for f in scan_text(raw.decode("latin-1"), rules, "x")})
    out += [Finding(f"{where}:png-raw", r) for r in raw_rules]
    return out


def forbidden_rule(values: list[str]) -> Rule | None:
    """ローカルの禁止の値：大文字と小文字を区別した、**部分の一致**（前後の文字で打ち消されない）。"""
    if not values:
        return None
    alts = "|".join(re.escape(v) for v in sorted(set(values), key=len, reverse=True))
    return Rule("forbidden-value", re.compile(alts))


def hostname_rule(host: str | None = None) -> Rule | None:
    host = socket.gethostname() if host is None else host
    host = host.split(".")[0]
    if not host or host == "localhost" or not re.fullmatch(r"[A-Za-z0-9-]{1,63}", host):
        return None
    h = re.escape(host)
    return Rule("hostname", re.compile(
        rf"(?<=@){h}(?![A-Za-z0-9-])|(?<![A-Za-z0-9-]){h}\.(?:localdomain|local|lan|internal|home)\b", re.I))


# ---------------------------------------------------------------- 検査

def scan_text(text: str, rules: list[Rule], where: str) -> list[Finding]:
    out = []
    for i, line in enumerate(text.splitlines(), start=1):
        if i % 5000 == 0:
            _check_deadline()
        for r in rules:
            if r.hits(line):
                out.append(Finding(f"{where}:{i}", r.name))
    return out


def _shown_path(p: str) -> str:
    """出力に出すパス：作業の場所の下なら相対、外なら名前だけ（内部の絶対パスを出さない）。"""
    rel = os.path.relpath(os.path.abspath(p))
    return rel if not rel.startswith("..") else os.path.basename(p)


def scan_files(paths: Iterable[str], rules: list[Rule]) -> list[Finding]:
    out = []
    namer = Namer(rules)
    for n, p in enumerate(paths, start=1):
        try:
            if os.path.getsize(p) > MAX_FILE_BYTES:
                raise CheckError(f"{n} 番目のファイルが大きすぎる")
            with open(p, "rb") as f:
                data = f.read()
        except OSError:
            raise CheckError(f"{n} 番目のファイルを読めない") from None
        shown = namer.show(_shown_path(p), "")
        if _is_binary(data):
            out += scan_binary(data, rules, shown)
            continue
        out += scan_text(data.decode("utf-8", "replace"), rules, shown)
    return out + namer.found


def _git(args: list[str], cwd: str) -> str:
    return _git_bytes(args, cwd).decode("utf-8", "replace")  # UTF-8 でない内容も、置き換えて検査する


def _git_bytes(args: list[str], cwd: str) -> bytes:
    env = dict(os.environ, GIT_NO_REPLACE_OBJECTS="1", GIT_GRAFT_FILE=os.devnull)  # 送る実物の中身を読む
    try:
        p = subprocess.run(["git", *args], cwd=cwd, capture_output=True, timeout=300, env=env)
    except (OSError, subprocess.TimeoutExpired):
        raise CheckError("git を実行できない") from None
    if p.returncode != 0:
        raise CheckError(f"git {next((a for a in args if not a.startswith('-') and '=' not in a), '')} が失敗した")
    return p.stdout


AUTHOR_RULE = "commit-identity"
BINARY_RULE = "binary-not-checked"


class Namer:
    """場所の表示に使う名前。規則に当たる名前は伏せ、名前そのものの検出を記録する。"""

    def __init__(self, rules: list[Rule]):
        self.rules, self.hidden, self.found = rules, {}, []

    def show(self, name: str, where_prefix: str) -> str:
        hits = [r.name for r in self.rules if r.hits(name)]
        if not hits:
            return name
        if name not in self.hidden:
            self.hidden[name] = f"<伏せた名前 {len(self.hidden) + 1}>"
            for h in hits:
                self.found.append(Finding(f"{where_prefix}{self.hidden[name]}:name", h))
        return self.hidden[name]


def identity_findings(c: str, field: str, name: str, email: str, rules: list[Rule]) -> list[Finding]:
    """作者・コミッターの欄：アドレスは許可の一覧（noreply）だけ。名前・アドレスに禁止の値が無いこと。"""
    out = []
    email_rule = next((r for r in rules if r.name == "email"), None)
    ok_email = email_rule is not None and email_rule.hits(email) == 0 and bool(email_rule.rx.fullmatch(email))
    if not ok_email:
        out.append(Finding(f"commit {c}:{field}-email", AUTHOR_RULE))
    for r in rules:
        if r.name != "email" and (r.hits(name) or r.hits(email)):
            out.append(Finding(f"commit {c}:{field}", r.name))
    return out


EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


def _is_binary(data: bytes) -> bool:
    """中身で決める（検査される側の .gitattributes・差分の表示に依らない）。"""
    return b"\0" in data[:8192] or data.startswith(PNG_SIG) or data.startswith(GZ_SIG)


def _changed_blobs(c: str, cwd: str) -> dict[str, tuple[str, list[str | None]]]:
    """コミット c で変わったファイル：{パス: (新しい blob, [親ごとの古い blob（無ければ None）])}。
    `git diff-tree -r --no-renames -z <親> <c>` の生の出力（属性・textconv に依らない）を、親ごとに取る。
    根のコミットは空の木と比べる。マージは全ての親と比べ、どれかの親と同じ中身のファイルは除く
    （そのファイルはその親の側のコミットで検査される）。"""
    parents = _git(["rev-list", "--parents", "-n", "1", c], cwd).split()[1:] or [EMPTY_TREE]
    per_parent: list[dict[str, tuple[str, str | None]]] = []
    for par in parents:
        raw = _git_bytes(["diff-tree", "-r", "--no-renames", "-z", par, c], cwd).split(b"\0")
        seen: dict[str, tuple[str, str | None]] = {}
        k = 0
        while k + 1 < len(raw):
            meta, path = raw[k], raw[k + 1]
            k += 2
            if not meta.startswith(b":"):
                continue
            parts = meta[1:].decode().split()
            if len(parts) < 5:
                raise CheckError("差分の一覧の形が違う")
            _, new_mode, old_sha, new_sha, status = parts[:5]
            if status.startswith("D") or set(new_sha) == {"0"} or new_mode == "160000":
                continue  # 削除（中身は公開されない）・サブモジュール
            seen[path.decode("utf-8", "replace")] = (new_sha, None if set(old_sha) == {"0"} else old_sha)
        per_parent.append(seen)
    if len(parents) == 1:
        return {p: (n, [o]) for p, (n, o) in per_parent[0].items()}
    out: dict[str, tuple[str, list[str | None]]] = {}
    for path in set().union(*per_parent):
        new_sha = next(seen[path][0] for seen in per_parent if path in seen)
        olds = [seen[path][1] if path in seen else new_sha for seen in per_parent]
        if all(path in seen for seen in per_parent):  # 全ての親と違う = このマージで新しく入った中身
            out[path] = (new_sha, olds)
    return out


def _added_lines(new: bytes, olds: list[bytes | None]) -> list[tuple[int, str]]:
    """新しい中身の行のうち、どの親の中身にも無い行（行の番号つき）。差分は自前で取る（属性に依らない）。

    行の内容の出現の数を比べる（行の数に比例する時間。E の判定 761933a：差分の計算が 2 万行で終わらなかった）。
    ある内容の行が、新しい中身で親より多く出るとき、その多い分（後ろの出現）を「追加」とする。
    行の並べ替えだけの変更は追加と数えない（同じ内容は既に公開されている）。"""
    from collections import Counter
    nl = new.decode("utf-8", "replace").splitlines()
    added: set[int] | None = None
    for old in olds:
        oc = Counter([] if old is None else old.decode("utf-8", "replace").splitlines())
        seen: Counter = Counter()
        cur = set()
        for j, line in enumerate(nl):
            seen[line] += 1
            if seen[line] > oc[line]:
                cur.add(j)
        added = cur if added is None else added & cur
        _check_deadline()
    return [(j + 1, nl[j]) for j in sorted(added or ())]


def scan_commits(commits: list[str], rules: list[Rule], cwd: str) -> list[Finding]:
    out = []
    namer = Namer(rules)
    for c in commits:
        short = c[:7]
        meta = _git(["show", "-s", "--format=%an%x00%ae%x00%cn%x00%ce%x00%B", c], cwd)
        parts = meta.split("\0", 4)
        if len(parts) < 5:
            raise CheckError("コミットの情報を読めない")
        an, ae, cn, ce, body = parts
        out += identity_findings(short, "author", an, ae, rules)
        out += identity_findings(short, "committer", cn, ce, rules)
        out += [Finding(f"commit {short}:message:{f.where.rsplit(':', 1)[1]}", f.rule)
                for f in scan_text(body, rules, "m")]
        for path, (new_sha, old_shas) in sorted(_changed_blobs(c, cwd).items()):
            shown = namer.show(path, f"commit {short}:")
            _check_deadline()
            size = int(_git(["cat-file", "-s", new_sha], cwd).strip() or 0)
            if size > MAX_BLOB_BYTES:
                out.append(Finding(f"commit {short}:{shown}", "too-large-not-checked"))
                continue
            new = _git_bytes(["cat-file", "blob", new_sha], cwd)
            if _is_binary(new):
                out += scan_binary(new, rules, f"commit {short}:{shown}")
                continue
            olds = [None if o is None else _git_bytes(["cat-file", "blob", o], cwd) for o in old_shas]
            olds = [None if (o is not None and _is_binary(o)) else o for o in olds]
            for ln, line in _added_lines(new, olds):
                for r in rules:
                    if r.hits(line):
                        out.append(Finding(f"commit {short}:{shown}:{ln}", r.name))
    return out + namer.found


ZERO = "0" * 40


def pre_push(stdin_text: str, rules: list[Rule], cwd: str) -> list[Finding]:
    """pre-push のフックの標準入力（<local ref> <local sha> <remote ref> <remote sha>）の全ての組を検査する。"""
    out: list[Finding] = []
    namer = Namer(rules)
    commits: list[str] = []
    for i, line in enumerate(stdin_text.splitlines(), start=1):
        parts = line.split()
        if not parts:
            continue
        if len(parts) != 4 or not all(re.fullmatch(r"[0-9a-f]{40,64}", x) for x in (parts[1], parts[3])):
            raise CheckError(f"フックの入力の {i} 行目の形が違う")
        lref, lsha, rref, rsha = parts
        if set(lsha) == {"0"}:
            continue  # 削除の push
        for ref in (lref, rref):
            namer.show(ref, "ref:")
        depth = 0
        while _git(["cat-file", "-t", lsha], cwd).strip() == "tag":  # タグを指すタグも順にたどる（C の軽微）
            depth += 1
            if depth > 20:
                raise CheckError("タグのたどりが深すぎる")
            tag = _git(["cat-file", "-p", lsha], cwd)
            head, _, body = tag.partition("\n\n")
            m = re.search(r"^tagger (.*) <([^>]*)>", head, re.M)
            if m:
                out += identity_findings(lsha[:7], "tagger", m.group(1), m.group(2), rules)
            out += [Finding(f"tag {lsha[:7]}:message:{f.where.rsplit(':', 1)[1]}", f.rule)
                    for f in scan_text(body, rules, "m")]
            obj = re.search(r"^object ([0-9a-f]{40,64})$", head, re.M)
            if not obj:
                raise CheckError("タグの形が違う")
            lsha = obj.group(1)
        if _git(["cat-file", "-t", lsha], cwd).strip() != "commit":
            continue  # コミット以外を指すタグ（木・blob）：本文は上で検査した
        rng = [lsha, "--not", "--remotes"] if set(rsha) == {"0"} else [f"{rsha}..{lsha}"]
        for c in _git(["rev-list", "--reverse", *rng], cwd).split():
            if c not in commits:
                commits.append(c)
    return out + namer.found + scan_commits(commits, rules, cwd)


def unpushed(cwd: str, rng: str | None) -> list[str]:
    if rng:
        return _git(["rev-list", "--reverse", rng], cwd).split()
    return _git(["rev-list", "--reverse", "HEAD", "--not", "--remotes"], cwd).split()


def history(cwd: str, rev: str, max_n: int | None, rules: list[Rule]) -> dict:
    args = ["rev-list", rev] + ([f"--max-count={max_n}"] if max_n else [])
    commits = _git(args, cwd).split()
    found = scan_commits(commits, rules, cwd)
    by_rule: dict[str, int] = {}
    by_field: dict[str, int] = {}
    hit_commits = set()
    for f in found:
        by_rule[f.rule] = by_rule.get(f.rule, 0) + 1
        field = f.where.split(":", 1)[1].split(":")[0]
        kind = field if field in ("author", "committer", "author-email", "committer-email", "message") else "diff"
        by_field[kind] = by_field.get(kind, 0) + 1
        hit_commits.add(f.where.split(":")[0])
    return {"commits_checked": len(commits), "commits_with_findings": len(hit_commits),
            "findings_by_rule": dict(sorted(by_rule.items())), "findings_by_field": dict(sorted(by_field.items()))}


# ---------------------------------------------------------------- 入口

class _Parser(argparse.ArgumentParser):
    """引数の誤りの文に、引数の中身（値を含みうる）を出さない。"""

    def error(self, message):  # noqa: D401
        sys.stderr.write(json.dumps({"mode": None, "error": "引数の誤り（使い方は --help）"}, ensure_ascii=False) + "\n")
        raise SystemExit(2)


def main(argv: list[str] | None = None) -> int:
    p = _Parser(prog="leakcheck")
    p.add_argument("--local", help=f"禁止の値の一覧（既定 {DEFAULT_LOCAL}）")
    p.add_argument("--rules", default=RULES_PATH, help=argparse.SUPPRESS)
    p.add_argument("--repo", default=".", help="git のリポジトリ（push・pre-push・history）")
    p.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT,
                   help=f"検査の全体の時間の上限（秒。既定 {int(DEFAULT_TIMEOUT)}）。超えたら検査できない（終了 2）")
    p.add_argument("--allow-no-local", action="store_true",
                   help="push・pre-push で、ローカルの禁止の値の一覧が無くても検査を続ける（明示の指定だけ）")
    sub = p.add_subparsers(dest="mode", required=True, parser_class=_Parser)
    t = sub.add_parser("text")
    t.add_argument("file", nargs="?", default="-")
    fl = sub.add_parser("files")
    fl.add_argument("paths", nargs="+")
    ps = sub.add_parser("push")
    ps.add_argument("--range")
    sub.add_parser("pre-push")
    bh = sub.add_parser("binary-hash")
    bh.add_argument("paths", nargs="+")
    hs = sub.add_parser("history")
    hs.add_argument("--rev", default="--remotes")
    hs.add_argument("--max", type=int)
    try:
        a = p.parse_args(argv)
    except SystemExit as e:
        return int(e.code or 0)
    global _DEADLINE
    try:
        return _run(a)
    except CheckError as e:
        print(json.dumps({"mode": a.mode, "error": str(e)}, ensure_ascii=False), file=sys.stderr)
        return 2
    except Exception as e:  # 想定外の誤り：例外の中身（値を含みうる）を出さない
        print(json.dumps({"mode": a.mode, "error": f"想定外の誤り（{type(e).__name__}）"}, ensure_ascii=False),
              file=sys.stderr)
        return 2
    finally:
        _DEADLINE = None


def _run(a: argparse.Namespace) -> int:
    import time
    global _DEADLINE
    if a.timeout <= 0:
        raise CheckError("--timeout は正の数")
    _DEADLINE = time.monotonic() + a.timeout
    rules = load_rules(a.rules)
    forbidden = load_forbidden(a.local)
    global BINARY_ALLOW
    BINARY_ALLOW = load_binary_allow(a.local)
    if a.mode == "binary-hash":
        # 目で確かめた二進のファイルを許可の一覧に足すための値（ハッシュは秘密ではない。名前は伏せる規則に従う）
        namer = Namer(rules)
        res = []
        for n, p in enumerate(a.paths, start=1):
            try:
                with open(p, "rb") as f:
                    res.append({"file": namer.show(_shown_path(p), ""), "sha256": hashlib.sha256(f.read()).hexdigest()})
            except OSError:
                raise CheckError(f"{n} 番目のファイルを読めない") from None
        print(json.dumps({"mode": "binary-hash", "files": res}, ensure_ascii=False, indent=2))
        return 0
    for extra in (forbidden_rule(forbidden), hostname_rule()):
        if extra:
            rules.append(extra)
    note = (f"ローカルの禁止の値 {len(forbidden)} 件" if forbidden
            else "ローカルの禁止の値の一覧なし（ホストの名前と規則の形だけを検査した）")
    if not forbidden and a.mode in ("push", "pre-push") and not a.allow_no_local:
        # 公開の前の関門では、この計算機に固有の値の検査の未実施を「通す」にしない（R-SAFE-1）
        raise CheckError("ローカルの禁止の値の一覧が無い（--local で指定するか、--allow-no-local で明示して省く）")
    if a.mode == "text":
        if a.file == "-":
            text = sys.stdin.read()
        else:
            try:
                with open(a.file, encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except OSError:
                raise CheckError("本文のファイルを読めない") from None
        found = scan_text(text, rules, "text")
    elif a.mode == "files":
        found = scan_files(a.paths, rules)
    elif a.mode == "push":
        found = scan_commits(unpushed(a.repo, a.range), rules, a.repo)
    elif a.mode == "pre-push":
        found = pre_push(sys.stdin.read(), rules, a.repo)
    else:
        rep = history(a.repo, a.rev, a.max, rules)
        print(json.dumps({"mode": "history", "local_forbidden": note, **rep}, ensure_ascii=False, indent=2))
        return 1 if rep["commits_with_findings"] else 0
    print(json.dumps({"mode": a.mode, "local_forbidden": note, "findings": [f.to_dict() for f in found]},
                     ensure_ascii=False, indent=2))
    return 1 if found else 0


if __name__ == "__main__":
    # 推奨の起動：python3 -I <道具の絶対の場所>/arh/leakcheck.py …（時間の上限は --timeout。既定 300 秒）
    # （-I：カレントのディレクトリ・PYTHONPATH を読み込みの経路に入れない。検査される側が道具を差し替えられない）
    sys.exit(main())
