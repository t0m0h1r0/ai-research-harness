"""tools/ops/arh_env.py（R1 の読むだけの status・doctor：#1 G 7528243384・7528415004、F 7528277904）の試験。
道具の呼び出しは偽（呼ばれた命令と、決めた終了の値・出力を返す）。git だけは、index を書かない事を見るために本物を一時の場所で。"""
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

    def run(self, argv, **kw):
        self.calls.append(list(argv))
        if argv[0] == "git":
            return subprocess.run(argv, env=GIT_ENV, **kw)
        if argv[0] == "gh":
            c = self.codes.get("gh", 0)
            return subprocess.CompletedProcess(argv, c, "Logged in. Token: gho_" + "x" * 8 + "\n", "")
        if argv[0] == "claude":
            c = self.codes.get("claude", 0)
            return subprocess.CompletedProcess(argv, c, "2.1.337 (Claude Code)\n" if c == 0 else "", "")
        name = os.path.basename(argv[2])                                       # python3 -I <道具>
        key = name + ("" if name != "memo.py" else ":" + argv[-1])
        c = self.codes.get(key, self.codes.get(name, 0))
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
        self.assertFalse([c for c in self.w.calls if c[0] == "gh" and c[1:2] != ["auth"]])


if __name__ == "__main__":
    unittest.main()
