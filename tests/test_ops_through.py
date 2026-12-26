"""tools/ops/through.py（v0.5 の T4：通しの貼る文の本体）の試験。gh・既に在る命令（envmark・preserve・restore・role・switch）・
tmux・/proc・信号・端末の問いは全て偽。本物の gh・本物のこのホストの処理には触れない。"""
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
import signal
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools", "ops"))
spec = importlib.util.spec_from_file_location("through", os.path.join(HERE, "..", "tools", "ops", "through.py"))
TH = importlib.util.module_from_spec(spec)
spec.loader.exec_module(TH)
import role  # noqa: E402

T0 = dt.datetime(2026, 12, 9, 3, 0, 0, tzinfo=dt.timezone.utc)
ME, OTHER = "env-1111aaaa", "env-2222bbbb"
MINE, THEIRS = "20261209T030500Z", "20261209T050000Z"
GIT_ENV = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null",
           "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t-at-example", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t-at-example"}


class World(unittest.TestCase):
    side = "research"

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="arh-through-test-")
        self.addCleanup(shutil.rmtree, self.root, True)
        for k, v in (("GH_TOKEN", "invalid-for-tests"), ("GH_CONFIG_DIR", self.root)):   # 本物の gh が呼ばれても落ちる
            old = os.environ.get(k)
            os.environ[k] = v
            self.addCleanup(lambda k=k, old=old: os.environ.pop(k) if old is None else os.environ.__setitem__(k, old))
        self.work = os.path.join(self.root, "work")
        for r in role.ROLES:
            os.makedirs(os.path.join(self.work, f"session-{r}"))
        with open(os.path.join(self.work, ".arh-env"), "w") as f:
            f.write(ME + "\n")
        self.proc = os.path.join(self.root, "proc")
        os.makedirs(self.proc)
        self.t = T0
        self.mark = {"env": ME, "gen": 3, "since": "2026-12-01T00:00:00Z"}
        self.comments = []            # #1 のコメントの 1 行目（書き手は OWNER。他人の物は self.foreign）
        self.foreign = []             # 書き手が NONE のコメントの 1 行目（公開のリポジトリ：誰でも書ける）
        self.tools = []               # 呼ばれた命令（名と引数）
        self.fail_tool = {}           # 名 → 終了の値（1 回だけ）
        self.answers = []             # 端末の問いへの答え（無ければ「はい」）
        self.asked = []
        self.killed = []
        self.opened = []
        self.on_wait = []             # 待つたびに呼ぶ（相手の側の動きを真似る）
        self.restore_saw = []
        self.children = {}            # 橋の番号 → 子の番号（kill_ で一緒に消す）

    # 偽の run
    def run_(self, argv, **kw):
        if argv[0] == "tmux":
            return subprocess.CompletedProcess(argv, 1, "", "no server")
        if argv[0] == "git":
            return subprocess.run(argv, env=GIT_ENV, **kw)
        if argv[0] == "gh":
            self.assertEqual(argv[1], "api")
            if "--paginate" in argv:
                self.assertIn("issues/1/comments?since=", argv[3])
                self.assertIn("author_association", argv[-1])
                rows = [f"OWNER\t{c}" for c in self.comments] + [f"NONE\t{c}" for c in self.foreign]
                return subprocess.CompletedProcess(argv, 0, "".join(r + "\n" for r in rows), "")
            if argv[2:] == [f"repos/{role.MARK_DEST}", "--jq", ".full_name"]:
                return subprocess.CompletedProcess(argv, 0, role.MARK_DEST + "\n", "")
            self.assertEqual(argv[2], f"repos/{role.MARK_DEST}/contents/{role.MARK}")
            body = base64.b64encode(json.dumps(self.mark).encode()).decode()
            return subprocess.CompletedProcess(argv, 0, json.dumps({"content": body, "sha": "s"}), "")
        self.assertEqual(argv[:2], [sys.executable, "-I"])
        name, args = os.path.basename(argv[2]), argv[3:]
        self.tools.append((name, args))
        if name == "restore.py" and "--update" in args:
            self.restore_saw.append(dict(self.mark))                         # 差を戻した時の印（相手が手放した後か）
        if name in self.fail_tool:
            return subprocess.CompletedProcess(argv, self.fail_tool.pop(name), "止まった\n", "")
        out = ""
        if name == "preserve.py":
            out = f"=== PRESERVE DONE：snapshots/{MINE if self.side == 'research' else THEIRS}（9 ファイル） ===\n"
        elif name == "envmark.py" and "release" in args:
            self.mark = dict(self.mark, released={"at": "x", "snapshot": args[args.index("--snapshot") + 1], "note": ""})
        elif name == "envmark.py" and "claim" in args:
            self.mark = {"env": ME, "gen": self.mark["gen"] + 1, "since": "y"}
        return subprocess.CompletedProcess(argv, 0, out, "")

    def wait_(self, s):
        self.t += dt.timedelta(seconds=s)
        if self.on_wait:
            self.on_wait.pop(0)()
        elif self.t - T0 > dt.timedelta(hours=10):                             # 試験が待ち続けない
            raise TH.Stop("試験：10 時間を超えて待った")

    def ask_(self, q):
        self.asked.append(q)
        return self.answers.pop(0) if self.answers else "はい"

    def kill_(self, pid, sig):
        self.killed.append((pid, sig))
        for p in [pid] + self.children.get(pid, []):                         # 橋が止まると子も消える形
            shutil.rmtree(os.path.join(self.proc, str(p)))

    def see(self, pid, argv, cwd, st="100"):
        d = os.path.join(self.proc, str(pid))
        os.makedirs(d)
        with open(os.path.join(d, "cmdline"), "wb") as f:
            f.write(b"\0".join(a.encode() for a in argv) + b"\0")
        os.symlink(cwd, os.path.join(d, "cwd"))
        with open(os.path.join(d, "stat"), "w") as f:
            f.write(f"{pid} (claude) S " + " ".join(["0"] * 18) + f" {st} 0\n")

    def main(self, *args, environ=None):
        out = io.StringIO()
        code = TH.main(["--work", self.work, *args], run=self.run_, out=out, ask=self.ask_, now=lambda: self.t,
                       wait=self.wait_, proc=self.proc, kill=self.kill_,
                       fg=lambda argv, cwd: self.opened.append(os.path.basename(cwd)) or 0,
                       environ={} if environ is None else environ)
        return code, out.getvalue()

    def names(self):
        return [(n, a[a.index("--work") + 2] if "--work" in a and len(a) > a.index("--work") + 2 else "") for n, a in self.tools]


