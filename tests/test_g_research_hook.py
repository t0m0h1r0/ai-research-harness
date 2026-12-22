"""#266：G の研究のクローンの push の前のフックを版の管理に入れた物（tools/ops/research_hooks/g_pre_push.sh）と、
arh_env.py status --role g の確かめ（フックが版と同じか）の試験。

本物の git と一時の bare のリポジトリだけを使う（GitHub・本物の作業の場所・本物の漏えいの検査は使わない：漏えいの検査は、
入力を読んで 0 で終わる偽に替える）。既知の答えの行：許す場所は通り、`design/`・main・削除・巻き戻し・枝の場所の外は止まる。
"""
import io
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tools", "ops"))
import arh_env as AE  # noqa: E402

HOOK = os.path.join(ROOT, "tools", "ops", "research_hooks", "g_pre_push.sh")
LEAK_LINE = "LEAK=/opt/arh-tool/arh/hooks/pre-push\n"          # 版のフックの、門の決まった場所の行
GENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
GENV.update({"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t-test", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t-test",
             "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"})


def git(*a, cwd, check=True):
    p = subprocess.run(["git", *a], cwd=cwd, env=GENV, capture_output=True, text=True)
    if check and p.returncode != 0:
        raise AssertionError("git %s: %s" % (" ".join(a), p.stderr))
    return p


class _HookBase(unittest.TestCase):
    """版のフックを本物の git の push で流す（先は一時の bare のリポジトリ）。準備だけ（試験は下の 2 つの組）。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="arh-ghook-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.bare = os.path.join(self.tmp, "origin.git")
        git("init", "-q", "--bare", "-b", "main", self.bare, cwd=self.tmp)
        seed = os.path.join(self.tmp, "seed")
        git("clone", "-q", self.bare, seed, cwd=self.tmp)
        os.makedirs(os.path.join(seed, "docs", "notes"))
        with open(os.path.join(seed, "docs", "notes", "README.md"), "w") as f:
            f.write("x\n")
        git("add", "-A", cwd=seed)
        git("commit", "-q", "-m", "seed", cwd=seed)
        git("push", "-q", "origin", "main", cwd=seed)
        self.c = os.path.join(self.tmp, "clone")
        git("clone", "-q", self.bare, self.c, cwd=self.tmp)
        self.leak = os.path.join(self.tmp, "leak-fake")
        with open(self.leak, "w") as f:
            f.write("#!/bin/sh\ncat >/dev/null\nexit 0\n")
        os.chmod(self.leak, 0o755)
        self.install_hook(self.leak)

    def install_hook(self, leak):
        """版のフックを試験のクローンに置く。門（漏えいの検査）の決まった場所の 1 行だけを、試験の偽の場所に書き換える
        （#266 E の ③：版のフックは環境の変数の入口を持たないので、試験は写しの中の既定の場所を書き換える）。"""
        with open(HOOK, encoding="utf-8") as f:
            src = f.read()
        self.assertEqual(src.count(LEAK_LINE), 1)
        hp = os.path.join(self.c, ".git", "hooks", "pre-push")
        with open(hp, "w", encoding="utf-8") as f:
            f.write(src.replace(LEAK_LINE, "LEAK=%s\n" % leak, 1))
        os.chmod(hp, 0o755)

    def push(self, *refspec):
        return subprocess.run(["git", "push", "-q", "origin", *refspec], cwd=self.c, env=GENV, capture_output=True, text=True)

    def branch_with(self, name, path, base="origin/main"):
        git("switch", "-q", "-C", name, base, cwd=self.c)
        full = os.path.join(self.c, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "a") as f:
            f.write("y\n")
        git("add", "-A", cwd=self.c)
        git("commit", "-q", "-m", path, cwd=self.c)



