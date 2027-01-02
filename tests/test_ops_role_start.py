"""tools/ops/role_start.py の試験。偽の claude と偽の tmux だけを使う（本物の道は渡さない。道具に既定の道は無い）。"""
import fcntl
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TOOL = os.path.join(ROOT, "tools", "ops", "role_start.py")

# 偽の claude：agents --json は、置き場の list.json をそのまま出す。
GH = """#!%s
import sys, os, json, base64
state=os.environ.get('FIXTURE_MARK','none')
if state=='error':sys.exit(1)
if '/contents/' in sys.argv[2]:
    if state=='none':
        print(json.dumps(dict(status='404')))
        sys.exit(1)
    mark=dict(env='env-11111111' if state=='other' else 'env-00000000',gen=1)
    if state=='released':
        mark['released']=dict(at='now',snapshot='20261207T120000Z')
    print(json.dumps(dict(content=base64.b64encode(json.dumps(mark).encode()).decode(),sha='test')))
else:print('[]')
"""
CLAUDE = """#!%s
import os, sys
d = os.path.dirname(os.path.abspath(__file__))
if sys.argv[1:] != ['agents', '--json']:
    sys.exit(9)
sys.stdout.write(open(os.path.join(d, 'list.json')).read())
"""
# 偽の tmux：呼ばれた事を log に足し、ADD（役の頭の名の行の数）だけ一覧に足し、MODEL の応答 1 行の会話の記録を書く。
TMUX = """#!%s
import json, os, shlex, sys
d = os.path.dirname(os.path.abspath(__file__))
open(os.path.join(d, 'tmux.log'), 'a').write(json.dumps(sys.argv[1:]) + '\\n')
if os.environ.get('TMUX_FAIL'):
    sys.exit(1)
p = os.path.join(d, 'list.json')
rows = json.load(open(p))
role = sys.argv[sys.argv.index('-s') + 1][-1]
for _ in range(int(os.environ.get('ADD', '1'))):
    rows.append(dict(cwd=sys.argv[sys.argv.index('-c') + 1], name='【' + role + ' 偽】', pid=os.getppid()))
json.dump(rows, open(p, 'w'))
if os.environ.get('BREAK_SAVE'):
    record=os.path.join(d,'state',role+'.json')
    os.unlink(record)
    os.mkdir(record)
inner = shlex.split(sys.argv[-1])
model = os.environ.get('MODEL', inner[inner.index('--model') + 1])
if model:
    with open(os.path.join(d, 'transcripts', inner[inner.index('--session-id') + 1] + '.jsonl'), 'w') as f:
        f.write(json.dumps(dict(type='assistant', message=dict(model=model))) + '\\n')
"""


def dead_pid():
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def reader(parser_only=False):
    """道具の table。parser_only は、入口の断りを外した中の読み（入口の後ろの守りを確かめる用）。"""
    import re
    import runpy
    table = runpy.run_path(TOOL)["table"]
    if parser_only:
        table.__globals__["UNREADABLE"] = re.compile(r"(?!)")
        table.__globals__["misshapen"] = lambda text: 0
    return table


GATE = "表に読めない字が在る"


class RoleStartTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="arh-role-start-")
        self.addCleanup(shutil.rmtree, self.d, True)
        self.place, self.state = os.path.join(self.d, "team"), os.path.join(self.d, "state")
        os.makedirs(self.place)
        os.makedirs(os.path.join(self.d, "transcripts"))
        for name, text in (("gh", GH), ("claude", CLAUDE), ("tmux", TMUX)):
            path = os.path.join(self.d, name)
            with open(path, "w") as f:
                f.write(text % sys.executable)
            os.chmod(path, 0o755)
        self.listing([])
        self.decisions = os.path.join(self.d, "decisions.md")
        with open(self.decisions, "w", encoding="utf-8") as f:
            f.write("# 決め\n\n地の文。\n\n| 日付 | 決め | 元 |\n| --- | --- | --- |\n")
        self.rows(("役の起動：K", "100001"), ("役の起動：K", "100002"), ("役の起動：V", "100003"), ("ほかの承認", "100004"))

    def rows(self, *rows):
        with open(self.decisions, "a", encoding="utf-8") as f:
            f.write("".join(f"| 2027-01-01 | {w} | {n} |\n" for w, n in rows))

    def listing(self, rows):
        with open(os.path.join(self.d, "list.json"), "w") as f:
            json.dump(rows, f)

    def row(self, role, pid=None, cwd=None, name=None):
        return dict(cwd=cwd or self.place, name=name or f"【{role} 整備】", pid=pid or os.getpid())

    def record(self, role, pid):
        os.makedirs(self.state, exist_ok=True)
        with open(os.path.join(self.state, f"{role}.json"), "w") as f:
            json.dump(dict(pid=pid), f)

    def call(self, verb, role="K", approval="100001", mark_work=None, **env):
        p = subprocess.run([sys.executable, "-I", TOOL, verb, role, "--approval", approval, "--state", self.state,
                            "--place", self.place, "--claude", os.path.join(self.d, "claude"),
                            "--tmux", os.path.join(self.d, "tmux"), "--transcripts", os.path.join(self.d, "transcripts"),
                            "--decisions", self.decisions, "--wait", "1", *(["--mark-work",mark_work] if mark_work else [])],
                           capture_output=True, text=True, timeout=60, env={"PATH": self.d + ":/usr/bin:/bin", "HOME": self.d, **env})
        return p.returncode, p.stdout

    def launches(self):
        p = os.path.join(self.d, "tmux.log")
        if not os.path.exists(p):
            return 0
        with open(p) as f:
            return len(f.read().splitlines())

    def refused(self, verb="start", **kw):
        before = self.launches()
        code, out = self.call(verb, **kw)
        self.assertEqual((code, self.launches()), (2, before), out)
        return out

    def test_mark_lock(self):
        from pathlib import Path
        self.record("K",dead_pid())
        root=Path(self.d)/"authority"
        root.mkdir()
        with (root/".arh-writer.lock").open("a") as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            self.refused(mark_work=str(root))
        self.assertEqual(self.call("start",mark_work=str(root))[0],0)

    def test_contradictory_place(self):
        from pathlib import Path
        self.record("K",dead_pid())
        root=Path(self.d)/"authority"
        root.mkdir()
        (root/".arh-env").write_text("env-00000000")
        self.assertIn("--mark-work",self.refused("check",FIXTURE_MARK="this"))
        for name in (".arh-env",".arh-engine"):
            path=Path(self.place)/name
            path.write_text("env-11111111")
            for action in ("check","start"):
                self.assertIn("--mark-work",self.refused(action,mark_work=str(root),FIXTURE_MARK="this"))
            path.unlink()

    def test_remote_mark(self):
        self.record("K",dead_pid())
        from pathlib import Path
        root = Path(self.d)/"authority"
        root.mkdir()
        (root/".arh-env").write_text("env-00000000")
        self.refused(mark_work=str(root),FIXTURE_MARK="other")
        self.assertEqual(self.call("start",mark_work=str(root),FIXTURE_MARK="this")[0],0)
        self.assertEqual(self.launches(),1)

    def test_check_read_only(self):
        self.assertEqual(self.call("check")[0],0)
        self.assertFalse(os.path.exists(self.state))
        self.assertFalse(os.path.exists(os.path.join(self.place,".arh-writer.lock")))
        self.refused("check",FIXTURE_MARK="other")
        self.record("K",dead_pid())
        self.refused(FIXTURE_MARK="other")
        self.refused(FIXTURE_MARK="error")

    def test_after_launch_error(self):
        self.record("K",dead_pid())
        self.assertEqual(self.call("start",BREAK_SAVE="1")[0],3)
        self.assertEqual(self.launches(),1)

    def test_start_once(self):
        self.record("K", dead_pid())
        code, out = self.call("plan")
        self.assertEqual((code, self.launches()), (0, 0), out)
        self.assertIn("claude-sonnet-5-6", out)
        code, out = self.call("start")
        self.assertEqual((code, self.launches()), (0, 1), out)
        with open(os.path.join(self.state, "K.json")) as f:
            self.assertEqual(json.load(f)["seen"], ["claude-sonnet-5-6"])

    def test_duplicate(self):
        self.record("K", dead_pid())
        self.listing([self.row("K")])
        self.assertIn("一覧に在る", self.refused())
        self.listing([self.row("K", cwd="/elsewhere")])                    # 場所の外でも数える
        self.assertIn("一覧に在る", self.refused())

    def test_unknown_whether_stopped(self):
        self.assertIn("記録が無いか", self.refused())                      # 記録が無い
        self.record("K", os.getpid())
        self.assertIn("残っている", self.refused())                        # 処理が残る
        self.record("K", 0)
        self.assertIn("残っている", self.refused())
        self.record("K", dead_pid())
        self.listing([self.row("K", name="無名")])
        self.assertIn("分からない会話", self.refused())
        with open(os.path.join(self.d, "list.json"), "w") as f:
            f.write("not json")
        self.assertIn("一覧が読めない", self.refused())
        for bad in ({"name": "【K】"}, dict(cwd=self.place, name=5, pid=1)):
            self.listing([bad])
            self.assertIn("形の分からない行", self.refused())

    def hold(self):
        code, out = self.call("hold")
        self.assertEqual(code, 0, out)
        return out.split("（止め ")[1].split("）")[0]

    def test_held_role_needs_a_newer_release(self):
        self.record("K", dead_pid())
        self.rows(("役を戻す：K", "200001"), ("役を戻す：K（止め 00000000）", "200004"))     # 止める前の戻し
        good, self.decisions = self.decisions, os.path.join(self.d, "none.md")
        word = self.hold()                                                  # decisions の写しに依らず止まる
        self.decisions = good
        self.rows((f"役を戻す：K（止め {word}）", "200005"))
        again = self.hold()                                                 # 打ち直すと合図が替わる
        self.assertNotEqual(again, word)
        self.assertIn("わざと止めた", self.refused())
        for old in ("100002", "200001", "200004", "200005"):
            self.assertIn("承認の行が無い", self.refused("release", approval=old))
        word = again
        self.rows((f"役を戻す：K（止め {word}）", "200003"))
        self.assertEqual(self.call("release", approval="200003")[0], 0)
        self.assertIn("使った物", self.refused(approval="100001"))         # 止める前の起動の番号は使えない
        self.rows(("役の起動：K", "200002"))
        self.assertEqual(self.call("start", approval="200002")[0], 0)

    def test_hold_does_not_wait_for_the_lock(self):
        self.record("K", dead_pid())
        with open(os.path.join(self.state, "lock"), "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            self.hold()
        self.assertIn("わざと止めた", self.refused())

    def numbers(self):
        return {n for _, n in reader(parser_only=True)(self.decisions)}

    def test_rows_inside_fences_and_comments(self):
        self.record("K", dead_pid())
        with open(self.decisions, "a", encoding="utf-8") as f:
            f.write("```\n| 2027-01-01 | 役の起動：K | 400001 |\n```\n<!--\n| 2027-01-01 | 役の起動：K | 400002 |\n-->\n")
        for n in ("400001", "400002", "100001"):                # 読めない字が在れば、外の行も承認にしない
            self.assertIn(GATE, self.refused(approval=n))
        self.assertFalse(self.numbers() & {"400001", "400002"})

    def test_rows_touched_by_comments_and_nested_fences(self):
        row = "| 2027-01-01 | 役の起動：K | %s |"
        with open(self.decisions, "a", encoding="utf-8") as f:
            f.write("\n".join([row % "400003" + "<!-- 取り消し -->", "| 2027-01-01 | 役の起動：K<!-- 認めない --> | 400004 |",
                               "<!-- 前の", "行 --> " + row % "400005", "````", "```", row % "400006", "````",
                               "~~~", "```", row % "400007", "~~~", "```x``` は行内", row % "400008", "<!-- 閉じない",
                               row % "400009", ""]))
        self.assertIn("400008", self.numbers())                  # 中の読み：行内の字は囲みを開かない
        self.assertFalse(self.numbers() & {"400003", "400004", "400005", "400006", "400007", "400009"})

    def test_fence_delimiters_are_literal_inside_code(self):
        row = "| 2027-01-01 | 役の起動：K | %s |"
        with open(self.decisions, "a", encoding="utf-8") as f:
            f.write("\n".join(["```", "<!--", "```", "```", "-->", row % "600001", "```",
                               "```", "``` <!-- 注 -->", row % "600002", "```",
                               "    ```", "```", row % "600003", "```",
                               "~~~", "    ~~~", row % "600004", "~~~", row % "600005", ""]))
        self.assertFalse(self.numbers() & {"600001", "600002", "600003", "600004", "600005"})

    def test_unreadable_characters_refuse_every_row(self):
        from pathlib import Path
        self.record("K", dead_pid())
        clean = Path(self.decisions).read_text(encoding="utf-8")
        self.assertEqual(self.call("plan")[0], 0)
        table = reader()
        for bad in ("a < b", "<pre>", "```", "x ~~~", " 字下げ", "\t字下げ", "\u3000字下げ", "a\rb", "a\r", "a\vb", "a\fb",
                    "a\x1cb", "a\x85b", "a\u2028b", "a\u2029b"):
            with self.subTest(bad=repr(bad)):
                Path(self.decisions).write_bytes((clean + bad + "\n").encode())
                self.assertIn(GATE, self.refused("plan"))
                self.assertIn("11 行め", self.refused("plan"))
                self.assertIn(("役の起動：K", "100001"), table(self.decisions, True))   # 「使った」の側は止めずに拾う
        Path(self.decisions).write_text(clean + "| 2027-01-01 | 普通の `字` と ~~ は読める | 口頭 |\n", encoding="utf-8")
        self.assertEqual(self.call("plan")[0], 0)

    def test_release_uses_up_hidden_rows_too(self):
        from pathlib import Path
        self.record("K", dead_pid())
        word = self.hold()
        self.rows((f"役を戻す：K（止め {word}）", "200003"))
        clean = Path(self.decisions).read_text(encoding="utf-8")
        Path(self.decisions).write_text(clean + "| 2027-01-01 | 役の起動：K | 400010 |<!-- 保留 -->\n", encoding="utf-8")
        self.assertIn(GATE, self.refused("release", approval="200003"))
        Path(self.decisions).write_text(clean, encoding="utf-8")         # 隠れた行を消して、戻し直す
        self.assertIn("使った物", self.refused("release", approval="200003"))
        self.rows((f"役を戻す：K（止め {word}）", "200006"))
        self.assertEqual(self.call("release", approval="200006")[0], 0)
        self.rows(("役の起動：K", "400010"))                              # 後で同じ行が素で戻っても通らない
        self.assertIn("使った物", self.refused(approval="400010"))

    def test_release_stays_held_when_numbers_cannot_be_retired(self):
        self.record("K", dead_pid())
        word = self.hold()
        with open(self.decisions, "a", encoding="utf-8") as f:
            f.write("<\n")
        with open(os.path.join(self.state, "used"), "w") as f:            # 置き場がファイルなので、番号を書けない
            f.write("")
        code, out = self.call("release", approval="200004")
        self.assertNotEqual(code, 0, out)
        self.assertTrue(os.path.lexists(os.path.join(self.state, "K.hold")))

    def test_only_the_expected_file_shape_is_read(self):
        from pathlib import Path
        self.record("K", dead_pid())
        clean = Path(self.decisions).read_text(encoding="utf-8")
        head, rows = clean.split("\n| 日付", 1)
        rows = "\n| 日付" + rows
        self.assertEqual(self.call("plan")[0], 0)
        cases = [clean + "地の文\n", clean + "\n後ろの地の文\n", clean + "| a | b |\n", clean + "| a | b | c | \n", clean + rows,
                 rows, clean.replace("| --- | --- | --- |", "| --- | --- |"), head.rstrip("\n") + rows]
        cases += [head + c + " x\n" + rows for c in "-#|>+*=_:!{[]$"]             # 地の文の頭に使えない字
        cases += [head + line + "\n" + rows for line in ("\\ x", "1. x", "x $ x", "x [x] x")]
        for i, body in enumerate(cases):
            with self.subTest(i):
                Path(self.decisions).write_text(body, encoding="utf-8")
                self.assertIn("表の形が違う", self.refused("plan"))
        Path(self.decisions).write_text(clean + "| 2027-01-01 | `字` と $x$ の決め | 口頭 |\n\n", encoding="utf-8")
        self.assertEqual(self.call("plan")[0], 0)

    def test_release_is_refused_while_the_table_is_unreadable(self):
        self.record("K", dead_pid())
        word = self.hold()
        row = "| 2027-01-01 | 役の起動：K | %s |"
        with open(self.decisions, "a", encoding="utf-8") as f:
            f.write("\n".join(["<!-- " + row % "610001" + " -->",
                               "<!-- " + row % "610002", row % "610003" + " -->",
                               "| 2027-01-01 | 役の起動：K<!--", "注 --> | 610004 |",
                               "<!--", "注 --> " + row % "610005" + " <!-- 終 -->",
                               "| 2027-01-01 | 役を戻す：K（止め " + word + "） | 610006 |", ""]))
        self.assertIn(GATE, self.refused("release", approval="610006"))
        self.assertIn("わざと止めた", self.refused())
        seen = {n for _, n in reader()(self.decisions, True)}     # 「使った」の側の拾い方は前と同じ
        self.assertLessEqual({f"61000{i}" for i in range(1, 7)}, seen)

    def test_launch_arguments_and_bad_listing(self):
        self.record("K", dead_pid())
        with open(os.path.join(self.d, "list.json"), "w") as f:
            f.write("{}")
        self.assertIn("一覧が読めない", self.refused())
        os.remove(os.path.join(self.d, "list.json"))                        # claude が失敗で終わる
        self.assertIn("一覧が読めない", self.refused())
        self.listing([])
        self.assertEqual(self.call("start")[0], 0)
        with open(os.path.join(self.d, "tmux.log")) as f:
            argv = json.loads(f.readline())
        self.assertEqual(argv[:6], ["new-session", "-d", "-s", "crest-main-K", "-c", self.place])
        inner = shlex.split(argv[6])
        self.assertEqual([inner[i] for i in (1, 3, 5, 7, 9)],
                         ["--session-id", "--name", "--model", "--effort", "--remote-control"])

    def test_number_used_once(self):
        self.record("K", dead_pid())
        self.assertEqual(self.call("start")[0], 0)
        self.listing([])
        self.record("K", dead_pid())
        self.assertIn("使った物", self.refused())

    def test_approval_must_be_the_exact_row(self):
        self.record("K", dead_pid())
        with open(self.decisions, "a", encoding="utf-8") as f:
            f.write("| 2027-01-01 | 役の起動：K を取り消す | 300001 |\n| 2027-01-01 | 役の起動：K は認めない | 300002 |\n"
                    "| 2027-01-01 | 役の起動：K | 300003（取り消し） |\n| 2027-01-01 | 役の起動：K | 取り消し | 300004 |\n"
                    "役の起動：K | 300005 |\n")
        for n in ("100003", "100004", "300001", "300002", "300003", "300004", "300005", "999999", "", "abc"):
            self.refused(approval=n)
        self.assertFalse(os.path.exists(os.path.join(self.state, "used")))

    def test_after_start_checks(self):
        cases = (({"ADD": "0"}, "0 本"), ({"ADD": "2"}, "2 本"), ({"TMUX_FAIL": "1"}, "起こせたか"),
                 ({"MODEL": "claude-opus-5-6"}, "版が違う"), ({"MODEL": ""}, "版が読めない"))
        for env, words in cases:
            shutil.rmtree(self.state, True)
            self.listing([])
            self.record("K", dead_pid())
            code, out = self.call("start", **env)
            self.assertEqual(code, 3, (env, out))
            self.assertIn(words, out)
            self.listing([])
            self.assertIn("残っている", self.refused(approval="100002"))    # 分からないままは、次を起こさない

    def test_locked(self):
        self.record("K", dead_pid())
        with open(os.path.join(self.state, "lock"), "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            self.assertIn("ほかの起こし", self.refused())

    def test_adopt(self):
        self.refused("adopt")
        self.listing([self.row("K")])
        self.assertEqual(self.call("adopt")[0], 0)
        self.listing([])
        self.assertIn("残っている", self.refused())
        self.record("K", 0)                                                 # 版違いなどで「分からない」になった役
        self.listing([self.row("K")])
        self.assertIn("分からない", self.refused("adopt"))

    def test_no_bulk_and_no_stop(self):
        with open(TOOL, encoding="utf-8") as f:
            text = f.read()
        for bad in ("kill-session", "kill-server", "terminate(", ".kill()", '"all"', "archive"):
            self.assertNotIn(bad, text)


class ApprovalInvariants(unittest.TestCase):
    def test_legacy_and_consumption_bounds(self):
        import itertools
        import re
        import runpy
        from pathlib import Path
        api = runpy.run_path(TOOL)
        api["table"] = reader(parser_only=True)
        ROW = api["ROW"]
        def baseline(text):
            # 注の在った行には、消さずに印を残す
            text = re.sub(r"<!--.*?(-->|\Z)", lambda m: "\0" + "\n\0" * m[0].count("\n"), text, flags=re.S)
            rows, fence = [], ""
            for line in text.splitlines():
                mark = re.match(r"(\s*)(`{3,}|~{3,})(.*)", line)
                if fence:                                         # 閉じは、同じ字で開き以上の長さ、後ろに字が無い行
                    if mark and len(mark[1]) <= 3 and mark[2].startswith(fence) and not mark[3].strip("\0 \t"):
                        fence = ""
                    continue
                if mark and not (mark[2][0] == "`" and "`" in mark[3]):
                    fence = mark[2]
                    continue
                m = None if "\0" in line else ROW.fullmatch(line)
                if m:
                    rows.append((m[1], m[2]))
            return set(rows)

        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"rows"
            for i, (indent, fence, comment, sep) in enumerate(itertools.product(
                    ("", "   ", "    ", "\t"), ("", "```", "~~~"), ("", "<!--", "<!-- -->"),
                    ("\n","\v","\f","\x1c","\x1d","\x1e","\x85","\u2028","\u2029"))):
                text = "\n".join([indent+fence, comment, fence, "", "| 2027-01-01 | action | %06d |" % i,
                                 "-->", "| 2027-01-01 | other | 998877 |", ""])
                text = text.replace("action |", "action |"+sep if sep!="\n" else "action |")
                path.write_text(text)
                active = set(api["table"](path))
                with self.subTest(i=i):
                    self.assertLessEqual(active, baseline(text))
                    self.assertLessEqual(active, set(api["table"](path, True)))

    def test_ambiguous_indented_fence_only_removes_approvals(self):
        import runpy
        from pathlib import Path
        table = reader(parser_only=True)
        row = "| 2027-01-01 | action | 111111 |"
        before = "| 2027-01-01 | earlier | 222222 |"
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "rows"
            for opener in ("- item\n\n  ```", "- ```\n  x\n  ```", " ~~~\nx"):
                tick = "~~~" if "~" in opener else "```"
                path.write_text("\n".join([before, "", opener, tick, row, tick, ""]))
                with self.subTest(opener=opener):
                    self.assertEqual(table(path), [("earlier", "222222")])
                    self.assertIn(("action", "111111"), table(path, True))
            path.write_text("\n".join(["- item", "", "  ```", "  x", "", "  ```", "", row, ""]))
            self.assertEqual(table(path), [("action", "111111")])          # そろった字下げの囲みの後は、前のとおり読む


if __name__ == "__main__":
    unittest.main()