class ResearchTests(World):
    side = "research"

    def backup_side(self):
        """予備の側：取って、確かめて、手放す（今の側の待ちの間に）。"""
        def take():
            self.mark = {"env": OTHER, "gen": 4, "since": "z", "after_release": {"snapshot": MINE}}
        def give():
            self.mark = dict(self.mark, released={"at": "w", "snapshot": THEIRS, "note": ""})
        return [take, give]

    def test_whole_research_side_beta(self):
        self.see(501, ["claude", "rc"], self.work)
        self.on_wait = [lambda: self.comments.append(TH.READY + "（S1 の 1 行）")] + self.backup_side()
        code, out = self.main("research", "--form", "beta")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.asked), 3)
        self.assertEqual(self.killed, [(501, signal.SIGTERM)])
        seq = [(n, a[a.index("--work") + 2:] if "--work" in a else a) for n, a in self.tools]
        self.assertEqual(seq[0], ("preserve.py", []))
        self.assertEqual(seq[1], ("envmark.py", ["release", "--snapshot", MINE]))
        self.assertEqual(seq[2], ("restore.py", ["--expect-base", MINE, "--dry-run"]))   # 空流しの後に書く
        self.assertEqual(seq[3], ("restore.py", ["--expect-base", MINE]))
        self.assertEqual(self.tools[2][1][:3], ["--update", "--snapshot", THEIRS])
        self.assertTrue(self.restore_saw and all("released" in m and m["env"] == OTHER for m in self.restore_saw))  # 取っただけでは進まない
        self.assertEqual(seq[4], ("envmark.py", ["claim", "--from", OTHER, "--old-stopped", "--note", "v0.5 の通し：戻し"]))
        starts = [a for n, a in self.tools if n == "role.py"]
        self.assertEqual([a[a.index("start") + 1] for a in starts], list("abcdefg"))
        self.assertTrue(all(a[-1] == "--ask" for a in starts))
        self.assertIn("=== THROUGH DONE：research ===", out)
        with open(os.path.join(self.work, ".arh-through", "research.json")) as f:
            st = json.load(f)
        self.assertEqual(os.stat(os.path.join(self.work, ".arh-through", "research.json")).st_mode & 0o777, 0o600)
        self.assertEqual(len(st["done"]), 9)

    def test_alpha_only_tells(self):
        self.comments = [TH.READY]
        self.on_wait = self.backup_side()
        code, out = self.main("research", "--form", "alpha")
        self.assertEqual(code, 0, out)
        self.assertFalse([1 for n, _ in self.tools if n == "role.py"])
        self.assertIn("形 alpha：橋", out)

    def test_quoted_marker_is_not_ready(self):
        """1 行目だけを読む：引用された印の文では進まない（F 自身の 1 行目だけ）。"""
        self.comments = ["【B 総監督】ほかの文"]
        def stop_here():
            raise TH.Stop("試験：待ちを打ち切る")
        self.on_wait = [stop_here]
        code, out = self.main("research", "--form", "beta")
        self.assertEqual(code, 1)
        self.assertEqual(self.asked, [])

    def test_marker_by_outsider_is_not_ready(self):
        """C の #211：書き手が NONE（誰でも）の「準備：済み」では進まない。"""
        self.foreign = [TH.READY]
        def stop_here():
            raise TH.Stop("試験：待ちを打ち切る")
        self.on_wait = [stop_here]
        code, out = self.main("research", "--form", "beta")
        self.assertEqual(code, 1, out)
        self.assertEqual((self.asked, self.killed, self.tools), ([], [], []))

    def test_no_answer_changes_nothing(self):
        self.comments = [TH.READY]
        self.see(501, ["claude", "rc"], self.work)
        self.answers = ["はい", "いいえ"]
        code, out = self.main("research", "--form", "beta")
        self.assertEqual(code, 1)
        self.assertIn("何も変えていない（橋も止めていない）", out)
        self.assertEqual((self.killed, self.tools), ([], []))

    def test_unsaved_work_stops_before_the_bridge(self):
        self.comments = [TH.READY]
        self.see(501, ["claude", "rc"], self.work)
        repo = os.path.join(self.work, "session-g", "ai-research-harness")
        os.makedirs(repo)
        for args in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "x"]):
            subprocess.run(["git", *args], cwd=repo, check=True, env=GIT_ENV, capture_output=True)
        with open(os.path.join(repo, "dirty.txt"), "w") as f:
            f.write("x\n")
        code, out = self.main("research", "--form", "beta")
        self.assertEqual(code, 1, out)
        self.assertIn("取りこぼしが在る", out)
        self.assertEqual((self.killed, self.tools), ([], []))

    def test_bridge_with_changed_start_time_is_not_killed(self):
        self.comments = [TH.READY]
        self.see(501, ["claude", "rc"], self.work)
        real = TH.Through.stime
        calls = []
        def flip(t, pid):
            calls.append(pid)
            return "100" if len(calls) == 1 else "999"
        TH.Through.stime = flip
        self.addCleanup(setattr, TH.Through, "stime", real)
        code, out = self.main("research", "--form", "beta")
        self.assertEqual(code, 1, out)
        self.assertIn("起動の時刻を読めない・替わった", out)
        self.assertEqual(self.killed, [])

    def test_bridge_children_must_go_too(self):
        """E の #211 の Major 1：橋の子（作業の場所が <作業>）が残れば進まない。子が橋と一緒に消えれば進む。"""
        self.comments = [TH.READY]
        self.see(501, ["claude", "rc"], self.work)
        self.see(502, ["/opt/fake-place/claude/versions/9.9.9", "--print", "x"], self.work)
        code, out = self.main("research", "--form", "beta")                    # 子が残る
        self.assertEqual(code, 1, out)
        self.assertIn("そのほかの claude の処理（番号 502", out)
        self.assertEqual(self.tools, [])                                          # 保全も手放しもしない
        shutil.rmtree(os.path.join(self.work, ".arh-through"))
        self.see(511, ["claude", "rc"], self.work)
        self.children = {511: [502]}
        self.on_wait = [lambda: None, lambda: None] + [  # 予備の側
            lambda: setattr(self, "mark", {"env": OTHER, "gen": 4, "since": "z"}),
            lambda: setattr(self, "mark", {"env": OTHER, "gen": 4, "since": "z",
                                           "released": {"at": "w", "snapshot": THEIRS, "note": ""}})]
        code, out = self.main("research", "--form", "alpha")
        self.assertEqual(code, 0, out)

    def test_one_failed_read_does_not_break_the_wait(self):
        """E の #211 の Major 3：gh の一時の失敗で待ちを止めない。続けて 60 回で止まる。"""
        real = self.run_
        fails = [1]
        def run(argv, **kw):
            if "--paginate" in argv and fails and fails.pop():
                return subprocess.CompletedProcess(argv, 1, "", "HTTP 502")
            return real(argv, **kw)
        self.run_ = run
        self.comments = [TH.READY]
        self.answers = ["いいえ"]                                                 # 準備の後の問いで止める（待ちは通った）
        code, out = self.main("research", "--form", "beta")
        self.assertIn("読めない（#1 のコメントを読めない（gh の終了 1））：次の回に読み直す（続けて 1 回）", out)
        self.assertIn("人の確かめが「はい」でない", out)
        shutil.rmtree(os.path.join(self.work, ".arh-through"))
        self.run_ = lambda argv, **kw: subprocess.CompletedProcess(argv, 1, "", "HTTP 502") if "--paginate" in argv else real(argv, **kw)
        code, out = self.main("research", "--form", "beta")
        self.assertEqual(code, 1)
        self.assertIn("続けて 60 回読めない", out)

    def test_failures_must_be_in_a_row(self):
        """読めた回が挟まれば数え直す：交互の失敗が 60 回を超えても止まらない。"""
        real = self.run_
        n = [0]
        def run(argv, **kw):
            if "--paginate" in argv:
                n[0] += 1
                if n[0] > 140:
                    self.comments = [TH.READY]
                elif n[0] % 2:
                    return subprocess.CompletedProcess(argv, 1, "", "HTTP 502")
            return real(argv, **kw)
        self.run_ = run
        self.answers = ["いいえ"]
        code, out = self.main("research", "--form", "beta")
        self.assertNotIn("続けて 60 回読めない", out)
        self.assertIn("人の確かめが「はい」でない", out)

    def test_bridge_that_does_not_stop(self):
        self.comments = [TH.READY]
        self.see(501, ["claude", "rc"], self.work)
        self.kill_ = lambda pid, sig: self.killed.append((pid, sig))           # 信号を送っても残る
        code, out = self.main("research", "--form", "beta")
        self.assertEqual(code, 1, out)
        self.assertIn("60 秒で止まらない", out)
        self.assertEqual(self.tools, [])                                          # 保全も手放しもしない

    def test_rerun_skips_done_steps(self):
        """端末が閉じた・途中で止まった：同じ文をもう 1 回で、済んだ段を飛ばして続ける（取り消しではない）。"""
        self.comments = [TH.READY]
        self.see(501, ["claude", "rc"], self.work)
        self.on_wait = self.backup_side()
        self.fail_tool = {"restore.py": 1}
        code, out = self.main("research", "--form", "beta")
        self.assertEqual(code, 1, out)
        self.assertIn("envmark.py release --cancel", out)
        n_asked, n_tools = len(self.asked), len(self.tools)
        code, out = self.main("research", "--form", "beta")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.asked), n_asked)                               # 問い直さない
        self.assertIn("== 済み（飛ばす）：手放す", out)
        self.assertEqual([n for n, _ in self.tools[n_tools:]][:3], ["restore.py", "restore.py", "envmark.py"])
        self.assertFalse([a for n, a in self.tools if n == "envmark.py" and "--cancel" in a])

    def test_claude_session_refuses(self):
        code, out = self.main("research", "--form", "beta", environ={"CLAUDECODE": "1"})
        self.assertEqual(code, 1)
        self.assertIn("Claude の会話の中では流さない", out)
        self.assertEqual(self.tools, [])

    def test_mark_not_here_stops_before_closing(self):
        self.comments = [TH.READY]
        self.see(501, ["claude", "rc"], self.work)
        self.mark = {"env": OTHER, "gen": 3, "since": "x"}
        code, out = self.main("research", "--form", "beta")
        self.assertEqual(code, 1, out)
        self.assertEqual(self.killed, [])

    def test_unreadable_mark_while_waiting_keeps_waiting(self):
        self.comments = [TH.READY]
        bad = []
        def broken():
            self.mark = {"env": "壊れ"}
            bad.append(1)
        def fixed():
            self.mark = {"env": OTHER, "gen": 4, "since": "z", "released": {"at": "w", "snapshot": THEIRS, "note": ""}}
        self.on_wait = [broken, fixed]
        code, out = self.main("research", "--form", "alpha")
        self.assertEqual(code, 0, out)
        self.assertIn("読めない（印の中身が壊れている）：次の回に読み直す", out)