class HookTests(_HookBase):
    """既知の答え：調査の文書は通り、design/・main・削除・巻き戻し・枝の場所の外・漏えいの検査の無い時は止まる。"""

    def test_survey_doc_passes(self):
        self.branch_with("g/s", "docs/notes/172_external_survey_part4.md")
        p = self.push("refs/heads/g/s:refs/heads/g/s")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(git("ls-remote", "--heads", self.bare, "g/s", cwd=self.tmp).stdout.count("g/s"), 1)

    def test_design_file_is_refused(self):
        self.branch_with("g/d", "design/640_g1_internal_index.md")
        p = self.push("refs/heads/g/d:refs/heads/g/d")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("承認された場所の外", p.stderr)
        self.assertEqual(git("ls-remote", "--heads", self.bare, "g/d", cwd=self.tmp).stdout, "")

    def test_main_is_refused(self):
        self.branch_with("g/m", "docs/notes/172_external_survey_part4.md")
        p = self.push("refs/heads/g/m:refs/heads/main")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("g/ 以外の枝", p.stderr)

    def test_delete_and_force_are_refused(self):
        self.branch_with("g/f", "docs/notes/172_external_survey_part4.md")
        self.assertEqual(self.push("refs/heads/g/f:refs/heads/g/f").returncode, 0)
        p = self.push(":refs/heads/g/f")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("枝を消さない", p.stderr)
        self.branch_with("g/f", "docs/notes/172_external_survey_part5.md")      # origin/main から作り直す＝巻き戻し
        p = self.push("+refs/heads/g/f:refs/heads/g/f")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("巻き戻し", p.stderr)

    def test_ops_branch_has_its_own_places(self):
        self.branch_with("g/ops/work", "tools/ops/x.py")
        self.assertEqual(self.push("refs/heads/g/ops/work:refs/heads/g/ops/work").returncode, 0)
        self.branch_with("g/ops/work", "docs/notes/172_external_survey_part4.md", base="g/ops/work")
        p = self.push("refs/heads/g/ops/work:refs/heads/g/ops/work")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("承認された場所の外", p.stderr)

    def test_formal_branch_has_its_own_places(self):
        """研究 #684：g/formal/ の枝だけに formal/。ほかの枝・ほかの場所は、足した後も止まる。"""
        ok = ("formal/lean-toolchain", "formal/CrestFormal/Deep/T.lean", "formal/ci/formal.yml")
        for i, path in enumerate(ok):
            with self.subTest(path=path):
                self.branch_with(f"g/formal/ok{i}", path)
                p = self.push(f"refs/heads/g/formal/ok{i}:refs/heads/g/formal/ok{i}")
                self.assertEqual(p.returncode, 0, p.stderr)
        refused = [("g/formal/no", x) for x in ("docs/operations.md", ".github/workflows/tests.yml", ".github/workflows/formal.yml",
                                                ".github/formal/x", "basilisk_cupy/x.py", "tools/ops/x.py", "formal.py",
                                                "formalx/a", "design/formal/a", "docs/notes/172_external_survey_part4.md",
                                                "tests/test_ops_x.py", ".gitignore", "pyproject.toml")]
        refused += [(b, x) for b in ("g/formal", "g/formalx/a", "g/x/formal/a", "g/ops/work") for x in ("formal/a", "formal/ci/formal.yml")]
        for branch, path in refused:
            with self.subTest(branch=branch, path=path):
                git("switch", "-q", "--detach", "origin/main", cwd=self.c)
                for b in git("for-each-ref", "--format=%(refname:short)", "refs/heads/g", cwd=self.c).stdout.split():
                    git("branch", "-D", b, cwd=self.c)
                self.branch_with(branch, path)
                p = self.push(f"refs/heads/{branch}:refs/heads/{branch}")
                self.assertNotEqual(p.returncode, 0)
                self.assertIn("承認された場所の外", p.stderr)

    def test_formal_branch_cannot_reach_main_or_be_deleted(self):
        self.branch_with("g/formal/a", "formal/a")
        self.assertIn("g/ 以外の枝", self.push("refs/heads/g/formal/a:refs/heads/main").stderr)
        self.assertEqual(self.push("refs/heads/g/formal/a:refs/heads/g/formal/a").returncode, 0)
        self.assertIn("枝を消さない", self.push(":refs/heads/g/formal/a").stderr)
        self.branch_with("g/formal/a", "formal/b")
        self.assertIn("巻き戻し", self.push("+refs/heads/g/formal/a:refs/heads/g/formal/a").stderr)

    def test_missing_leak_hook_stops(self):
        self.branch_with("g/l", "docs/notes/172_external_survey_part4.md")
        self.install_hook(os.path.join(self.tmp, "nowhere"))
        p = self.push("refs/heads/g/l:refs/heads/g/l")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("漏えいの検査のフックが無い", p.stderr)

    def test_environment_cannot_replace_the_gate(self):
        """#266 E の ③ の反例：環境の変数 ARH_LEAK_HOOK に「通す偽」を置いても、版のフックは決まった場所の門を流す。
        ここでは決まった場所の門を「止めて、呼ばれた事を書く偽」にして、push が止まり、その門が呼ばれた事を見る。"""
        gate = os.path.join(self.tmp, "gate-refuses")
        mark = os.path.join(self.tmp, "gate-called")
        with open(gate, "w") as f:
            f.write("#!/bin/sh\ncat >/dev/null\necho x > %s\nexit 1\n" % mark)
        os.chmod(gate, 0o755)
        self.install_hook(gate)
        self.branch_with("g/e", "docs/notes/172_external_survey_part4.md")
        env = dict(GENV, ARH_LEAK_HOOK=self.leak)                  # 通す偽（入口が在れば、門が外れる）
        p = subprocess.run(["git", "push", "-q", "origin", "refs/heads/g/e:refs/heads/g/e"], cwd=self.c, env=env,
                           capture_output=True, text=True)
        self.assertNotEqual(p.returncode, 0)
        self.assertTrue(os.path.exists(mark), "決まった場所の門が呼ばれていない")
        self.assertEqual(git("ls-remote", "--heads", self.bare, "g/e", cwd=self.tmp).stdout, "")

    def test_versioned_hook_has_no_environment_entry_for_the_gate(self):
        with open(HOOK, encoding="utf-8") as f:
            src = f.read()
        self.assertNotIn("ARH_LEAK_HOOK", src)
        self.assertEqual(src.count(LEAK_LINE), 1)
        self.assertEqual(src.count('"$LEAK"'), 2)                   # 在るかの確かめと、呼び出し


