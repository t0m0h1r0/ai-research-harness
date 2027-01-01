"""tools/ops/switch.py（v0.3.2：切り替えの手順の確かめ、読むだけ）の試験。gh・tmux は偽（応答の形は gh api の実物から：contents の
一覧は name の配列、無い時は終了 1 で本文に "status":"404"）。/proc は試験の処理だけを並べた偽の場所。"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import old_team  # noqa: E402,F401  前の役の文字の試験
import base64
import datetime as dt
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools", "ops"))
spec = importlib.util.spec_from_file_location("switch", os.path.join(HERE, "..", "tools", "ops", "switch.py"))
SW = importlib.util.module_from_spec(spec)
spec.loader.exec_module(SW)
import role  # noqa: E402

NOW = dt.datetime(2026, 12, 7, 14, 0, 0, tzinfo=dt.timezone.utc)
GIT_ENV = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
NF = '{"message":"Not Found","status":"404"}'


class SwitchTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="arh-switch-test-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.work = os.path.join(self.root, "work")
        os.makedirs(self.work)
        self.proc = os.path.join(self.root, "proc")
        os.makedirs(self.proc)
        self.snaps = ["20261207T115707Z", "20261206T130910Z", "README"]
        self.mark = None
        self.snap_rc = 0
        self.windows = ""
        self.git_fail = False

    def run_(self, argv, **kw):
        if argv[0] == "git":                                                  # 試験の場所の中の本物の git（読むだけ）
            if self.git_fail is True or (self.git_fail and any(x in argv for x in self.git_fail)):
                return subprocess.CompletedProcess(argv, 128, "", "fatal")
            return subprocess.run(argv, env=GIT_ENV, **kw)
        if argv[0] == "tmux":
            return subprocess.CompletedProcess(argv, 0 if self.windows else 1, self.windows, "")
        self.assertEqual(argv[:2], ["gh", "api"])
        self.assertNotIn("-X", argv)                                          # 読むだけ
        if argv[2] == f"repos/{role.MARK_DEST}/contents/snapshots":
            if self.snap_rc:
                return subprocess.CompletedProcess(argv, 1, NF, "")
            return subprocess.CompletedProcess(argv, 0, json.dumps([{"name": n, "type": "dir"} for n in self.snaps]), "")
        if "commits?path=" in argv[2]:                                        # 印の履歴（既定は無い）
            return subprocess.CompletedProcess(argv, 0, "[]", "")
        if argv[2] == f"repos/{role.MARK_DEST}":
            return subprocess.CompletedProcess(argv, 0, role.MARK_DEST + "\n", "")
        if self.mark is None:
            return subprocess.CompletedProcess(argv, 1, NF, "gh: Not Found (HTTP 404)")
        body = base64.b64encode(json.dumps(self.mark).encode()).decode()
        return subprocess.CompletedProcess(argv, 0, json.dumps({"content": body, "sha": "s1"}), "")

    def see(self, pid, argv, cwd):
        d = os.path.join(self.proc, str(pid))
        os.makedirs(d)
        with open(os.path.join(d, "cmdline"), "wb") as f:
            f.write(b"\0".join(a.encode() for a in argv) + b"\0")
        os.symlink(cwd, os.path.join(d, "cwd"))

    def rows(self):
        out = io.StringIO()
        code = SW.main(["--work", self.work, "check"], run=self.run_, out=out, proc=self.proc, now=lambda: NOW)
        lines = [x for x in out.getvalue().splitlines() if x.startswith("| ") and not x.startswith(("| 段", "| ---"))]
        return code, {x.split(" | ")[0][2:]: x.split(" | ")[1:] for x in lines}, out.getvalue()

    def test_closed_host_with_fresh_snapshot_and_mark(self):
        with open(os.path.join(self.work, ".arh-env"), "w") as f:
            f.write("env-1234abcd\n")
        self.mark = {"env": "env-1234abcd", "gen": 2, "since": "2026-12-07T13:00:00Z"}
        code, r, out = self.rows()
        self.assertEqual(code, 0)
        self.assertEqual(r["1・2 このホストの役割を閉じた"][0], "済み")
        self.assertEqual(r["1 定期の起動（F・B）を無効にした"][0], "人が確かめる")
        self.assertEqual(r["3 最新の保全"][:2], ["済み", "snapshots/20261207T115707Z（2.0 時間前。24 時間を超えたら取り直す） |"])
        self.assertEqual(r["4 書いてよい環境の印"][0], "この環境")
        self.assertIn("この命令は何も変えていない", out)

    def test_released_host(self):
        """v0.5 の T1：このホストが手放した印も「このホスト＝印の指す側」として段 1・2 を読む。段 4 は「この環境が手放した」。"""
        with open(os.path.join(self.work, ".arh-env"), "w") as f:
            f.write("env-1234abcd\n")
        self.mark = {"env": "env-1234abcd", "gen": 2, "since": "2026-12-07T13:00:00Z",
                     "released": {"at": "2026-12-07T13:30:00Z", "snapshot": "20261207T115707Z", "note": ""}}
        code, r, out = self.rows()
        self.assertEqual(code, 0, out)
        self.assertEqual(r["1・2 このホストの役割を閉じた"][0], "済み")
        self.assertIn("このホスト＝印を手放した環境", r["1・2 このホストの役割を閉じた"][1])
        self.assertEqual(r["4 書いてよい環境の印"][0], "この環境が手放した")
        self.mark["env"] = "env-0000abcd"                                       # 別の環境が手放した：新しい側の読み
        code, r, out = self.rows()
        self.assertEqual(r["4 書いてよい環境の印"][0], "別の環境")
        self.assertIn("別の環境 env-0000abcd が印を手放した", r["4 書いてよい環境の印"][1])

    def test_codex_only_with_binding(self):
        from pathlib import Path
        self.see(778,["codex"],self.work)
        self.assertNotIn("Codex の処理",self.rows()[2])
        (Path(self.work)/".arh-engine").touch()
        self.assertIn("Codex の処理",self.rows()[2])

    def test_bridge_children_are_not_closed(self):
        """E の #211 の Major 1：橋の子（作業の場所＝<作業> そのもの）が残っていれば、段 1・2 は済みにしない。"""
        with open(os.path.join(self.work, ".arh-env"), "w") as f:
            f.write("env-1234abcd\n")
        self.mark = {"env": "env-1234abcd", "gen": 2, "since": "2026-12-07T13:00:00Z"}
        self.see(777, ["/opt/fake-place/claude/versions/9.9.9", "--print", "x"], self.work)
        code, r, out = self.rows()
        self.assertEqual(r["1・2 このホストの役割を閉じた"][0], "まだ", out)
        self.assertIn("そのほかの claude の処理（番号 777", r["1・2 このホストの役割を閉じた"][1])

    def test_open_roles_are_not_closed(self):
        self.see(101, ["claude", "rc"], self.work)
        self.see(102, ["/x/claude"], os.path.join(self.work, "session-c"))
        self.windows = "role-g 103\n"
        d = os.path.join(self.work, ".arh-roles")
        os.makedirs(d, mode=0o700)
        with open(os.path.join(d, "a.json"), "w") as f:
            json.dump({"pid": os.getpid(), "starttime": role.start_time(os.getpid())}, f)
        with open(os.path.join(d, "b.json"), "w") as f:
            f.write("{壊れ")
        code, r, _ = self.rows()
        state, text = r["1・2 このホストの役割を閉じた"][0], r["1・2 このホストの役割を閉じた"][1]
        self.assertEqual(state, "まだ")
        for want in ("橋（番号 101）", "印の生きた役割 a", "窓 role-g", "作業の場所が合う claude c", "読めない印 b"):
            self.assertIn(want, text)

    def test_old_snapshot_and_unreadable(self):
        self.snaps = ["20261205T100000Z"]
        code, r, _ = self.rows()
        self.assertEqual(r["3 最新の保全"][0], "まだ")
        self.assertEqual(r["4 書いてよい環境の印"][0], "印が無い")
        self.snap_rc = 1
        code, r, _ = self.rows()
        self.assertEqual((code, r["3 最新の保全"][0]), (1, "読めない"))

    def test_future_snapshot_is_not_fresh(self):
        self.snaps = ["20261208T000000Z"]                                     # 今（12-07 14:00）より先
        code, r, _ = self.rows()
        self.assertEqual(r["3 最新の保全"][0], "まだ")
        self.assertIn("今より先", r["3 最新の保全"][1])

    def test_e_minor_cases_of_187(self):
        """#187 の E の軽微：壊れた印だけ → まだ／死んだ印は数えない／印を読めない → 終了 1。作業の場所の外・直下でない claude は、
        #187 では数えなかったが、E の #211 の Major 1 から「そのほかの claude の処理」として数える（橋の子の作業の場所は <作業>）。"""
        d = os.path.join(self.work, ".arh-roles")
        os.makedirs(d, mode=0o700)
        with open(os.path.join(d, "b.json"), "w") as f:
            f.write("{壊れ")
        code, r, _ = self.rows()
        self.assertEqual(r["1・2 このホストの役割を閉じた"][:2], ["まだ", "読めない印 b（印が無い：どちらの側か読めない） |"])
        os.remove(os.path.join(d, "b.json"))
        with open(os.path.join(d, "a.json"), "w") as f:                       # 死んだ印（起動の時刻が違う）
            json.dump({"pid": os.getpid(), "starttime": "0"}, f)
        self.see(201, ["/x/claude"], os.path.join(self.root, "elsewhere", "session-d"))   # 作業の場所の外
        self.see(202, ["/x/claude"], os.path.join(self.work, "session-e", "deeper"))       # 直下でない
        code, r, _ = self.rows()
        self.assertEqual(r["1・2 このホストの役割を閉じた"][0], "まだ")
        self.assertIn("そのほかの claude の処理（番号 201・202", r["1・2 このホストの役割を閉じた"][1])
        self.assertNotIn("作業の場所が合う claude", r["1・2 このホストの役割を閉じた"][1])
        for pid in ("201", "202"):
            shutil.rmtree(os.path.join(self.proc, pid))
        code, r, _ = self.rows()
        self.assertEqual(r["1・2 このホストの役割を閉じた"][0], "このホストに無い（どちらの側か読めない）")   # 印が無い：側が読めない
        self.mark = {"env": "壊れ"}                                            # 印を読めない
        code, r, _ = self.rows()
        self.assertEqual((code, r["4 書いてよい環境の印"][0]), (1, "読めない"))

    def test_new_side_does_not_say_done(self):
        """B 7487918602：印が別の環境を指す（新しい側で流した）時、段 1・2 は「済み」と出さず、前の環境の側は前のホストで、と書く。"""
        with open(os.path.join(self.work, ".arh-env"), "w") as f:
            f.write("env-bbbb2222\n")
        self.mark = {"env": "env-aaaa1111", "gen": 1, "since": "2026-12-07T15:00:00Z"}
        code, r, out = self.rows()
        state, text = r["1・2 このホストの役割を閉じた"][:2]
        self.assertEqual(state, "このホストに無い（印の指す前の環境の側ではない）")
        self.assertIn("前の環境の側（別の環境 env-aaaa1111 が書いてよい", text)
        self.assertIn("前のホストで switch.py check を流して確かめる", text)
        self.assertNotIn("| 1・2 このホストの役割を閉じた | 済み", out)
        self.see(301, ["claude", "rc"], self.work)                             # 新しい側に役割が在れば「まだ」
        code, r, _ = self.rows()
        self.assertEqual(r["1・2 このホストの役割を閉じた"][0], "まだ（このホストに在る）")
        self.mark = {"env": "env-bbbb2222", "gen": 2, "since": "2026-12-07T16:00:00Z"}   # このホストが印の指す環境
        os.remove(os.path.join(self.proc, "301", "cmdline")); os.remove(os.path.join(self.proc, "301", "cwd")); os.rmdir(os.path.join(self.proc, "301"))
        code, r, _ = self.rows()
        self.assertEqual(r["1・2 このホストの役割を閉じた"][:2], ["済み", "橋・印・窓・claude の処理なし（このホスト＝印の指す環境） |"])

    def test_minor_cases_of_194(self):
        """#194 の C・E の軽微：印が無い・読めない時は語に出す／別の環境で壊れた印 → まだ／別の環境の行に見つけた物の文。"""
        code, r, _ = self.rows()                                               # 印が無い・役割なし
        self.assertEqual(r["1・2 このホストの役割を閉じた"][:2],
                         ["このホストに無い（どちらの側か読めない）", "橋・印・窓・claude の処理なし（印が無い：どちらの側か読めない） |"])
        self.mark = {"env": "壊れ"}                                            # 印を読めない
        code, r, _ = self.rows()
        self.assertEqual(r["1・2 このホストの役割を閉じた"][:2],
                         ["このホストに無い（どちらの側か読めない）", "橋・印・窓・claude の処理なし（印を読めない：どちらの側か読めない） |"])
        with open(os.path.join(self.work, ".arh-env"), "w") as f:
            f.write("env-bbbb2222\n")
        self.mark = {"env": "env-aaaa1111", "gen": 1, "since": "2026-12-07T15:00:00Z"}
        d = os.path.join(self.work, ".arh-roles")
        os.makedirs(d, mode=0o700)
        with open(os.path.join(d, "b.json"), "w") as f:
            f.write("{壊れ")
        code, r, _ = self.rows()
        state, text = r["1・2 このホストの役割を閉じた"][:2]
        self.assertEqual(state, "まだ（このホストに在る）")
        self.assertTrue(text.startswith("読めない印 b。前の環境の側"), text)

    def git(self, *args, cwd=None):
        subprocess.run(["git", *args], cwd=cwd, check=True, env=GIT_ENV, capture_output=True)

    def test_unsaved_work_in_clones(self):
        """B 7488418223 の 2 の 3：各クローンの手の変更・push していない commit・上流なし（読むだけ）。"""
        bare = os.path.join(self.root, "remote.git")
        self.git("init", "-q", "--bare", "-b", "main", bare)
        g = ["-c", "user.name=t", "-c", "user.email=t-at-example", "-c", "commit.gpgsign=false"]
        for place in ("basilisk-cupy", "session-g/clean", "session-g/dirty", "session-c/ahead", "session-e/noup"):
            d = os.path.join(self.work, place)
            self.git("clone", "-q", bare, d)
            with open(os.path.join(d, place.replace("/", "_") + ".txt"), "w") as f:
                f.write("x\n")
            if place == "session-e/noup":
                self.git("checkout", "-q", "-b", "local-only", cwd=d)           # 上流の無い枝
            else:
                self.git(*g, "add", "-A", cwd=d)
                self.git(*g, "commit", "-qm", "c", cwd=d)
                self.git("push", "-q", "origin", "HEAD:main", cwd=d)
                self.git("fetch", "-q", cwd=d)
                self.git("branch", "-q", "--set-upstream-to=origin/main", cwd=d)
        ca = os.path.join(self.work, "session-c/ahead")                         # 上流が消えた枝（C の #198 の軽微）
        self.git("push", "-q", "origin", "HEAD:refs/heads/tmp-gone", cwd=ca)
        self.git("fetch", "-q", cwd=ca)
        self.git("branch", "-q", "gone-branch", "--track", "origin/tmp-gone", cwd=ca)
        self.git("push", "-q", "origin", "--delete", "tmp-gone", cwd=ca)
        self.git("fetch", "-q", "--prune", cwd=ca)
        dd = os.path.join(self.work, "session-g/dirty")                         # 今の枝でない枝の push していない commit
        self.git("checkout", "-q", "-b", "side", "--track", "origin/main", cwd=dd)
        with open(os.path.join(dd, "side.txt"), "w") as f:
            f.write("s\n")
        self.git(*g, "add", "-A", cwd=dd)
        self.git(*g, "commit", "-qm", "side", cwd=dd)
        self.git("checkout", "-q", "main", cwd=dd)
        with open(os.path.join(self.work, "session-g/dirty/session-g_dirty.txt"), "w") as f:
            f.write("変えた\n")
        d = os.path.join(self.work, "session-c/ahead")
        with open(os.path.join(d, "g.txt"), "w") as f:
            f.write("y\n")
        self.git(*g, "add", "-A", cwd=d)
        self.git(*g, "commit", "-qm", "ahead", cwd=d)
        os.makedirs(os.path.join(self.work, "session-d", "notgit"))           # git でない場所は数えない
        wt = os.path.join(self.work, "session-f", "wt")                         # git worktree の作業木（.git がファイル）
        os.makedirs(os.path.dirname(wt))
        self.git("worktree", "add", "-q", "-b", "wt-branch", wt, cwd=os.path.join(self.work, "session-g/clean"))
        self.git("worktree", "add", "-q", "-b", "top-branch", os.path.join(self.work, "topwt"),
                 cwd=os.path.join(self.work, "session-g/clean"))                 # 作業の場所の直下の作業木
        clean = os.path.join(self.work, "session-g/clean")
        f0 = os.path.join(clean, "session-g_clean.txt")
        os.utime(f0, (T := os.path.getmtime(f0) + 10, T))                       # 中身は同じで時刻だけ新しい：status は index を書き直したがる
        idx = os.path.join(clean, ".git", "index")
        with open(idx, "rb") as f:
            before = (os.stat(idx).st_mtime_ns, f.read())
        code, r, _ = self.rows()
        state, text = r["5 成果の取りこぼし（手の変更・push していない commit）"][:2]
        self.assertEqual(state, "まだ")
        self.assertTrue(text.startswith("session-c/ahead：push していない枝 1（main）・上流が消えた枝 1（gone-branch）；"
                                        "session-e/noup：手の変更の在る作業木 1（session-e/noup）・上流なしの枝 1（local-only）；"
                                        "session-g/clean：上流なしの枝 2（top-branch・wt-branch）；"
                                        "session-g/dirty：手の変更の在る作業木 1（session-g/dirty）・push していない枝 1（side）"),
                        text)
        self.assertIn("（見た範囲：リポジトリ 5 個・作業木 7 個（作業の場所の外の作業木を含む）・全ての枝） |", text)
        with open(idx, "rb") as f:
            self.assertEqual((os.stat(idx).st_mtime_ns, f.read()), before)   # C の #198：ほかのクローンの index を書き換えない
        for k in ("6 役割の待ちに載っていない計算（包みを通さずに流した物）が無い", "7 役割の外の後ろの処理が無い",
                  "8 最新の写しで、予備の側の復元の空流しが通る"):
            self.assertEqual(r[k][0], "人が確かめる")
        for place in ("topwt", "session-f/wt", "session-g/dirty", "session-c/ahead", "session-e/noup", "basilisk-cupy", "session-g/clean"):
            shutil.rmtree(os.path.join(self.work, place))
        self.git("clone", "-q", bare, os.path.join(self.work, "session-a", "x"))
        code, r, _ = self.rows()
        self.assertEqual(r["5 成果の取りこぼし（手の変更・push していない commit）"][:2],
                         ["済み", "リポジトリ 1 個・作業木 1 個（作業の場所の外の作業木を含む）・全ての枝、全て 0 |"])
        k5 = "5 成果の取りこぼし（手の変更・push していない commit）"
        for fail, word in ((True, "x：読めない"), ({"worktree"}, "x：読めない"), ({"status"}, "x（読めない）"),
                           ({"for-each-ref"}, "x：枝を読めない")):           # E の #198：3 つの読めない枝
            self.git_fail = fail
            code, r, _ = self.rows()
            self.assertEqual((code, r[k5][0]), (1, "読めない"), fail)
            self.assertIn(word, r[k5][1], fail)

    def test_other_env_mark(self):
        self.mark = {"env": "env-0000abcd", "gen": 5, "since": "2026-12-07T09:00:00Z"}
        code, r, _ = self.rows()
        self.assertEqual(r["4 書いてよい環境の印"][0], "別の環境")
        self.assertIn("env-0000abcd", r["4 書いてよい環境の印"][1])


if __name__ == "__main__":
    unittest.main()
