"""docs/shared-tool-v077-user-text.md（共有の写しと pin を v0.7.4 から v0.7.7 に替える貼る文。#280 の文の代わり）の試験。

見る物：貼る塊は 1 つで、前の文（v0.7.6）との違いは版の名だけ／最初のホストの確かめは v0.6.0 の文と 1 字も違わない／確かめが通った時だけ
`arh_env.py update --tag v0.7.7` を 1 回呼び、外れた時は何も呼ばない（偽の arh_env.py。本物の /opt に触れない）／版の間の差が、文の
「変わる物・替えないもの」の節のとおり／古い版のクローンのフックは formal/ を止め、新しい版は通す。
混ざる期間（古い版と新しい版の waits.py・始めの hook）の試験は、tests/test_shared_tool_v076_text.py が今の main の物で見ている。
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import old_team  # noqa: E402,F401  前の役の文字の試験
import os
import re
import subprocess
import tempfile
import shutil
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOC = os.path.join(ROOT, "docs", "shared-tool-v077-user-text.md")
OLD = "e571b54275e515f830913d65d1b875c39848f728"                     # v0.7.4
NEW = "2916d823ad92e815a05831581c13fa6a86835ee6"                     # v0.7.7（タグの commit）
AE = '"$A/tools/ops/arh_env.py"'


def blocks(path=DOC):
    with open(path, encoding="utf-8") as f:
        return re.findall(r"^```\n(.*?)^```$", f.read(), re.S | re.M)


def guard_line():
    return blocks(os.path.join(ROOT, "docs", "shared-tool-v060-user-text.md"))[0].splitlines()[1]


def have(sha):
    return subprocess.run(["git", "-C", ROOT, "cat-file", "-e", sha + "^{commit}"], capture_output=True).returncode == 0


class V077TextTests(unittest.TestCase):
    def test_one_block_with_the_tag_and_no_rollback_block(self):
        """#280 E の要修正：update は下がる向きに替えないので、戻す文は渡さない（文書もそう書く）。"""
        b = blocks()
        self.assertEqual(len(b), 1)
        self.assertEqual(b[0].count("update --tag v0.7.7"), 1)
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
        tmp = tempfile.mkdtemp(prefix="arh-v077-text-")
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
        self.assertTrue(calls[0].endswith("update --tag v0.7.7"), calls)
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

    def test_block_differs_from_the_previous_text_only_by_the_tag(self):
        old = blocks(os.path.join(ROOT, "docs", "shared-tool-v076-user-text.md"))
        self.assertEqual(blocks()[0].replace("v0.7.7", "v0.7.6"), old[0])

    @unittest.skipUnless(have(OLD) and have(NEW), "版が手元の履歴に無い（浅い取得）")
    def test_listed_changes_are_all_the_changes_in_the_shared_tool(self):
        """文の「変わる物」の節が、共有の道具の差（arh/ と tools/）を全て挙げている。"""
        names = subprocess.run(["git", "-C", ROOT, "diff", "--name-only", OLD, NEW, "--", "arh", "tools"],
                               capture_output=True, text=True, check=True).stdout.split()
        with open(DOC, encoding="utf-8") as f:
            doc = f.read()
        self.assertTrue(names)
        for n in names:
            self.assertTrue(n in doc or os.path.dirname(n) + "/" in doc, n)
        since = subprocess.run(["git", "-C", ROOT, "diff", "--name-only", "8ff41e131b3e6f04cd74ec5025127f285a38af5c", NEW, "--",
                                "arh", "tools/ops"], capture_output=True, text=True, check=True).stdout.split()
        self.assertEqual(since, ["tools/ops/research_hooks/g_pre_push.sh"])          # v0.7.6 の後に、自動で効く物はフックの 1 つだけ

    @unittest.skipUnless(have(OLD) and have(NEW), "版が手元の履歴に無い（浅い取得）")
    def test_the_hook_of_the_new_version_passes_formal_and_the_old_one_refuses(self):
        """本物の git と一時の bare のリポジトリで、2 つの版のフックを流す（門は偽。本物の /opt に触れない）。"""
        genv = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        genv.update({"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t-test", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t-test",
                     "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"})
        tmp = tempfile.mkdtemp(prefix="arh-v077-hook-")
        self.addCleanup(shutil.rmtree, tmp, True)

        def git(*a, cwd=tmp, check=True):
            return subprocess.run(["git", *a], cwd=cwd, env=genv, capture_output=True, text=True, check=check)
        gate = os.path.join(tmp, "gate")
        with open(gate, "w") as f:
            f.write("#!/bin/sh\ncat >/dev/null\n")
        os.chmod(gate, 0o755)
        got = {}
        for tag, rev in (("old", OLD), ("new", NEW)):
            bare, c = os.path.join(tmp, tag + ".git"), os.path.join(tmp, tag)
            git("init", "-q", "--bare", "-b", "main", bare)
            git("clone", "-q", bare, c)
            git("commit", "-q", "--allow-empty", "-m", "seed", cwd=c)
            git("push", "-q", "origin", "HEAD:main", cwd=c)
            git("fetch", "-q", "origin", cwd=c)
            src = subprocess.run(["git", "-C", ROOT, "show", f"{rev}:tools/ops/research_hooks/g_pre_push.sh"], capture_output=True,
                                 text=True, check=True).stdout
            self.assertGreater(src.count("/opt/arh-tool/arh/hooks/pre-push"), 0)
            hook = os.path.join(c, ".git", "hooks", "pre-push")
            with open(hook, "w") as f:
                f.write(src.replace("/opt/arh-tool/arh/hooks/pre-push", gate))
            os.chmod(hook, 0o755)
            for path in ("formal/a", ".github/workflows/formal.yml"):
                git("switch", "-q", "-C", "g/formal/t", "origin/main", cwd=c)
                os.makedirs(os.path.join(c, os.path.dirname(path)), exist_ok=True)
                with open(os.path.join(c, path), "w") as f:
                    f.write("x\n")
                git("add", "-A", cwd=c)
                git("commit", "-q", "-m", path, cwd=c)
                got[(tag, path)] = git("push", "-q", "origin", "refs/heads/g/formal/t:refs/heads/g/formal/t", cwd=c, check=False).returncode == 0
        self.assertEqual(got, {("old", "formal/a"): False, ("old", ".github/workflows/formal.yml"): False,
                               ("new", "formal/a"): True, ("new", ".github/workflows/formal.yml"): False})


if __name__ == "__main__":
    unittest.main()
