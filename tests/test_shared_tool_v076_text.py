"""docs/shared-tool-v076-user-text.md（共有の写しと pin を v0.7.4 から v0.7.6 に替える貼る文と、戻す文。v0.7.5 の中身と #272 の P0 を含む）の試験。

見る物：文は 2 つ（替える・戻す）で、違いは版の名だけ／最初のホストの確かめは v0.6.0 の文と 1 字も違わない／確かめが通った時だけ
`arh_env.py update --tag <版>` を 1 回呼び、確かめが外れた時は何も呼ばない（偽の arh_env.py で、呼ばれた引数を読む。本物の /opt に
触れない）／v0.7.4 から v0.7.6 で、門（arh/）と、研究のホストに置く hook の本体（session_start.py・no_wait.py）が変わらない（文の「替えないもの」の根拠）／
**混ざる期間**（#1 の F の決め）：替える前後で、古い版（v0.7.4）と新しい版の waits.py が、互いの待ちの記録を読める。
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import old_team  # noqa: E402,F401  前の役の文字の試験
import os
import re
import subprocess
import sys
import tempfile
import shutil
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOC = os.path.join(ROOT, "docs", "shared-tool-v076-user-text.md")
OLD = "e571b54275e515f830913d65d1b875c39848f728"                     # v0.7.4
NEW = "8ff41e131b3e6f04cd74ec5025127f285a38af5c"                                         # v0.7.6（タグの commit）
AE = '"$A/tools/ops/arh_env.py"'


def blocks(path=DOC):
    with open(path, encoding="utf-8") as f:
        return re.findall(r"^```\n(.*?)^```$", f.read(), re.S | re.M)


def guard_line():
    return blocks(os.path.join(ROOT, "docs", "shared-tool-v060-user-text.md"))[0].splitlines()[1]


def have(sha):
    return subprocess.run(["git", "-C", ROOT, "cat-file", "-e", sha + "^{commit}"], capture_output=True).returncode == 0


class V076TextTests(unittest.TestCase):
    def test_one_block_with_the_tag_and_no_rollback_block(self):
        """#280 E の要修正：update は下がる向きに替えないので、戻す文は渡さない（文書もそう書く）。"""
        b = blocks()
        self.assertEqual(len(b), 1)
        self.assertEqual(b[0].count("update --tag v0.7.6"), 1)
        with open(DOC, encoding="utf-8") as f:
            doc = f.read()
        self.assertIn("**戻す文はありません。**", doc)
        self.assertNotIn("v0.7.4 に戻す", doc)
        self.assertNotIn("戻す時だけ", doc)

    @unittest.skipUnless(have(OLD) and have(NEW), "版が手元の履歴に無い（浅い取得）")
    def test_update_refuses_to_go_down_in_both_versions(self):
        """戻す文が無い理由の照らし：貼る時の写し（v0.7.4）と替えた後の写し（v0.7.6）の update が、どちらも下がる向きで止まる。"""
        for rev in (OLD, NEW):
            src = subprocess.run(["git", "-C", ROOT, "show", f"{rev}:tools/ops/arh_env.py"], capture_output=True, text=True,
                                 check=True).stdout
            self.assertIn('if g("merge-base", "--is-ancestor", H, T)[0] != 0:', src, rev)
            self.assertIn("下がる向きの更新はしない", src, rev)

    def test_guard_is_the_v060_guard_letter_for_letter(self):
        g = guard_line()
        self.assertTrue(g.endswith("; then"))
        lines = blocks()[0].strip().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0], 'W="$HOME/work"; A=/opt/arh-tool')                    # v0.6.0 の文の 1 行目と同じ値
        self.assertTrue(lines[1].startswith(g[:-len("; then")] + " && python3 -I " + AE), lines[1][:200])

    def test_every_variable_is_defined_before_it_is_used(self):
        """#262 の C の要修正：守りの行は W・A を使う。文の中で、使う前に決めていない変数が無い事（HOME だけは端末の物）。"""
        for b in blocks():
            defined = {"HOME"}
            for line in b.strip().splitlines():
                used = set(re.findall(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)", line))
                self.assertEqual(used - defined - set(re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)=", line.split(";")[0])), set(),
                                 line[:120])
                defined |= set(re.findall(r"(?:^|;\s*)([A-Za-z_][A-Za-z0-9_]*)=", line))

    def run_text(self, which, guard_true):
        tmp = tempfile.mkdtemp(prefix="arh-v076-text-")
        self.addCleanup(shutil.rmtree, tmp, True)
        fake = os.path.join(tmp, "arh_env.py")
        log = os.path.join(tmp, "log")
        with open(fake, "w") as f:
            f.write(f"import sys\nopen({log!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\nprint('== 替えた：偽')\n")
        b = blocks()[which].strip()
        g = guard_line()[len("if "):-len("; then")]
        self.assertIn(g, b)
        b = b.replace(g, "true" if guard_true else "false", 1).replace(AE, fake, 1)
        self.assertNotIn("/opt/", b.replace("A=/opt/arh-tool", ""))
        p = subprocess.run(["bash", "-c", b], capture_output=True, text=True, timeout=60, env={"PATH": os.environ["PATH"], "HOME": tmp})
        calls = []
        if os.path.exists(log):
            with open(log) as f:
                calls = f.read().splitlines()
        return p.stdout, calls

    def test_update_is_called_once_with_the_tag_only_when_the_guard_passes(self):
        out, calls = self.run_text(0, True)
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0].endswith("update --tag v0.7.6"), calls)
        self.assertIn("--work", calls[0])
        out, calls = self.run_text(0, False)
        self.assertEqual(calls, [])
        self.assertIn("=== 止めた", out)

    @unittest.skipUnless(have(OLD) and have(NEW), "版が手元の履歴に無い（浅い取得）")
    def test_gate_and_hooks_do_not_change_between_the_versions(self):
        """門は変わらない。hook は session_start.py の替えと stop_check.py の足しだけで、どちらもこの文では /opt/arh-hooks に置かない。"""
        d = subprocess.run(["git", "-C", ROOT, "diff", "--stat", OLD, NEW, "--", "arh", "tools/ops/hooks/no_wait.py"],
                           capture_output=True, text=True).stdout
        self.assertEqual(d.strip(), "")
        names = subprocess.run(["git", "-C", ROOT, "diff", "--name-status", OLD, NEW, "--", "tools/ops/hooks"],
                               capture_output=True, text=True).stdout.split("\n")
        self.assertEqual(sorted(x for x in names if x), ["A\ttools/ops/hooks/stop_check.py", "M\ttools/ops/hooks/session_start.py"])
        for b in blocks():
            self.assertNotIn("arh-hooks", b)                                   # 貼る文は hook の写しに触れない
            self.assertNotIn("settings", b)


