"""接ぎ手 2 枚（tools/ops/engines/claude.py・codex.py）に、同じ試験を掛ける（#394 段 2。共通の決まりは docs/engine-commonize.md の 2 節）。

偽の一時の場所・偽の記録・偽の呼び出し（Source の run・call）だけを使う。本物の命令は、流そうとした時点で落ちる。
呼ぶ側が一覧の全部の接ぎ手の処理を数える所は、ここでは試していない（接ぎ手の側の「読めなければ Unknown」まで）。
"""
import glob
import inspect
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
import unittest.mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "ops"))
import engines  # noqa: E402

ENGINES = ("claude", "codex")
SESSION = "s1"
# 片側に無い関数と、呼ぶ引数。ここに無い組は、Missing を投げない事
MISSING = {
    "claude": set(),
    "codex": {"version", "own_session", "records_dir", "transcript", "transcripts", "records", "answer", "tokens",
              "observed", "helpers", "spent", "usage"},
}


def _forbidden(*args, **kw):
    raise AssertionError("本物の命令を流そうとした")


def _done(stdout="", returncode=0):
    return types.SimpleNamespace(stdout=stdout, stderr="", returncode=returncode)


def _public(module):
    return {n: f for n, f in vars(module).items()
            if not n.startswith("_") and inspect.isfunction(f) and f.__module__ == module.__name__}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        for name in ("run", "Popen"):
            p = unittest.mock.patch.object(subprocess, name, _forbidden)
            p.start()
            self.addCleanup(p.stop)

    def put(self, path, text):
        full = os.path.join(self.tmp, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as f:
            f.write(text)
        return full

    def each(self):
        """接ぎ手ごとの subTest。一覧が欠けた時に、0 回で通らない。"""
        self.assertEqual(engines.names(), ENGINES)
        for name in ENGINES:
            with self.subTest(engine=name):
                yield name, engines.get(name)


# ---------------------------------------------------------------- 一覧

class ListTest(Base):
    def setUp(self):
        super().setUp()
        engines.names.cache_clear()
        self.addCleanup(engines.names.cache_clear)

    def listed(self, text):
        engines.names.cache_clear()
        return unittest.mock.patch.object(engines, "PROFILE", self.put("engines.toml", text))

    def test_fixed_to_two(self):
        self.assertEqual(engines.names(), ENGINES)
        files = {os.path.basename(p)[:-3] for p in glob.glob(os.path.join(glob.escape(engines.HERE), "*.py"))}
        self.assertEqual(files - {"__init__"}, set(ENGINES))
        self.assertIs(engines.first(), engines.get(ENGINES[0]))

    def test_unlisted_name_stops(self):
        for name in ("other", "Claude", "__init__", "", "claude.py"):
            with self.subTest(name=name), self.assertRaises(engines.Unknown):
                engines.get(name)

    def test_name_only_added_to_list_stops(self):
        with self.listed('engines = ["claude", "codex", "other"]\n'):
            for call in (engines.names, lambda: engines.get("claude"), lambda: engines.get("other"), engines.first):
                with self.assertRaises(engines.Unknown):
                    call()

    def test_broken_list_stops(self):
        for text in ("", "engines = []\n", 'engines = "claude"\n', 'engines = ["claude", "claude"]\n',
                     'engines = ["../claude"]\n', "engines = [1]\n", "engines = [\n"):
            with self.subTest(text=text), self.listed(text), self.assertRaises(engines.Unknown):
                engines.names()
        engines.names.cache_clear()
        with unittest.mock.patch.object(engines, "PROFILE", os.path.join(self.tmp, "none")):
            with self.assertRaises(engines.Unknown):
                engines.names()


# ---------------------------------------------------------------- 並び（同じ名・同じ引数）と Missing

class ShapeTest(Base):
    def test_same_function_names(self):
        a, b = (set(_public(engines.get(n))) for n in ENGINES)
        self.assertEqual(a, b)

    def test_same_signatures(self):
        a, b = (_public(engines.get(n)) for n in ENGINES)
        self.assertTrue(set(a) & set(b))
        for name in sorted(set(a) & set(b)):
            with self.subTest(function=name):
                self.assertEqual(inspect.signature(a[name]), inspect.signature(b[name]))

    def test_own_name(self):
        for name, e in self.each():
            self.assertEqual(e.NAME, name)
            self.assertTrue(e.TITLE)

    def test_trouble_is_not_swallowed_by_common_excepts(self):
        for error in (engines.Missing, engines.Unknown):
            self.assertTrue(issubclass(error, engines.Trouble))
            self.assertFalse(issubclass(error, (OSError, ValueError)))

    def test_missing_raises_instead_of_empty_value(self):
        source = engines.Source(records=self.tmp, run=_forbidden, call=_forbidden)
        calls = {
            "version": (source,), "own_session": ({},), "records_dir": (self.tmp, self.tmp),
            "transcript": (source, SESSION), "transcripts": (source,), "records": (os.path.join(self.tmp, "x"),),
            "answer": ({},), "tokens": ({},), "observed": (source, SESSION), "helpers": (source,),
            "spent": (source, SESSION), "usage": (source, self.tmp),
        }
        self.assertEqual(set(calls), set().union(*MISSING.values()))
        for name, e in self.each():
            for function in sorted(MISSING[name]):
                with self.subTest(function=function):
                    with self.assertRaises(engines.Missing) as caught:
                        getattr(e, function)(*calls[function])
                    self.assertIn(f"{name} の {function}", str(caught.exception))


# ---------------------------------------------------------------- 処理

class ProcessTest(Base):
    ARGV = {
        "claude": (["claude"], ["claude", "remote-control"]),
        "codex": (["codex"], ["codex", "remote-control"]),
    }

    def proc(self, table):
        root = os.path.join(self.tmp, "proc")
        os.makedirs(root)
        for pid, argv in table.items():
            self.put(f"proc/{pid}/cmdline", "".join(a + "\0" for a in argv))
        return root

    def test_each_takes_only_its_own_with_same_shape(self):
        table = {1: self.ARGV["claude"][0], 2: self.ARGV["claude"][1], 3: self.ARGV["codex"][0],
                 4: self.ARGV["codex"][1], 5: ["sleep", "1"]}
        root = self.proc(table)
        os.symlink(self.tmp, os.path.join(root, "1", "cwd"))
        os.symlink(self.tmp, os.path.join(root, "3", "cwd"))
        want = {"claude": (1, 2), "codex": (3, 4)}
        for name, e in self.each():
            got = sorted(e.procs(root), key=lambda x: x["pid"])
            first, second = want[name]
            self.assertEqual(got, [
                dict(pid=first, argv=table[first], cwd=self.tmp, kind="session", engine=name),
                dict(pid=second, argv=table[second], cwd=None, kind="bridge", engine=name)])

    def test_unreadable_listing_stops(self):
        for _, e in self.each():
            with self.assertRaises(engines.Unknown):
                e.procs(os.path.join(self.tmp, "none"))


# ---------------------------------------------------------------- 会話・順番・モデル

class ConversationTest(Base):
    def listing(self, name, rows, broken=False):
        """偽の会話の一覧を返す Source。rows は (識別, 名)。broken は、末に形の分からない 1 件を足す。"""
        if name == "claude":
            data = [dict(sessionId=i, name=n, pid=7, cwd=self.tmp, status="idle") for i, n in rows]
            data += [dict(sessionId="bad")] if broken else []
            return engines.Source(run=lambda argv, **kw: _done(json.dumps(data)))

        def call(method, params):
            if method == "thread/loaded/list":
                return dict(data=[i for i, _ in rows] + (["bad"] if broken else []))
            names = dict(rows)
            i = params["threadId"]
            if i not in names:
                return dict(thread=dict(id=i))
            return dict(thread=dict(id=i, name=names[i], cwd=self.tmp, status=dict(type="idle")))
        return engines.Source(call=call)

    def test_sessions_same_shape(self):
        for name, e in self.each():
            got = e.sessions(self.listing(name, [("a", "x"), ("b", "")]), self.tmp)
            self.assertEqual([set(r) for r in got], [{"id", "name", "pid", "cwd", "state"}] * 2)
            self.assertEqual([(r["id"], r["name"], r["cwd"], r["state"]) for r in got],
                             [("a", "x", self.tmp, "idle"), ("b", "", self.tmp, "idle")])
            self.assertEqual([r["pid"] for r in got], [7, 7] if name == "claude" else [None, None])

    def test_sessions_broken_row_stops_and_keeps_seen(self):
        for name, e in self.each():
            with self.assertRaises(engines.Unknown) as caught:
                e.sessions(self.listing(name, [("a", "x")], broken=True), self.tmp)
            self.assertEqual([r["id"] for r in caught.exception.seen], ["a"])

    def test_sessions_unreadable_stops(self):
        def timeout(*args, **kw):
            raise subprocess.TimeoutExpired("fake", 1)

        def gone(*args, **kw):
            raise OSError("fake")

        sources = {
            "claude": [engines.Source(run=timeout), engines.Source(run=gone),
                       engines.Source(run=lambda *a, **k: _done("[]", returncode=1)),
                       engines.Source(run=lambda *a, **k: _done("not json")),
                       engines.Source(run=lambda *a, **k: _done("{}"))],
            "codex": [engines.Source(), engines.Source(call=timeout), engines.Source(call=gone),
                      engines.Source(call=lambda m, p: None), engines.Source(call=lambda m, p: {})],
        }
        for name, e in self.each():
            for n, source in enumerate(sources[name]):
                with self.subTest(case=n), self.assertRaises(engines.Unknown):
                    e.sessions(source, self.tmp)

    def history(self, name, states):
        """同じ順番の並びを、その製品の形で持つ Source。"""
        if name == "claude":
            lines = []
            for i, state in enumerate(states):
                lines.append(dict(type="user", uuid=f"t{i}", message=dict(content="問い")))
                reply = dict(type="assistant", message=dict(model="claude-x", stop_reason="end_turn"))
                if state == "done":
                    lines.append(reply)
                elif state == "rate_limit":
                    lines.append(dict(reply, isApiErrorMessage=True, error="rate_limit"))
                elif state == "stopped":
                    lines.append(dict(type="user", message=dict(content="[Request interrupted by user]")))
            self.put(f"records/{SESSION}.jsonl", "".join(json.dumps(x) + "\n" for x in lines))
            return engines.Source(records=os.path.join(self.tmp, "records"))
        shapes = {"done": dict(status="completed"), "stopped": dict(status="interrupted"), "open": dict(status="inProgress"),
                  "rate_limit": dict(status="failed", error=dict(codexErrorInfo="usageLimitExceeded"))}
        turns = [dict(shapes[s], id=f"t{i}") for i, s in enumerate(states)]
        return engines.Source(call=lambda method, params: dict(thread=dict(id=SESSION, turns=turns)))

    def test_turns_same_result(self):
        want = [dict(id="t0", state="done", error=None), dict(id="t1", state="error", error="rate_limit"),
                dict(id="t2", state="stopped", error=None), dict(id="t3", state="open", error=None)]
        for name, e in self.each():
            got = e.turns(self.history(name, ["done", "rate_limit", "stopped", "open"]), SESSION)
            self.assertEqual(got, want)

    def test_turns_unreadable_stops(self):
        sources = {
            "claude": [engines.Source(), engines.Source(records=os.path.join(self.tmp, "none"))],
            "codex": [engines.Source(), engines.Source(call=lambda m, p: {}),
                      engines.Source(call=lambda m, p: dict(thread=dict(id="other", turns=[]))),
                      engines.Source(call=lambda m, p: dict(thread=dict(id=SESSION, turns=[dict(id="t", status="?")])))],
        }
        for name, e in self.each():
            for n, source in enumerate(sources[name]):
                with self.subTest(case=n), self.assertRaises(engines.Unknown):
                    e.turns(source, SESSION)

    def test_same_model(self):
        for _, e in self.each():
            self.assertIs(e.same_model("m-1", "m-1"), True)
            self.assertIs(e.same_model("m-1", "m-2"), False)
            for want, got in (("", "m-1"), ("m-1", ""), (None, "m-1"), ("m-1", None), ("m-1", 1)):
                with self.subTest(want=want, got=got), self.assertRaises(engines.Unknown):
                    e.same_model(want, got)


# ---------------------------------------------------------------- 片側だけに在る読み（他方は上の Missing の試験）

class FreshHomeTest(Base):
    """新しいホーム：置き場が無い間は次の 1 手を言って止まり、会話の記録ができれば進む。壊れた置き場は別の字。"""

    def test_stops_until_the_first_session_then_goes_on(self):
        source = engines.Source(home=self.tmp)
        e = engines.get("claude")
        with self.assertRaises(engines.Unknown) as caught:
            e.helpers(source)
        self.assertIn("置き場が無い", str(caught.exception))
        self.put(f".claude/projects/-work/{SESSION}.jsonl", "")
        self.assertEqual(e.helpers(source), [])

    def test_a_broken_place_says_so(self):
        self.put(".claude/projects", "置き場でなくファイル")
        with self.assertRaises(engines.Unknown) as caught:
            engines.get("claude").helpers(engines.Source(home=self.tmp))
        self.assertIn("壊れているか読めない", str(caught.exception))


class OneSideReadableTest(Base):
    """MISSING に無い側は、読めない時に Missing でも空でもなく Unknown。"""

    def test_unreadable_stops(self):
        source = engines.Source(run=lambda *a, **k: _done("", returncode=1))
        calls = {
            "version": (source,), "own_session": ({},), "transcript": (engines.Source(), SESSION),
            "transcripts": (engines.Source(),), "observed": (engines.Source(records=self.tmp), SESSION),
            "helpers": (engines.Source(),), "spent": (engines.Source(records=self.tmp), SESSION),
            "usage": (source, self.tmp),
        }
        for name, e in self.each():
            for function, args in calls.items():
                if function in MISSING[name]:
                    continue
                with self.subTest(function=function), self.assertRaises(engines.Unknown):
                    getattr(e, function)(*args)


# ---------------------------------------------------------------- 壊れた記録・壊れた相手

class BrokenInputTest(Base):
    def claude(self):
        return engines.get("claude")

    def test_records_place_that_cannot_be_opened_stops(self):
        plain = self.put("plain", "")
        os.makedirs(os.path.join(self.tmp, "home"))
        sources = [engines.Source(records=os.path.join(self.tmp, "none")), engines.Source(records=plain),
                   engines.Source(home=os.path.join(self.tmp, "home"))]
        e = self.claude()
        for n, source in enumerate(sources):
            for function in ("helpers", "transcripts"):
                with self.subTest(case=n, function=function), self.assertRaises(engines.Unknown):
                    getattr(e, function)(source)

    def test_records_place_that_cannot_be_read_stops(self):
        # root で流すと権限の字では止まらないので、一覧の呼び出しを偽にする
        records = os.path.join(self.tmp, "records")
        helpers = os.path.join(records, SESSION, "subagents")
        self.put(f"records/{SESSION}/subagents/a.jsonl", "")
        real, e = os.listdir, self.claude()
        for denied in (records, helpers):
            def listdir(path, denied=denied):
                if path == denied:
                    raise PermissionError("fake")
                return real(path)

            for function in ("helpers", "transcripts"):
                with self.subTest(denied=denied, function=function), unittest.mock.patch.object(os, "listdir", listdir):
                    with self.assertRaises(engines.Unknown):
                        getattr(e, function)(engines.Source(records=records))

    def test_empty_records_place_is_empty(self):
        records = os.path.join(self.tmp, "records")
        os.makedirs(records)
        os.makedirs(os.path.join(self.tmp, "home", ".claude", "projects"))
        e = self.claude()
        for source in (engines.Source(records=records), engines.Source(home=os.path.join(self.tmp, "home"))):
            self.assertEqual(e.helpers(source), [])
            self.assertEqual(e.helpers(source, SESSION), [])
            self.assertEqual(e.transcripts(source), [])

    def test_usage_line_of_other_shape_stops(self):
        e = self.claude()
        for info in ("x", [1], dict(unifiedWindows="ab"), dict(unifiedWindows=1), dict(rateLimitType=[1])):
            line = json.dumps(dict(type="rate_limit_event", rate_limit_info=info))
            with self.subTest(info=info), self.assertRaises(engines.Unknown):
                e.usage(engines.Source(run=lambda *a, **k: _done(line)), self.tmp)


if __name__ == "__main__":
    unittest.main()
