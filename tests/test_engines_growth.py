"""片側のエンジン（Claude・Codex）の形に依る行を増やさない試験（#394 段 1。数え方は docs/engine-commonize.md の 4 節）。

表は docs/engine-count.json（ファイルごとの [名の組の行数, 形の組の行数]）。数が減ったら、同じ PR で
`python3 tests/test_engines_growth.py --write` を流して表を直す。この命令は増えた数も書くが、元の版との比べで落ちる。

元の版は main。CI では origin から匿名で取り（深さ 1）、手元では refs/remotes/origin/main を読む（取りに行かない）。
読めなければ落ちる。元の版の数は、その版の木を今の数え方で数える（元の版の表は、許す場所・語・数える場所の比べに使う）。
表に無かった新しいファイルの当たりは、同じ変更で消えたファイルの当たりの行（前後の空白を除いて同じ字）で足りる時だけ通す。
docs/ の数は表に書くだけで、落ちる条件にしない（段 6 まで）。
"""
import collections
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TABLE = "docs/engine-count.json"
SELF = "tests/test_engines_growth.py"
BASE = "main"
DIRS = ["tools", "arh", "bin", "profiles", "experiments", ".github", "tests"]
# 段の中の * は 1 段だけに当たる。接ぎ手の試験は 1 つの名に決める。
ALLOW = ["tools/ops/engines/claude.py", "tools/ops/engines/codex.py", "profiles/*/engines.toml",
         "tests/test_engines_adapters.py", SELF]
GROUPS = ("name", "shape")
WORDS = {
    "name": r"claude anthropic opus sonnet haiku fable codex AGENTS\.md openai gpt-[0-9]".split(),
    # 1-7 の形の語から、両側で使う tmux・.jsonl・session_id を外した並び
    "shape": (r"hookSpecificOutput permissionDecision tool_name tool_input tool_response transcript_path "
              r"stop_hook_active hook_event_name SessionStart PreToolUse PostToolUse SubagentStop SubagentStart "
              r"UserPromptSubmit PreCompact rate_limits five_hour seven_day used_percentage isSidechain sessionId "
              r"cache_read_input_tokens cache_creation bypassPermissions permission-mode permission_mode "
              r"settings\.json settings\.local \.credentials stream-json output-format --resume --continue "
              r"--agents --effort --model additionalContext systemMessage subagent_type run_in_background "
              r"app-server thread/ turn/ config\.toml approval_policy sandbox_mode model_reasoning_effort "
              r"CODEX_HOME rollout").split(),
}


class Uncountable(Exception):
    """数えられない・比べられない。通さない。"""


def _env(env):
    if env is None:
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return dict(env, GIT_TERMINAL_PROMPT="0")


