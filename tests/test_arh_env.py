"""tools/ops/arh_env.py（R1 の読むだけの status・doctor：#1 G 7528243384・7528415004、F 7528277904）の試験。
道具の呼び出しは偽（呼ばれた命令と、決めた終了の値・出力を返す）。git だけは、index を書かない事を見るために本物を一時の場所で。"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import old_team  # noqa: E402,F401  前の役の文字の試験
import importlib.util
import io
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("arh_env", os.path.join(HERE, "..", "tools", "ops", "arh_env.py"))
AE = importlib.util.module_from_spec(spec)
spec.loader.exec_module(AE)
GIT_ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
GIT_ENV.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)


class World:
    def __init__(self):
        self.root = tempfile.mkdtemp(prefix="arh-env-test-")
        self.work, self.opt, self.home = (os.path.join(self.root, x) for x in ("work", "opt", "home"))
        for d in (self.work, os.path.join(self.opt, "arh-tool-local"), self.home):
            os.makedirs(d)
        self.codes = {}                      # 命令の名 → 終了の値
        self.calls = []
        tool = os.path.join(self.opt, "arh-tool")
        subprocess.run(["git", "init", "-q", "-b", "main", tool], check=True, env=GIT_ENV)
        with open(os.path.join(tool, "a.txt"), "w") as f:
            f.write("a\n")
        g = ["git", "-C", tool, "-c", "user.name=t", "-c", "user.email=t-at-example", "-c", "commit.gpgsign=false"]
        subprocess.run(g + ["add", "-A"], check=True, env=GIT_ENV)
        subprocess.run(g + ["commit", "-qm", "a"], check=True, env=GIT_ENV)
        self.head = subprocess.run(["git", "-C", tool, "rev-parse", "HEAD"], capture_output=True, text=True,
                                   env=GIT_ENV).stdout.strip()
        with open(os.path.join(self.opt, "arh-tool-local", "pin"), "w") as f:
            f.write(self.head + "\n")
        self.release = self.head                    # 偽の release_check.py が返す版
        hooks = os.path.join(self.opt, "arh-hooks")
        src = os.path.join(tool, "tools", "ops", "hooks")
        os.makedirs(hooks)
        os.makedirs(src)
        for n in ("session_start.py", "no_wait.py"):
            for d in (hooks, src):
                with open(os.path.join(d, n), "w") as f:
                    f.write(n + "\n")
        subprocess.run(g + ["add", "-A"], check=True, env=GIT_ENV)        # 写しに手の変更が無い形
        subprocess.run(g + ["commit", "-qm", "hooks"], check=True, env=GIT_ENV)
        self.head = self.release = subprocess.run(["git", "-C", tool, "rev-parse", "HEAD"], capture_output=True, text=True,
                                                  env=GIT_ENV).stdout.strip()
        with open(os.path.join(self.opt, "arh-tool-local", "pin"), "w") as f:
            f.write(self.head + "\n")

    def run(self, argv, **kw):
        self.calls.append(list(argv))
        if argv[0] == "git":
            return subprocess.run(argv, env=GIT_ENV, **kw)
        if argv[0] == "gh" and argv[1] == "api":
            return subprocess.CompletedProcess(argv, self.codes.get("compare", 0), "19\n", "")
        if argv[0] == "gh":
            c = self.codes.get("gh", 0)
            return subprocess.CompletedProcess(argv, c, "Logged in. Token: gho_" + "x" * 8 + "\n", "")
        if argv[0] == "claude":
            c = self.codes.get("claude", 0)
            return subprocess.CompletedProcess(argv, c, "2.1.337 (Claude Code)\n" if c == 0 else "", "")
        name = os.path.basename(argv[2])                                       # python3 -I <道具>
        key = name + ("" if name != "memo.py" else ":" + argv[-1])
        c = self.codes.get(key, self.codes.get(name, 0))
        if name == "release_check.py" and c == 0:
            return subprocess.CompletedProcess(argv, 0, f"== 流す版：v0.8.3（{self.release[:7]}）\n{self.release}\n", "")
        return subprocess.CompletedProcess(argv, c, f"{name} の出力\n", "")

    def main(self, cmd):
        out = io.StringIO()
        code = AE.main(["--work", self.work, "--opt", self.opt, cmd], run=self.run, out=out, home=self.home)
        return code, out.getvalue()

    def close(self):
        shutil.rmtree(self.root, ignore_errors=True)


class ArhEnvTests(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.addCleanup(self.w.close)

    def test_doctor_all_pass(self):
        code, out = self.w.main("doctor")
        self.assertEqual(code, 0, out)
        self.assertIn("| 共有の写しの版 ＝ pin | 通った |", out)
        self.assertIn("== 外れ：0", out)
        self.assertNotIn("gho_", out)                                          # gh の出力（値）は出さない

    def test_doctor_names_each_miss_and_the_next_command(self):
        self.w.codes.update({"restore.py": 1, "gh": 1, "claude": 127, "envmark.py": 2, "memo.py:d": 1})
        with open(os.path.join(self.w.opt, "arh-tool-local", "pin"), "w") as f:
            f.write("0" * 40 + "\n")
        with open(os.path.join(self.w.opt, "arh-tool", "stray.txt"), "w") as f:
            f.write("手の変更\n")
        code, out = self.w.main("doctor")
        self.assertEqual(code, 1)
        for item in ("push の前の門と pin（全てのクローン）", "共有の写しの版 ＝ pin", "共有の写しに手の変更が無い",
                     "gh のログイン", "Claude Code", "環境の印", "作業の紙（D）"):
            self.assertIn(f"| {item} | 外れ |", out)
            self.assertIn(f"== 次に流す命令（{item}）：", out)
        self.assertIn("| 作業の紙（A） | 通った |", out)
        self.assertIn("別の環境を指す", out)
        self.assertIn("== 外れ：7", out)

    def test_doctor_papers_only_for_current_roles(self):
        """前の役の作業の紙は見ない（書く人が居ないので、いつも外れになる）。"""
        keep = AE.TEAM
        AE.TEAM = __import__("copy").copy(keep)
        AE.TEAM.current = keep.current.replace("a", "")
        self.addCleanup(setattr, AE, "TEAM", keep)
        out = self.w.main("doctor")[1]
        self.assertIn("作業の紙（D）", out)
        self.assertNotIn("作業の紙（A）", out)

    def test_doctor_version_rows(self):
        """#328：main が先なのは知らせ。リリース・hook の写し・場所の写しの違いは外れ。"""
        code, out = self.w.main("doctor")
        self.assertEqual(code, 0, out)
        self.assertIn("| main は写しの何 commit 先か | 知らせ | 19 commit 先 |", out)
        self.assertIn("| 場所の写し（team.py check） | 知らせ |", out)
        self.w.release = "0" * 40
        code, out = self.w.main("doctor")
        self.assertEqual(code, 1)
        self.assertIn("：更新漏れ", out)
        self.assertIn("== 外れ：1", out)
        self.w.release = self.w.head
        with open(os.path.join(self.w.opt, "arh-hooks", "no_wait.py"), "w") as f:
            f.write("古い\n")
        os.makedirs(os.path.join(self.w.home, "team"))
        open(os.path.join(self.w.home, "team", ".arh-team"), "w").close()
        self.w.codes["team.py"] = 1
        code, out = self.w.main("doctor")
        self.assertIn("| hook の写し ＝ 共有の写し | 外れ | 違う・無い：no_wait.py |", out)
        self.assertIn("| 場所の写し（team.py check） | 外れ |", out)
        self.assertIn("== 外れ：2", out)
        self.w.codes.update({"release_check.py": 1, "compare": 1, "team.py": 0})
        code, out = self.w.main("doctor")
        self.assertIn("最新のリリースを読めない", out)
        self.assertIn("| main は写しの何 commit 先か | 知らせ | 読めない |", out)

    def test_doctor_never_writes_the_shared_copy_index(self):
        """#240 E 7528447165 と同じ守り：共有の写しの .git/index を書き換えない（--no-optional-locks）。"""
        tool = os.path.join(self.w.opt, "arh-tool")
        f = os.path.join(tool, "a.txt")
        os.utime(f, (os.stat(f).st_atime, os.stat(f).st_mtime + 100))
        idx = os.path.join(tool, ".git", "index")
        before = (os.stat(idx).st_mtime_ns, open(idx, "rb").read())
        self.w.main("doctor")
        self.assertEqual((os.stat(idx).st_mtime_ns, open(idx, "rb").read()), before)
        gits = [c for c in self.w.calls if c[0] == "git"]
        self.assertTrue(gits and all(c[1] == "--no-optional-locks" for c in gits), gits)

    def test_status_lists_each_part_and_unreadable_parts(self):
        os.makedirs(os.path.join(self.w.home, "arh-preserve-archive"))
        for n in ("20261208T101753Z", "20261208T181740Z"):
            open(os.path.join(self.w.home, "arh-preserve-archive", n + ".tar.gz"), "w").close()
        os.makedirs(os.path.join(self.w.work, ".arh-resume"))
        open(os.path.join(self.w.work, ".arh-resume", "roster"), "w").close()
        code, out = self.w.main("status")
        self.assertEqual(code, 0, out)
        for part in ("環境の印（終了 0）", "役割の状態（終了 0）", "push の前の門と pin（終了 0）", "待ちの記録（終了 0）"):
            self.assertIn("== " + part, out)
        self.assertIn("== 最後の保全の書庫のファイル：20261208T181740Z", out)
        self.assertIn("== 再開の段の印：1/5（済み：roster）", out)
        self.w.codes.update({"envmark.py": 2, "role.py": 1})                    # 印が別の環境＝読めた、role が 1＝読めない
        code, out = self.w.main("status")
        self.assertEqual(code, 1)
        self.assertIn("== 環境の印（終了 2）\n", out)
        self.assertIn("== 役割の状態（終了 1）：読めない", out)

    def test_status_and_doctor_write_nothing(self):
        before = sorted(os.walk(self.w.root))
        self.w.main("status")
        self.w.main("doctor")
        self.assertEqual(sorted(os.walk(self.w.root)), before)
        gh = [c for c in self.w.calls if c[0] == "gh" and c[1:2] != ["auth"]]
        self.assertTrue(all(c[1] == "api" and "/compare/" in c[2] and c[3:] == ["--jq", ".ahead_by"] for c in gh), gh)