class BackupTests(World):
    side = "backup"

    def setUp(self):
        super().setUp()
        with open(os.path.join(self.work, ".arh-env"), "w") as f:
            f.write(OTHER + "\n")
        self.mark = {"env": ME, "gen": 3, "since": "x"}

    def run_(self, argv, **kw):
        if os.path.basename(argv[2] if len(argv) > 2 else "") == "envmark.py" and "claim" in argv:
            self.tools.append(("envmark.py", argv[3:]))
            self.mark = {"env": OTHER, "gen": self.mark["gen"] + 1, "since": "y"}
            return subprocess.CompletedProcess(argv, 0, "", "")
        return super().run_(argv, **kw)

    def research_gives(self):
        self.mark = dict(self.mark, released={"at": "w", "snapshot": MINE, "note": ""})

    def test_backup_stops_before_trust_without_gates(self):
        """#1 B 7523989988：環境の移しの先で、門の無いクローンか pin の不一致が在れば、信頼の問い・役割の起動の前に止まる。"""
        self.fail_tool["restore.py"] = 1
        code, out = self.main("backup")
        self.assertEqual(code, 1)
        self.assertIn("restore.py", out)
        self.assertEqual(self.opened, [])
        self.assertFalse([a for n, a in self.tools if n == "role.py"])
        self.assertEqual([(n, a[a.index("--work") + 2:]) for n, a in self.tools if n == "restore.py"], [("restore.py", ["--check-gates"])])

    def test_whole_backup_side(self):
        self.on_wait = [self.research_gives, lambda: self.comments.append(TH.DONE)]
        code, out = self.main("backup")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.opened, [f"session-{r}" for r in "abcdefg"])     # 信頼の答え：7 つの場所で開く
        self.assertEqual(len(self.asked), 7)
        seq = [(n, a[a.index("--work") + 2:] if "--work" in a else a) for n, a in self.tools]
        self.assertEqual(seq[0], ("switch.py", ["check"]))
        self.assertEqual(seq[1], ("restore.py", ["--check-gates"]))                # 門と pin の読み（#1 B 7523989988）
        self.assertEqual(seq[2], ("restore.py", ["--dry-run"]))
        self.assertEqual(self.tools[2][1][:3], ["--update", "--snapshot", MINE])
        self.assertTrue(self.restore_saw and all("released" in m and m["env"] == ME for m in self.restore_saw))
        self.assertNotIn("--expect-base", self.tools[2][1])
        self.assertEqual(seq[3], ("restore.py", []))
        self.assertEqual(seq[4], ("envmark.py", ["claim", "--from", ME, "--old-stopped", "--note", "v0.5 の通し"]))
        self.assertEqual([a[a.index("start") + 1] for n, a in self.tools if n == "role.py"], list("abcdefg"))
        self.assertEqual(seq[-2], ("preserve.py", []))
        self.assertEqual(seq[-1], ("envmark.py", ["release", "--snapshot", THEIRS]))
        self.assertIn("=== THROUGH DONE：backup ===", out)

    def test_cap_of_four_hours(self):
        self.on_wait = [self.research_gives]                                     # B の印は来ない
        code, out = self.main("backup")
        self.assertEqual(code, 0, out)
        self.assertIn("上限の 4 時間を過ぎた", out)
        self.assertLessEqual(self.t - T0, dt.timedelta(hours=4, minutes=2))
        with open(os.path.join(self.work, ".arh-through", "backup.json")) as f:
            self.assertTrue(json.load(f)["capped"])

    def test_trust_not_answered_is_asked_again_on_rerun(self):
        self.answers = ["はい", "いいえ"]
        def stop_here():
            raise TH.Stop("試験：待ちを打ち切る")
        self.on_wait = [stop_here]
        code, out = self.main("backup")
        self.assertEqual(code, 1, out)
        with open(os.path.join(self.work, ".arh-through", "backup.json")) as f:
            self.assertEqual(json.load(f)["trusted"], ["a", "c", "d", "e", "f", "g"])
        self.opened = []
        self.on_wait = [stop_here]
        self.main("backup")
        self.assertEqual(self.opened, ["session-b"])                             # 答えていない場所だけ開き直す

    def test_done_by_outsider_does_not_end_the_check(self):
        """C の #211：書き手が NONE の「確かめ終わり」では止めない（上限まで待つ）。"""
        self.on_wait = [self.research_gives, lambda: self.foreign.append(TH.DONE)]
        code, out = self.main("backup")
        self.assertEqual(code, 0, out)
        self.assertIn("上限の 4 時間を過ぎた", out)

    def test_untrusted_role_is_not_started(self):
        self.answers = ["はい", "いいえ"]                                         # b だけ答えていない
        self.on_wait = [self.research_gives, lambda: self.comments.append(TH.DONE)]
        code, out = self.main("backup")
        self.assertEqual(code, 0, out)
        self.assertEqual([a[a.index("start") + 1] for n, a in self.tools if n == "role.py"], list("acdefg"))
        self.assertIn("起こせなかった役割：b", out)

    def test_mark_pointing_here_stops(self):
        self.mark = {"env": OTHER, "gen": 3, "since": "x"}
        code, out = self.main("backup")
        self.assertEqual(code, 1)
        self.assertIn("印がこの環境を指している", out)
        self.assertEqual(self.opened, [])

    def test_roles_not_started_are_counted(self):
        self.on_wait = [self.research_gives, lambda: self.comments.append(TH.DONE)]
        real = self.run_
        def run(argv, **kw):
            if os.path.basename(argv[2] if len(argv) > 2 else "") == "role.py" and "start" in argv and argv[argv.index("start") + 1] in "bd":
                self.tools.append(("role.py", argv[3:]))
                return subprocess.CompletedProcess(argv, 1, "=== ROLE STOP：信頼の問い ===\n", "")
            return real(argv, **kw)
        self.run_ = run
        code, out = self.main("backup")
        self.assertEqual(code, 0, out)
        self.assertIn("起こせなかった役割：b・d", out)


class TtyTests(unittest.TestCase):
    def test_tty_ask_on_a_real_pseudo_terminal(self):
        """E の #216 の Major 1：本物の擬似端末で問い、答えを読む（"r+" の 1 つで開く形は seek できず落ちた）。"""
        import pty
        m, s = pty.openpty()
        self.addCleanup(os.close, m)
        self.addCleanup(os.close, s)
        os.write(m, "はい\n".encode())
        self.assertEqual(TH.tty_ask("問い", os.ttyname(s)), "はい")
        shown = os.read(m, 4096).decode("utf-8", "replace")
        self.assertIn("問い（はい／いいえ）：", shown)


if __name__ == "__main__":
    unittest.main()