class HookGuardTests(_HookBase):
    """#267 の E の要修正（7736633597）：フックの 6 つの守り（改名・足して消す・merge の手の変更・差し引きの差分・
    merge-base の失敗・git log の失敗）を、**その守りだけが止める**反例で 1 つずつ押さえる。"""

    def commit(self, msg):
        git("add", "-A", cwd=self.c)
        git("commit", "-q", "-m", msg, cwd=self.c)

    def write(self, path, text="y\n"):
        full = os.path.join(self.c, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as f:
            f.write(text)

    def main_with(self, path, text):
        """main（bare の側）に、path を text で入れた commit を足し、手元の origin/main を進める。"""
        seed = os.path.join(self.tmp, "seed")
        git("pull", "-q", "--no-rebase", "origin", "main", cwd=seed)
        full = os.path.join(seed, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as f:
            f.write(text)
        git("add", "-A", cwd=seed)
        git("commit", "-q", "-m", "main " + path, cwd=seed)
        git("push", "-q", "origin", "main", cwd=seed)
        git("fetch", "-q", "origin", cwd=self.c)

    def refused(self, branch, why):
        p = self.push("refs/heads/%s:refs/heads/%s" % (branch, branch))
        self.assertNotEqual(p.returncode, 0, "通ってしまった")
        self.assertIn(why, p.stderr)
        self.assertEqual(git("ls-remote", "--heads", self.bare, branch, cwd=self.tmp).stdout, "")

    def test_names_are_not_expanded_against_the_working_tree(self):
        """#288 E 7954097074：名の * ? [ を作業の場所に対して展開しない。許す物の在る別の枝を取り出した状態から push する。"""
        cases = [("g/formal/p", x) for x in ("form?l/a", "[f]ormal/a", "f*/a", "*", ".github/workflows/form?l.yml")]
        cases += [("g/ops/work", ".github/workflows/verdic?.yml"), ("g/s", "docs/notes/17?_external_surve?.md")]
        for branch, path in cases:
            with self.subTest(branch=branch, path=path):
                git("switch", "-q", "--detach", "origin/main", cwd=self.c)
                git("branch", "-D", branch, cwd=self.c, check=False)
                git("switch", "-q", "-C", branch, "origin/main", cwd=self.c)
                self.write(path)
                self.commit("odd name")
                git("switch", "-q", "-C", "elsewhere", "origin/main", cwd=self.c)
                for x in ("formal/a", "f/a", ".github/workflows/formal.yml", ".github/workflows/verdict.yml",
                          "docs/notes/172_external_survey.md"):
                    self.write(x)
                self.commit("allowed names in the working tree")
                self.refused(branch, path)

    def test_space_in_an_allowed_name_is_one_name(self):
        git("switch", "-q", "-C", "g/formal/s", "origin/main", cwd=self.c)
        self.write("formal/a b")
        self.commit("space")
        p = self.push("refs/heads/g/formal/s:refs/heads/g/formal/s")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.write("design/a formal/b")
        self.commit("space outside")
        self.assertIn("design/a formal/b", self.push("refs/heads/g/formal/s:refs/heads/g/formal/s").stderr)

    def test_two_refs_in_one_push_are_both_checked(self):
        """名の区切りを替えた後も、次の行（2 つ目の枝）を正しく読む。"""
        self.branch_with("g/formal/one", "formal/a")
        self.branch_with("g/formal/two", "design/b")
        p = self.push("refs/heads/g/formal/one:refs/heads/g/formal/one", "refs/heads/g/formal/two:refs/heads/g/formal/two")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("design/b、refs/heads/g/formal/two", p.stderr)

    def test_add_then_delete_is_seen_per_commit(self):
        """禁止のファイルを足して、次の commit で消す：差し引きの差分は空。commit ごとの一覧だけが見る。"""
        git("switch", "-q", "-C", "g/a", "origin/main", cwd=self.c)
        self.write("design/y.md")
        self.commit("add")
        os.remove(os.path.join(self.c, "design", "y.md"))
        self.write("docs/notes/172_external_survey_part4.md")
        self.commit("delete")
        self.refused("g/a", "design/y.md")

    def test_hand_change_inside_merges_is_seen_by_remerge(self):
        """merge の中の手の変更で禁止のファイルを替え、次の merge の中の手の変更で戻す：commit ごとの通常の一覧にも、
        差し引きの差分にも出ない。remerge の差分だけが見る。"""
        self.main_with("design/z.md", "base\n")
        git("switch", "-q", "-C", "g/m", "origin/main", cwd=self.c)
        self.write("docs/notes/172_external_survey_part4.md")
        self.commit("doc")
        self.main_with("docs/notes/README.md", "main 2\n")
        git("merge", "-q", "--no-ff", "--no-commit", "origin/main", cwd=self.c)
        self.write("design/z.md", "evil\n")
        self.commit("merge 1 (evil)")
        self.main_with("docs/notes/README.md", "main 3\n")
        git("merge", "-q", "--no-ff", "--no-commit", "origin/main", cwd=self.c)
        self.write("design/z.md", "base\n")
        self.commit("merge 2 (restore)")
        self.assertEqual(git("diff", "--name-only", "origin/main", "g/m", cwd=self.c).stdout.strip(),
                         "docs/notes/172_external_survey_part4.md")      # 差し引きの差分は調査の文書だけ（前提の確かめ）
        self.refused("g/m", "design/z.md")

    # 以下は git の一部を偽にし、フックを直接流す（git の push はフックの PATH の先頭に git の置き場を足すので、偽を置けない）
    def run_hook_with_fake(self, branch, mode):
        """mode：log-empty・diff-empty（成功して空を返す）・log-fail・merge-base-fail・diff-fail。ほかの git は本物に渡す。"""
        real = shutil.which("git")
        fake_dir = os.path.join(self.tmp, "fakebin")
        os.makedirs(fake_dir, exist_ok=True)
        with open(os.path.join(fake_dir, "git"), "w") as f:
            f.write('#!/bin/sh\ncase "$FAKE_MODE:$1" in\n'
                    '  log-empty:log) exit 0;;\n  diff-empty:diff) exit 0;;\n  log-fail:log) exit 1;;\n'
                    '  merge-base-fail:merge-base) exit 1;;\n  diff-fail:diff) exit 1;;\nesac\n'
                    'exec %s "$@"\n' % real)
        os.chmod(os.path.join(fake_dir, "git"), 0o755)
        sha = git("rev-parse", branch, cwd=self.c).stdout.strip()
        line = "refs/heads/%s %s refs/heads/%s %s\n" % (branch, sha, branch, "0" * 40)
        env = dict(GENV, PATH=fake_dir + os.pathsep + os.environ["PATH"], FAKE_MODE=mode)
        hp = os.path.join(self.c, ".git", "hooks", "pre-push")
        return subprocess.run([hp, "origin", self.bare], cwd=self.c, env=env, input=line, capture_output=True, text=True)

    def test_rename_is_seen_by_log_without_rename_detection(self):
        """禁止の場所のファイルを許す名に改名した commit：差分の一覧が空でも（diff だけ偽）、commit ごとの一覧が
        改名の元の名（design/x.md）を出して止める。改名を検出する一覧では、許す名しか出ない。"""
        self.main_with("design/x.md", "base\n")
        git("switch", "-q", "-C", "g/r", "origin/main", cwd=self.c)
        git("mv", "design/x.md", "docs/notes/172_external_survey_part4.md", cwd=self.c)
        self.commit("rename")
        self.assertEqual(git("log", "--format=", "--name-only", "origin/main..g/r", cwd=self.c).stdout.split(),
                         ["docs/notes/172_external_survey_part4.md"])   # 前提：改名の検出の一覧では、元の名が出ない
        p = self.run_hook_with_fake("g/r", "diff-empty")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("design/x.md", p.stderr)

    def test_net_diff_is_seen_even_if_log_lists_nothing(self):
        """log が何も出さない（成功して空）時も、差し引きの差分が禁止のファイルを止める。"""
        self.branch_with("g/n", "design/n.md")
        p = self.run_hook_with_fake("g/n", "log-empty")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("design/n.md", p.stderr)

    def test_real_hook_run_directly_passes_a_survey_doc(self):
        """直接に流す形そのものの対照：偽の git（何も偽にしない mode）で、調査の文書は通る。"""
        self.branch_with("g/ok", "docs/notes/172_external_survey_part4.md")
        p = self.run_hook_with_fake("g/ok", "none")
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_merge_base_failure_stops(self):
        self.branch_with("g/b", "docs/notes/172_external_survey_part4.md")
        p = self.run_hook_with_fake("g/b", "merge-base-fail")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("分岐点が分からない", p.stderr)

    def test_missing_origin_main_stops(self):
        """origin/main が無い（取得していない）クローン：分岐点が分からないので止まる（本物の git）。"""
        self.branch_with("g/o", "docs/notes/172_external_survey_part4.md")
        git("update-ref", "-d", "refs/remotes/origin/main", cwd=self.c)
        self.refused("g/o", "分岐点が分からない")

    def test_log_failure_stops(self):
        self.branch_with("g/l2", "docs/notes/172_external_survey_part4.md")
        p = self.run_hook_with_fake("g/l2", "log-fail")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("変更の一覧を読めない", p.stderr)

    def test_diff_failure_stops(self):
        self.branch_with("g/d2", "docs/notes/172_external_survey_part4.md")
        p = self.run_hook_with_fake("g/d2", "diff-fail")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("差分を読めない", p.stderr)


class StatusTests(unittest.TestCase):
    """arh_env.py status --role g の「G のフック」の行（本物の git。GitHub には触れない）。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="arh-ghook-status-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.work = os.path.join(self.tmp, "work")
        self.clone = os.path.join(self.work, "session-g", "research")
        os.makedirs(self.clone)
        git("init", "-q", cwd=self.clone)
        git("remote", "add", "origin", "https://github.com/t0m0h1r0/ccd-two-phase.git", cwd=self.clone)
        other = os.path.join(self.work, "session-g", "harness")
        os.makedirs(other)
        git("init", "-q", cwd=other)
        git("remote", "add", "origin", "https://github.com/t0m0h1r0/ai-research-harness.git", cwd=other)
        self.hp = os.path.join(self.clone, ".git", "hooks", "pre-push")

    def rows(self):
        out = io.StringIO()

        def run(argv, **kw):
            if argv[:1] == ["git"]:
                return subprocess.run(argv, env=GENV, **{k: v for k, v in kw.items() if k != "env"})
            return subprocess.CompletedProcess(argv, 0, "", "")
        AE.main(["--work", self.work, "status", "--role", "g"], run=run, out=out, home=self.tmp)
        t = out.getvalue()
        return t[t.index("== G の研究のクローン"):]

    def install(self, text=None, mode=0o755):
        os.makedirs(os.path.dirname(self.hp), exist_ok=True)
        if text is None:
            shutil.copyfile(HOOK, self.hp)
        else:
            with open(self.hp, "w") as f:
                f.write(text)
        os.chmod(self.hp, mode)

    def test_same_as_versioned(self):
        self.install()
        t = self.rows()
        self.assertIn("research：版と同じ", t)
        self.assertIn("外れ 0", t)
        self.assertNotIn("harness：", t)                  # 基盤のクローンは見ない

    def test_missing_hook(self):
        if os.path.exists(self.hp):
            os.remove(self.hp)
        t = self.rows()
        self.assertIn("止まる：フックが無い", t)
        self.assertIn("外れ 1", t)

    def test_changed_hook(self):
        with open(HOOK) as f:
            src = f.read()
        self.install(src.replace("design", "desigN") + "\n# x\n")
        t = self.rows()
        self.assertIn("止まる：フックが版の物と違う", t)

    def test_not_executable(self):
        self.install(mode=0o644)
        self.assertIn("止まる：フックに実行の権限が無い", self.rows())

    def test_symlink_counts_as_missing(self):
        os.makedirs(os.path.dirname(self.hp), exist_ok=True)
        os.symlink(HOOK, self.hp)
        self.assertIn("止まる：フックが無い", self.rows())

    def test_no_research_clone(self):
        shutil.rmtree(self.clone)
        t = self.rows()
        self.assertIn("止まる：G の研究のリポジトリのクローンが見つからない", t)
        self.assertIn("外れ 1", t)

    def test_old_name_is_also_found(self):
        git("remote", "set-url", "origin", "https://github.com/t0m0h1r0/basilisk-cupy.git", cwd=self.clone)
        self.install()
        self.assertIn("research：版と同じ", self.rows())

    def test_versioned_hook_is_executable_in_repo(self):
        self.assertTrue(os.stat(HOOK).st_mode & stat.S_IXUSR)


import restore as RS  # noqa: E402


class CheckGatesTests(unittest.TestCase):
    """#266 E 7739042945 の ②：restore.py --check-gates が、G の研究のクローンだけ版の G のフックとも比べ、
    同じなら「G のフック（版と同じ…）」と出す（読むだけ）。ほかの役割・基盤のクローン・リンク・違う中身は、今までどおり。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="arh-ghook-gates-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.work = os.path.join(self.tmp, "work")
        self.opt = os.path.join(self.tmp, "opt")
        for rel in ("arh/hooks/pre-push", "tools/ops/research_hooks/g_pre_push.sh"):
            dst = os.path.join(self.opt, "arh-tool", rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(os.path.join(ROOT, rel), dst)
        os.makedirs(os.path.join(self.opt, "arh-tool-local"))
        self.gate = RS.gate_text(os.path.join(self.opt, "arh-tool", "arh", "hooks", "pre-push"), self.opt)
        with open(HOOK, encoding="utf-8") as f:
            self.ghook = f.read().replace("/opt/arh-tool/", os.path.join(os.path.abspath(self.opt), "arh-tool") + "/")

    def clone(self, role, name, origin, hook=None, link=False):
        c = os.path.join(self.work, "session-" + role, name)
        os.makedirs(c)
        git("init", "-q", cwd=c)
        git("remote", "add", "origin", origin, cwd=c)
        if hook is not None:
            hp = os.path.join(c, ".git", "hooks", "pre-push")
            if link:
                src = os.path.join(self.tmp, "linked-hook")
                with open(src, "w") as f:
                    f.write(hook)
                os.symlink(src, hp)
            else:
                with open(hp, "w") as f:
                    f.write(hook)
                os.chmod(hp, 0o755)
        return os.path.relpath(c, self.work)

    def rows(self):
        out = io.StringIO()
        RS.check_gates(lambda argv, **kw: subprocess.run(argv, env=GENV, **{k: v for k, v in kw.items() if k != "env"}),
                       self.work, self.opt, out)
        cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in out.getvalue().splitlines()
                 if r.startswith("| ") and "session-" in r]
        return {c[1]: c[2] for c in cells}

    def test_g_research_clone_with_the_versioned_hook(self):
        rel = self.clone("g", "research", "https://github.com/t0m0h1r0/ccd-two-phase.git", self.ghook)
        self.assertTrue(self.rows()[rel].startswith("G のフック（版と同じ"))

    def test_old_research_name_is_also_recognised(self):
        rel = self.clone("g", "research", "https://github.com/t0m0h1r0/basilisk-cupy.git", self.ghook)
        self.assertTrue(self.rows()[rel].startswith("G のフック（版と同じ"))

    def test_changed_hook_is_still_different(self):
        rel = self.clone("g", "research", "https://github.com/t0m0h1r0/ccd-two-phase.git", self.ghook + "\n# x\n")
        self.assertEqual(self.rows()[rel], "中身が違う（読む人が確かめる）")

    def test_link_to_the_same_text_is_not_the_g_hook(self):
        rel = self.clone("g", "research", "https://github.com/t0m0h1r0/ccd-two-phase.git", self.ghook, link=True)
        self.assertEqual(self.rows()[rel], "中身が違う（読む人が確かめる）")

    def test_other_role_or_other_repository_is_not_the_g_hook(self):
        a = self.clone("a", "research", "https://github.com/t0m0h1r0/ccd-two-phase.git", self.ghook)
        h = self.clone("g", "harness", "https://github.com/t0m0h1r0/ai-research-harness.git", self.ghook)
        r = self.rows()
        self.assertEqual(r[a], "中身が違う（読む人が確かめる）")
        self.assertEqual(r[h], "中身が違う（読む人が確かめる）")

    def test_gate_template_and_missing_are_unchanged(self):
        t = self.clone("g", "research", "https://github.com/t0m0h1r0/ccd-two-phase.git", self.gate)
        m = self.clone("g", "research2", "https://github.com/t0m0h1r0/ccd-two-phase.git")
        r = self.rows()
        self.assertEqual(r[t], "ひな形と同じ")
        self.assertEqual(r[m], "無い")


class RebuildDocTests(unittest.TestCase):
    """#266 E の ④：docs/g-research-clone-hook.md の「置き直す」の行を、一時のクローンで流し、置いた物が版のフックと
    バイトで同じ・実行の権限つき・リンクでない事（/opt/arh-tool は手元の版に、クローンは一時の物に置き換える）。"""

    def test_install_line_puts_the_versioned_hook(self):
        with open(os.path.join(ROOT, "docs", "g-research-clone-hook.md"), encoding="utf-8") as f:
            doc = f.read()
        lines = [l for l in doc.splitlines() if l.startswith("install ")]
        self.assertEqual(len(lines), 1)
        tmp = tempfile.mkdtemp(prefix="arh-ghook-doc-")
        self.addCleanup(shutil.rmtree, tmp, True)
        c = os.path.join(tmp, "research")
        os.makedirs(c)
        git("init", "-q", cwd=c)
        cmd = lines[0].replace("/opt/arh-tool", ROOT).replace("<G の研究のクローン>", c)
        self.assertNotIn("<", cmd)
        subprocess.run(["bash", "-c", cmd], check=True, env=GENV)
        hp = os.path.join(c, ".git", "hooks", "pre-push")
        self.assertFalse(os.path.islink(hp))
        self.assertTrue(os.stat(hp).st_mode & stat.S_IXUSR)
        with open(hp, "rb") as a, open(HOOK, "rb") as b:
            self.assertEqual(a.read(), b.read())


if __name__ == "__main__":
    unittest.main()