def _git(root, env, *args, data=None):
    try:
        r = subprocess.run(["git", "-C", root, *args], input=data, capture_output=True, env=_env(env), timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Uncountable(f"git {args[0]} を流せない：{type(e).__name__}")
    if r.returncode:
        raise Uncountable(f"git {' '.join(args[:3])} が失敗（終わり {r.returncode}）")
    return r.stdout


def _allowed(path):
    return any(re.fullmatch(re.escape(a).replace(r"\*", "[^/]+"), path) for a in ALLOW)


def _tree(root, env, dirs):
    """今の木（追っている物と、無視していない新しい物）の {道: 中身}。"""
    out = {}
    for raw in _git(root, env, "ls-files", "-z", "-co", "--exclude-standard", "--", *dirs).split(b"\0"):
        if not raw:
            continue
        path = os.fsdecode(raw)
        full = os.path.join(root, path)
        try:
            if os.path.islink(full):
                out[path] = os.fsencode(os.readlink(full))
            else:
                with open(full, "rb") as f:
                    out[path] = f.read()
        except FileNotFoundError:
            continue  # 消したが、まだ索引に在る
        except OSError as e:
            raise Uncountable(f"読めない：{path}（{type(e).__name__}）")
    if not out:
        raise Uncountable("数えるファイルが 1 枚も無い")
    return out


def _rev_tree(root, env, rev, dirs):
    entries = []
    for rec in _git(root, env, "ls-tree", "-r", "-z", rev, "--", *dirs).split(b"\0"):
        if rec:
            meta, path = rec.split(b"\t", 1)
            _mode, kind, sha = meta.split()
            if kind != b"blob":
                raise Uncountable(f"元の版に読めない物が在る：{os.fsdecode(path)}")
            entries.append((os.fsdecode(path), sha))
    blobs = _git(root, env, "cat-file", "--batch", data=b"".join(s + b"\n" for _, s in entries))
    out, at = {}, 0
    for path, _sha in entries:
        end = blobs.index(b"\n", at)
        size = int(blobs[at:end].split()[2])
        out[path] = blobs[end + 1:end + 1 + size]
        at = end + size + 2
    return out


def _hits(files):
    """{道: (名の組の当たりの行, 形の組の当たりの行)}。当たりの在るファイルだけ。2 値の字のファイルも数える。"""
    if not all(WORDS.get(g) and all(WORDS[g]) for g in GROUPS):
        raise Uncountable("語の並びが空")
    rxs = [re.compile("|".join(WORDS[g]).encode(), re.IGNORECASE) for g in GROUPS]
    out = {}
    for path, data in files.items():
        lines = data.split(b"\n")
        found = tuple([x.strip() for x in lines if rx.search(x)] for rx in rxs)
        if any(found):
            out[path] = found
    return out


def _counts(hits):
    return {p: [len(g) for g in h] for p, h in hits.items()}


def _rules():
    return {"dirs": DIRS, "allow": ALLOW, "words": WORDS}


def _load(text, where):
    try:
        t = json.loads(text)
        ok = (all(isinstance(t[k], list) for k in ("dirs", "allow")) and all(isinstance(t["words"][g], list) for g in GROUPS)
              and all(len(v) == 2 and all(type(n) is int for n in v) for v in t["files"].values()))
    except (ValueError, KeyError, TypeError, AttributeError):
        ok = False
    if not ok:
        raise Uncountable(f"{where}の表の形が読めない")
    return t


def _outside(files):
    return {p: d for p, d in files.items() if not _allowed(p)}


def dump(root, env=None):
    """今の木の表の字。"""
    files = _counts(_hits(_outside(_tree(root, env, DIRS))))
    docs = _counts(_hits({p: d for p, d in _tree(root, env, ["docs"] + DIRS).items()
                          if p.startswith("docs/") and p != TABLE}))
    one = lambda v: json.dumps(v, ensure_ascii=False)  # noqa: E731
    block = lambda d: "{\n" + ",\n".join(f"  {one(k)}: {one(d[k])}" for k in sorted(d)) + "\n }"  # noqa: E731
    head = {"about": f"作り直し：python3 {SELF} --write（値は [名の組の行数, 形の組の行数]。docs は見るだけ）", **_rules()}
    return "{\n" + "".join(f" {one(k)}: {one(v)},\n" for k, v in head.items()) + \
        f' "files": {block(files)},\n "docs": {block(docs)}\n}}\n'


def _against_base(root, env, ci, hits, tree):
    if ci:
        _git(root, env, "-c", "credential.helper=", "fetch", "--quiet", "--depth=1", "--no-tags", "origin",
             f"refs/heads/{BASE}")
        ref = "FETCH_HEAD"
    else:
        ref = f"refs/remotes/origin/{BASE}"
    rev = _git(root, env, "rev-parse", "--verify", f"{ref}^{{commit}}").decode().strip()
    bad = []
    present = _git(root, env, "ls-tree", "--name-only", rev, "--", TABLE, SELF).decode().split()
    if TABLE in present:
        base = _load(_git(root, env, "show", f"{rev}:{TABLE}"), "元の版")
        bad += [f"条件 4：許す場所が増えた：{a}" for a in ALLOW if a not in base["allow"]]
        bad += [f"条件 4：数える場所が減った：{d}" for d in base["dirs"] if d not in DIRS]
        bad += [f"条件 4：語が減った：{w}" for g in GROUPS for w in base["words"][g] if w not in WORDS[g]]
    elif SELF in present:
        raise Uncountable("元の版に試験は在るのに、表が無い")
    old_tree = _outside(_rev_tree(root, env, rev, DIRS))
    old = _hits(old_tree)
    # 消えたファイルの当たりの行は、新しいファイルへ移せる（1 行は 1 回だけ）
    pool = [collections.Counter(), collections.Counter()]
    for path, found in old.items():
        if path not in tree:
            for i in range(2):
                pool[i].update(found[i])
    for path in sorted(hits):
        for i, group in enumerate(GROUPS):
            new = hits[path][i]
            if path in old_tree:
                limit = len(old[path][i]) if path in old else 0
                if len(new) > limit:
                    bad.append(f"条件 4：元の版より増えた：{path} {group} {limit} -> {len(new)}")
            else:
                need = collections.Counter(new)
                if need - pool[i]:
                    bad.append(f"条件 4：新しいファイルに、移した物でない当たり：{path} {group} {len(new)}")
                pool[i] -= need
    return bad


def check(root, ci, env=None):
    """落ちる訳の並び。空なら通る。"""
    try:
        try:
            with open(os.path.join(root, TABLE), encoding="utf-8") as f:
                table = _load(f.read(), "今")
        except (OSError, UnicodeError) as e:
            raise Uncountable(f"表が読めない（{type(e).__name__}）")
        bad = [f"条件 5：表の {k} が試験と違う（--write で直す）" for k, v in _rules().items() if table[k] != v]
        tree = _outside(_tree(root, env, DIRS))
        hits = _hits(tree)
        real, listed = _counts(hits), table["files"]
        for path in sorted(set(real) | set(listed)):
            r, t = real.get(path, [0, 0]), listed.get(path)
            if t is None:
                bad.append(f"条件 2：表に無いファイルに当たり：{path} {r}")
                continue
            if any(a > b for a, b in zip(r, t)):
                bad.append(f"条件 1：表より多い：{path} 表 {t} 実物 {r}")
            if any(a < b for a, b in zip(r, t)):
                bad.append(f"条件 3：表が実物より多い（--write で減らす）：{path} 表 {t} 実物 {r}")
        return bad + _against_base(root, env, ci, hits, tree)
    except Uncountable as e:
        return [f"条件 5：{e}"]


class RealTreeTest(unittest.TestCase):
    def test_no_growth(self):
        ci = os.environ.get("GITHUB_ACTIONS") == "true" or os.environ.get("CI") == "true"
        self.assertEqual(check(ROOT, ci), [])


class MechanismTest(unittest.TestCase):
    """一時の場所の偽の木と、偽の元の置き場（ファイルの道）だけで流す。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.origin, self.root = os.path.join(tmp.name, "origin.git"), os.path.join(tmp.name, "work")
        os.mkdir(self.root)
        self.env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": tmp.name, "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_ALLOW_PROTOCOL": "file",
                    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "1+t@users.noreply.github.com",
                    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "1+t@users.noreply.github.com"}
        self.git("init", "-q", "--bare", self.origin)
        self.git("init", "-q")
        self.git("symbolic-ref", "HEAD", "refs/heads/main")
        self.git("remote", "add", "origin", self.origin)
        self.put("tools/a.py", "run claude\nPreToolUse\nplain\n")
        self.put("tools/b.py", "plain\n")
        self.table()
        self.publish()

    def git(self, *args):
        _git(self.root, self.env, *args)

    def put(self, path, text, mode="w"):
        full = os.path.join(self.root, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, mode) as f:
            f.write(text)

    def table(self):
        self.put(TABLE, dump(self.root, self.env))

    def publish(self):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "x")
        self.git("push", "-q", "origin", "main")

    def edit_base_table(self, change):
        with open(os.path.join(self.root, TABLE)) as f:
            now = f.read()
        t = json.loads(now)
        change(t)
        self.put(TABLE, json.dumps(t))
        self.publish()
        self.put(TABLE, now)

    def bad(self, ci=False):
        return check(self.root, ci, self.env)

    def assert_fails(self, condition, ci=False):
        bad = self.bad(ci)
        self.assertTrue(any(b.startswith(f"条件 {condition}：") for b in bad), bad)

    def test_unchanged_passes_both_ways(self):
        self.assertEqual(self.bad(), [])
        self.assertEqual(self.bad(ci=True), [])

    def test_added_line_fails_even_with_new_table(self):
        self.put("tools/a.py", "CLAUDE again\n", "a")  # 大文字でも数える
        self.assert_fails(1)
        self.table()
        self.assert_fails(4)
        self.assert_fails(4, ci=True)

    def test_new_file_and_binary_file(self):
        for text in ("transcript_path\n", "\0codex\n"):
            self.put("bin/new", "plain\n")
            self.table()
            self.put("bin/new", text)
            self.assert_fails(2)
            self.table()
            self.assert_fails(4)

    def test_shared_words_and_docs_are_not_counted(self):
        self.put("tools/b.py", "tmux x.jsonl session_id\n", "a")
        self.put("docs/x.md", "claude\n")
        self.assertEqual(self.bad(), [])

    def test_allowed_places_pass(self):
        for path in ("tools/ops/engines/claude.py", "tools/ops/engines/codex.py", "profiles/p/engines.toml",
                     "tests/test_engines_adapters.py", SELF):
            self.put(path, "claude PreToolUse\n")
        self.assertEqual(self.bad(), [])
        self.put("profiles/p/q/engines.toml", "claude\n")
        self.assert_fails(2)

    def test_move_needs_table_and_then_passes(self):
        os.makedirs(os.path.join(self.root, "arh"))
        self.git("mv", "tools/a.py", "arh/a.py")
        self.assert_fails(2)
        self.table()
        self.assertEqual(self.bad(), [])
        self.put("arh/a.py", "codex\n", "a")
        self.table()
        self.assert_fails(4)

    def test_copy_and_swap_to_other_lines_fail(self):
        self.put("tools/c.py", "run claude\n")
        self.table()
        self.assert_fails(4)  # 写し：元が残っている
        os.remove(os.path.join(self.root, "tools/a.py"))
        self.put("tools/c.py", "other codex\n")
        self.table()
        self.assert_fails(4)  # 消した行と違う当たり

    def test_table_only_increase_and_decrease(self):
        self.put(TABLE, dump(self.root, self.env).replace('"tools/a.py": [1, 1]', '"tools/a.py": [2, 1]'))
        self.assert_fails(3)
        self.table()
        self.put("tools/a.py", "plain\n")
        self.assert_fails(3)
        self.table()
        self.assertEqual(self.bad(), [])

    def test_allow_and_words_against_base(self):
        self.edit_base_table(lambda t: t["allow"].pop(0))
        self.assert_fails(4)
        self.table()
        self.publish()
        self.edit_base_table(lambda t: t["words"]["name"].append("other"))
        self.assert_fails(4)

    def test_base_without_table(self):
        os.remove(os.path.join(self.root, TABLE))
        self.publish()
        self.table()
        self.assertEqual(self.bad(), [])  # 初めて表を足す変更
        self.put("tools/a.py", "codex\n", "a")
        self.table()
        self.assert_fails(4)
        self.put(SELF, "x\n")
        os.remove(os.path.join(self.root, TABLE))
        self.publish()
        self.table()
        self.assert_fails(5)

    def test_unreadable_base(self):
        self.git("update-ref", "-d", "refs/remotes/origin/main")
        self.assert_fails(5)
        self.assertEqual(self.bad(ci=True), [])  # CI は自分で取る
        self.git("remote", "set-url", "origin", self.origin + ".none")
        self.assert_fails(5, ci=True)

    def test_uncountable(self):
        with unittest.mock.patch.dict(WORDS, {"shape": []}):
            self.assert_fails(5)
        os.remove(os.path.join(self.root, "tools/b.py"))
        os.makedirs(os.path.join(self.root, "tools/b.py"))  # ファイルとして読めない
        self.assert_fails(5)
        os.rmdir(os.path.join(self.root, "tools/b.py"))
        self.put(TABLE, "{}")
        self.assert_fails(5)
        os.remove(os.path.join(self.root, TABLE))
        self.assert_fails(5)


if __name__ == "__main__":
    if sys.argv[1:] == ["--write"]:
        text = dump(ROOT)
        with open(os.path.join(ROOT, TABLE), "w", encoding="utf-8") as f:
            f.write(text)
    else:
        unittest.main()