if __name__ == "__main__":
    unittest.main()


ROOT = os.path.dirname(HERE)
T_ = "b558bff68dcb325ba50c269fd3113f0822dd33f3"                     # v0.5.0
O_ = "65ab54028ac652b9cf4dfffbe5bbfd0e2f8f42ef"                     # v0.4.0


def have(sha):
    return subprocess.run(["git", "-C", ROOT, "cat-file", "-e", sha + "^{commit}"], capture_output=True).returncode == 0


@unittest.skipUnless(have(T_) and have(O_), "版が手元の履歴に無い（浅い取得）")
class UpdateTests(unittest.TestCase):
    """update：共有の写しと pin を一緒に、承認済みのリリースの版へ（#231 の文と同じ守り）。偽の置き場・本物の git・本物の門。"""
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="arh-env-update-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.opt = os.path.join(self.root, "opt")
        self.A, self.L = os.path.join(self.opt, "arh-tool"), os.path.join(self.opt, "arh-tool-local")
        os.makedirs(self.L)
        with open(os.path.join(self.L, "leak-local.toml"), "w") as f:
            f.write('forbidden = ["FAKE-FORBIDDEN-' + "VALUE-FOR-TESTS" + '"]\n')
        subprocess.run(["git", "clone", "-q", "--no-checkout", ROOT, self.A], check=True, env=GIT_ENV)
        self.release = (0, f"== 流す版：v0.5.0（{T_[:7]}）、承認：#1 のコメント 1\n{T_}\n")
        self.calls = []
        self.gates = 0                                                          # restore.py --check-gates の終了（偽）
        self.work = os.path.join(self.root, "work")
        os.makedirs(self.work)

    def state(self, copy, pin):
        subprocess.run(["git", "-C", self.A, "checkout", "-q", "--detach", copy], check=True, env=GIT_ENV)
        with open(os.path.join(self.L, "pin"), "w") as f:
            f.write(pin + "\n")

    def now(self):
        h = subprocess.run(["git", "-C", self.A, "rev-parse", "HEAD"], capture_output=True, text=True, env=GIT_ENV).stdout.strip()
        with open(os.path.join(self.L, "pin")) as f:
            return h, f.read().strip()

    def fake_run(self, argv, **kw):
        self.calls.append(list(argv))
        if len(argv) > 2 and argv[2].endswith("release_check.py"):
            code, text = self.release
            return subprocess.CompletedProcess(argv, code, text, "")
        if len(argv) > 2 and argv[2].endswith("restore.py"):
            assert "--check-gates" in argv
            return subprocess.CompletedProcess(argv, self.gates, "== 門の無い・使われないクローン：偽\n", "")
        env = dict(kw.pop("env", None) or GIT_ENV)
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, HOME=self.root)
        return subprocess.run(argv, env=env, **kw)

    def main(self, *args):
        out = io.StringIO()
        code = AE.main(["--work", self.work, "--opt", self.opt, "update", *args], run=self.fake_run, out=out,
                       home=self.root)
        return code, out.getvalue()

    def test_forward_then_already(self):
        self.state(O_, O_)
        code, out = self.main()
        self.assertEqual(code, 0, out)
        self.assertIn(f"== 替えた：写しも pin も {T_[:7]}", out)
        self.assertIn("== 読む物：各役割が手で流す道具", out)                      # 読む物の一覧を出す（F の決め）
        self.assertEqual(self.now(), (T_, T_))
        self.assertEqual(os.stat(os.path.join(self.L, "pin")).st_mode & 0o777, 0o644)
        self.assertEqual([n for n in os.listdir(self.L) if ".new-" in n], [])
        code, out = self.main()
        self.assertIn(f"== 既に写しも pin も {T_[:7]}", out)

    def test_stops_without_changing(self):
        for name, (copy, pin, prep, why) in {
                "写しと pin が違う": (T_, O_, None, "思っていない状態"),
                "手の変更": (O_, O_, "stray", "写しに手の変更が在る"),
        }.items():
            with self.subTest(name):
                self.state(copy, pin)
                if prep:
                    with open(os.path.join(self.A, "stray.txt"), "w") as f:
                        f.write("手の変更\n")
                code, out = self.main()
                self.assertEqual(code, 1, out)
                self.assertIn("=== 止めた：" + why, out)
                self.assertEqual(self.now(), (copy, pin))
                self.assertFalse([c for c in self.calls if c[:1] == ["git"] and "fetch" in c])     # 取りに行く前に止まる
                self.calls.clear()
                if prep:
                    os.remove(os.path.join(self.A, "stray.txt"))

    def test_unapproved_release_changes_nothing(self):
        self.state(O_, O_)
        self.release = (1, "=== RELEASE STOP：#1 に v0.5.0 の承認の記録（1 行目が固定の形の、F のコメント）が無い ===\n")
        code, out = self.main()
        self.assertEqual(code, 1)
        self.assertIn("RELEASE STOP", out)
        self.assertIn("（何も替えていない）", out)
        self.assertEqual(self.now(), (O_, O_))
        self.assertFalse([c for c in self.calls if c[:1] == ["git"] and "fetch" in c])
        self.release = (1, f"== 流す版：v0.5.0（{T_[:7]}）\n{T_}\n")              # 終了 1 なら、最後の行が 40 桁でも進まない
        code, out = self.main()
        self.assertEqual(code, 1)
        self.assertEqual(self.now(), (O_, O_))

    def test_unreadable_readers_or_missing_gates_stop_before_anything(self):
        """#245 C 7529064220 の 1：読む物が読めない・門がそろわない時は、替えずに止まる。"""
        self.state(O_, O_)
        clone = os.path.join(self.work, "session-c", "repo", ".git", "hooks")
        os.makedirs(clone)
        os.makedirs(os.path.join(clone, "pre-push"))                            # 通常のファイルでない門の場所
        code, out = self.main()
        self.assertEqual(code, 1)
        self.assertIn("=== 止めた：読む物の一覧が読めない所が在る（session-c/repo の pre-push）", out)
        os.rmdir(os.path.join(clone, "pre-push"))
        self.gates = 1
        code, out = self.main()
        self.assertEqual(code, 1)
        self.assertIn("=== 止めた：門の無い・使われないクローンが在るか、pin がそろわない", out)
        shutil.rmtree(self.work)
        self.gates = 0
        code, out = self.main()
        self.assertEqual(code, 1)
        self.assertIn("作業の場所が読めない", out)
        self.assertEqual(self.now(), (O_, O_))
        self.assertFalse([c for c in self.calls if c[:1] == ["git"] and "fetch" in c])

    def test_downgrade_is_refused(self):
        """#245 C 7529064220 の 2：承認済みでも、今の版より前の版へは下げない。"""
        self.state(T_, T_)
        self.release = (0, f"== 流す版：v0.4.0（{O_[:7]}）、承認：#1 のコメント 1\n{O_}\n")
        code, out = self.main("--tag", "v0.4.0")
        self.assertEqual(code, 1, out)
        self.assertIn(f"=== 止めた：承認の版 {O_[:7]} は、今の版 {T_[:7]} の後の版でない", out)
        self.assertEqual(self.now(), (T_, T_))

    def test_a_failing_gate_rolls_back(self):
        self.state(O_, O_)
        with open(os.path.join(self.L, "leak-local.toml"), "w") as f:
            f.write("unknown = 1\n")                                            # 門の中の漏えいの検査が止まる形
        code, out = self.main()
        self.assertEqual(code, 1)
        self.assertIn(f"=== 止めた：替えた後の確かめが通らないので、替える前（写し {O_[:7]}・pin {O_[:7]}）に戻した", out)
        self.assertEqual(self.now(), (O_, O_))

    def test_backup_calls_preserve_only(self):
        out = io.StringIO()
        seen = []

        def run(argv, **kw):
            seen.append(argv)
            return subprocess.CompletedProcess(argv, 1, "=== PRESERVE STOP：偽 ===\n", "")
        code = AE.main(["--work", self.root, "backup", "--triggers", "t.json"], run=run, out=out, home=self.root)
        self.assertEqual(code, 1)
        self.assertEqual(len(seen), 1)
        self.assertTrue(seen[0][2].endswith("preserve.py"))
        self.assertEqual(seen[0][3:], ["--work", self.root, "--triggers", "t.json"])
        self.assertIn("== 次に流す命令：", out.getvalue())