class MixedPeriodTests(unittest.TestCase):
    """混ざる期間（#1 の F の決め）：共有の写しを替える前後で、古い版（v0.7.4）と新しい版の waits.py が同じ待ちの記録を読む。
    古い版は git の履歴から一時の場所に出して読み込む（本物の /opt に触れない）。偽の gh は gh api の実物の鍵で作る。"""

    def setUp(self):
        if not have(OLD):
            self.skipTest("版が手元の履歴に無い（浅い取得）")
        import importlib.util
        import json as _json
        import sys as _sys
        self.json = _json
        self.tmp = tempfile.mkdtemp(prefix="arh-v076-mixed-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        mods = {}
        for tag, src in (("old", None), ("new", os.path.join(ROOT, "tools", "ops"))):
            d = os.path.join(self.tmp, tag)
            os.makedirs(d)
            for name in ("waits.py", "role.py", "verdict.py") + (() if src is None else ("work.py",)):
                if src is None:
                    body = subprocess.run(["git", "-C", ROOT, "show", f"{OLD}:tools/ops/{name}"], capture_output=True, text=True,
                                          check=True).stdout
                else:
                    with open(os.path.join(src, name), encoding="utf-8") as f:
                        body = f.read()
                with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                    f.write(body)
            saved = list(_sys.path)
            _sys.path.insert(0, d)
            for m in ("role", "verdict", "work"):
                _sys.modules.pop(m, None)
            spec = importlib.util.spec_from_file_location(f"waits_{tag}", os.path.join(d, "waits.py"))
            mods[tag] = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mods[tag])
            _sys.path[:] = saved
            for m in ("role", "verdict", "work"):
                _sys.modules.pop(m, None)
        self.old, self.new = mods["old"], mods["new"]
        self.work = os.path.join(self.tmp, "work")
        os.makedirs(self.work)
        self.comments = [{"id": 100, "body": "【B 総監督】頼み", "created_at": "2026-12-20T02:00:00Z",
                          "updated_at": "2026-12-20T02:00:00Z", "author_association": "OWNER"},
                         {"id": 101, "body": "【D 設計】B 100 への結果", "created_at": "2026-12-20T03:30:00Z",
                          "updated_at": "2026-12-20T03:30:00Z", "author_association": "OWNER"}]

    def run_(self, argv, **kw):
        path = argv[-1]
        if "/issues?state=open" in path:
            data = []
        elif path.endswith("comments?per_page=100"):
            data = self.comments
        else:
            data = {"state": "open"}
        return subprocess.CompletedProcess(argv, 0, self.json.dumps(data), "")

    def main(self, mod, *args, at="2026-12-20T03:00:00"):
        import datetime as _dt
        import io
        out = io.StringIO()
        t = _dt.datetime.fromisoformat(at).replace(tzinfo=_dt.timezone.utc)
        code = mod.main(["--work", self.work, *args], run=self.run_, out=out, now=lambda: t, env={}, home=self.tmp)
        return code, out.getvalue()

    def rows(self, mod, at):
        code, out = self.main(mod, "check", "--json", at=at)
        return code, {r["role"]: r for r in self.json.loads(out)}

    def test_old_reads_a_record_written_by_the_new_version(self):
        code, out = self.main(self.new, "set", "b", "ask", "ccd-two-phase#482", "--by", "d", "--after", "100",
                              "--decider", "f", "--due-hours", "4")
        self.assertEqual(code, 0, out)
        code, r = self.rows(self.old, "2026-12-20T04:00:00")
        self.assertEqual(code, 0)
        self.assertEqual(r["b"]["state"], "済んでいる（動かす）")       # 古い版は新しい欄を見ず、待ちの始まりの後の答えで読む
        code, r = self.rows(self.new, "2026-12-20T04:00:00")
        self.assertEqual(r["b"]["state"], "済んでいる（動かす）")
        self.assertEqual((r["b"]["decider"], r["b"]["due_hours"]), ("f", 4.0))

    def test_new_reads_a_record_written_by_the_old_version_the_same_way(self):
        for at_set, at_check in (("2026-12-20T03:00:00", "2026-12-20T04:00:00"), ("2026-12-20T03:40:00", "2026-12-20T04:00:00")):
            code, out = self.main(self.old, "set", "b", "ask", "ccd-two-phase#482", "--by", "d", at=at_set)
            self.assertEqual(code, 0, out)
            _, ro = self.rows(self.old, at_check)
            _, rn = self.rows(self.new, at_check)
            keep = ("role", "state", "kind", "on", "since", "targets", "queue")
            self.assertEqual({k: ro["b"].get(k) for k in keep}, {k: rn["b"].get(k) for k in keep}, at_set)
            self.assertEqual(rn["b"]["decider"], "b")                    # 欄の無い記録の判断者は、待ちを置いた役割


    def test_old_start_hook_reads_the_new_table(self):
        """替えた後も hook の写しは v0.7.4 の物：その始めの hook が、新しい写しの waits.py table を呼んで表を出す（GitHub を読まない形）。"""
        hook = os.path.join(self.tmp, "old_session_start.py")
        with open(hook, "w", encoding="utf-8") as f:
            f.write(subprocess.run(["git", "-C", ROOT, "show", f"{OLD}:tools/ops/hooks/session_start.py"], capture_output=True,
                                   text=True, check=True).stdout)
        os.makedirs(os.path.join(self.work, "session-d"))
        env = dict(os.environ, ARH_TOOL=ROOT)
        p = subprocess.run([sys.executable, "-I", hook], input=self.json.dumps({"cwd": os.path.join(self.work, "session-d")}),
                           capture_output=True, text=True, timeout=60, env=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        t = self.json.loads(p.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("【役割 D の待ちの今の状態", t)
        self.assertIn("待ちの記録が無い", t)
        self.assertNotIn("確かめられなかった", t)


if __name__ == "__main__":
    unittest.main()