class ResumeTests(unittest.TestCase):
    """R1 の resume（読むだけの示す段）と mark（再開の段の印）。G 7528415004 の 1・2、B 7528598112 の S2。"""
    def setUp(self):
        self.w = World()
        self.addCleanup(self.w.close)

    def resume(self, *args):
        out = io.StringIO()
        code = AE.main(["--work", self.w.work, "--opt", self.w.opt, "resume", *args], run=self.w.run, out=out, home=self.w.home)
        return code, out.getvalue()

    def mark(self, step):
        out = io.StringIO()
        return AE.main(["--work", self.w.work, "mark", step], run=self.w.run, out=out, home=self.w.home), out.getvalue()

    def test_mark_state_and_the_guide(self):
        cases = {0: (0, "印は、この環境を指している"), 3: (0, "old-triggers-off）の印が無い"),
                 4: (1, "印を手放している"), 1: (1, "印が読めない"),
                 5: (1, "印が読めない"), 127: (1, "印が読めない"), -9: (1, "印が読めない"), 255: (1, "印が読めない")}   # #255 E の 1
        for st, (want, text_) in cases.items():
            with self.subTest(status=st):
                self.w.codes["envmark.py"] = st
                code, out = self.resume()
                self.assertEqual(code, want, out)
                self.assertIn(text_, out)
        self.w.codes["envmark.py"] = 0
        code, out = self.resume()
        self.assertIn("題「[B 研究総監督]」・作業の場所 session-b", out)
        self.assertIn("docs/v0.5-handover-questions.md の 7 つ", out)
        self.assertIn("印はこの環境が取っています", out)
        self.assertLess(out.index("[B 研究総監督]"), out.index("[F 研究執行]"))             # B、次に F
        self.assertLess(out.index("[F 研究執行]"), min(out.index(f"[{n}]") for n in ("A 推進", "C 技術監修", "D 設計", "E 品質保証", "G 基盤開発")))  # 残りは後（#255 E の 3a）
        self.assertIn("機械の保証ではない", out)                                  # S2：指示だけの段は指示と書く
        self.assertFalse([c for c in self.w.calls if "claim" in c or "start" in c])   # 読むだけ：印を取らない・起こさない

    def test_other_env_needs_the_old_state_and_unreachable_stops(self):
        self.w.codes["envmark.py"] = 2
        code, out = self.resume()
        self.assertEqual(code, 1)
        self.assertIn("--old stopped|vanished|unreachable", out)
        code, out = self.resume("--old", "unreachable")
        self.assertEqual(code, 1)
        self.assertIn("人が確かめるまで、印を取らない", out)
        code, out = self.resume("--old", "stopped")
        self.assertEqual(code, 0, out)
        self.assertIn("待つ：古い定期の起動の無効化（old-triggers-off）の印が無い", out)   # #255 C の 1：claim の前に無効化
        self.assertNotIn("claim --from", out)
        self.assertIn("**印はまだ取っていません**", out)                          # #255 C の 2：印の前の始めの文
        self.assertNotIn("印はこの環境が取っています", out)
        self.mark("old-triggers-off")
        code, out = self.resume("--old", "stopped")
        self.assertIn("claim --from <上の行の前の環境の名> --old-stopped", out)
        self.assertIn("待つ：印を取ってから", out)
        self.assertNotIn("claude.ai で開く会話", out)                             # 役割の会話を開くのは印の後
        self.w.codes["envmark.py"] = 3
        code, out = self.resume()
        self.assertIn("claim --from none --old-stopped", out)

    def test_marks_dir_link_is_refused(self):
        """#255 E 7535717658 の 2：.arh-resume がリンクなら、mark は書かず、resume は済んだ段として読まない。"""
        target = os.path.join(self.w.home, "elsewhere")
        os.mkdir(target)
        open(os.path.join(target, "old-triggers-off"), "w").close()
        os.symlink(target, os.path.join(self.w.work, ".arh-resume"))
        code, out = self.mark("roster")
        self.assertEqual(code, 1, out)
        self.assertIn("ふつうのディレクトリでない", out)
        self.assertFalse(os.path.exists(os.path.join(target, "roster")))
        self.w.codes["envmark.py"] = 3
        code, out = self.resume()
        self.assertEqual(code, 1, out)
        self.assertNotIn("claim --from", out)

    def test_gates_must_be_whole(self):
        self.w.codes.update({"envmark.py": 0, "restore.py": 1})
        code, out = self.resume()
        self.assertEqual(code, 1)
        self.assertIn("門か pin がそろわない", out)
        self.assertNotIn("claude.ai で開く会話", out)

    def test_mark_once_and_only_known_steps(self):
        self.assertEqual(self.mark("roster")[0], 0)
        p = os.path.join(self.w.work, ".arh-resume", "roster")
        first = open(p).read()
        code, out = self.mark("roster")
        self.assertIn("既に済んでいる", out)
        self.assertEqual(open(p).read(), first)                                   # 重ねない
        self.assertEqual(os.stat(p).st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(os.path.dirname(p)).st_mode & 0o777, 0o700)  # #255 E の 3c
        self.assertEqual(self.mark("other")[0], 1)
        self.w.codes["envmark.py"] = 0
        code, out = self.resume()
        self.assertIn("[済み] roster（B 研究総監督）", out)
        self.assertIn("1/5（済み：roster）", out)
