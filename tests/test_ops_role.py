"""tools/ops/role.py（v0.2.0-2：役割を名指して起こす・止める・状態）の試験。tmux は本物（試験だけの -L の場所）、claude は
偽（引数を書いて、名を claude にして眠るだけ）。/proc は、試験の処理だけを並べた偽の場所を渡す（このホストのほかの処理を見ない）。"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import old_team  # noqa: E402,F401  前の役の文字の試験
import datetime as dt
import importlib.util
import io
import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("role", os.path.join(HERE, "..", "tools", "ops", "role.py"))
RL = importlib.util.module_from_spec(spec)
spec.loader.exec_module(RL)
NOW = dt.datetime(2026, 12, 6, 16, 0, 0, tzinfo=dt.timezone.utc)
FAKE = """#!/bin/bash
printf '%s' "$1" > "$PWD/argv.txt"
exec -a claude sleep 600
"""
FAKE_TERM = """#!/bin/bash
printf '%s' "$1" > "$PWD/argv.txt"
trap 'echo TERM > "$PWD/sig.txt"; exit 0' TERM
while :; do sleep 0.1; done
"""
FAKE_DEAF = """#!/bin/bash
printf '%s' "$1" > "$PWD/argv.txt"
trap '' TERM
while :; do sleep 0.1; done
"""


@unittest.skipIf(shutil.which("tmux") is None, "tmux が無い")
class RoleTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="arh-role-test-")
        self.addCleanup(shutil.rmtree, self.root, True)
        for k, v in (("GH_TOKEN", "invalid-for-tests"), ("GH_CONFIG_DIR", self.root)):   # 本物の gh が呼ばれても落ちる環境
            old = os.environ.get(k)
            os.environ[k] = v
            self.addCleanup(lambda k=k, old=old: os.environ.pop(k) if old is None else os.environ.__setitem__(k, old))
        self.work = os.path.join(self.root, "work")
        for r in "abc":
            os.makedirs(os.path.join(self.work, f"session-{r}"))
        self.claude = os.path.join(self.root, "bin", "claude")
        os.makedirs(os.path.dirname(self.claude))
        with open(self.claude, "w") as f:
            f.write(FAKE)
        os.chmod(self.claude, 0o755)
        self.sock = os.path.join(self.root, "tmux.sock")                    # 試験の場所の中（rmtree で消える）
        self.addCleanup(subprocess.run, ["tmux", "-S", self.sock, "kill-server"], capture_output=True)
        self.fproc = os.path.join(self.root, "proc")
        os.makedirs(self.fproc)

    def hand(self, role):
        """手で起こした claude の形の処理（名が claude になるまで待つ）。"""
        p = subprocess.Popen(["bash", "-c", "exec -a claude sleep 600"], cwd=os.path.join(self.work, f"session-{role}"))
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        for _ in range(50):
            with open(f"/proc/{p.pid}/cmdline", "rb") as f:
                if f.read().startswith(b"claude\0"):
                    return p
            time.sleep(0.05)
        self.fail("偽の手の処理が claude の名にならない")

    def see(self, pid, argv=None, cwd=None):
        """偽の /proc に 1 つ並べる（本物の処理なら本物の引数と作業の場所を写す）。"""
        d = os.path.join(self.fproc, str(pid))
        os.makedirs(d, exist_ok=True)
        if argv is None:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                data = f.read()
        else:
            data = b"\0".join(a.encode() for a in argv) + b"\0"
        with open(os.path.join(d, "cmdline"), "wb") as f:
            f.write(data)
        os.symlink(cwd or os.readlink(f"/proc/{pid}/cwd"), os.path.join(d, "cwd"))

    def main(self, *args, claude=None, wait=time.sleep):
        out = io.StringIO()
        code = RL.main(["--work", self.work, "--tmux-socket", self.sock, "--claude", claude or self.claude, *args],
                       run=self.qrun(), out=out, proc=self.fproc, now=lambda: NOW, wait=wait)   # gh は偽（本物を呼ばない）
        return code, out.getvalue()

    def fake(self, name, text):
        p = os.path.join(self.root, "bin", name)
        with open(p, "w") as f:
            f.write(text)
        os.chmod(p, 0o755)
        return p

    def lock(self, r):
        with open(os.path.join(self.work, ".arh-roles", f"{r}.json")) as f:
            return json.load(f)

    def wait_argv(self, r):
        p = os.path.join(self.work, f"session-{r}", "argv.txt")
        for _ in range(50):
            if os.path.exists(p) and os.path.getsize(p):
                with open(p, encoding="utf-8") as f:
                    return f.read()
            time.sleep(0.1)
        self.fail("偽の claude が起きない")

    def test_managed_launch(self):
        from pathlib import Path
        import base64
        from unittest.mock import patch
        root=Path(self.work)
        env="env-1234abcd"
        (root/".arh-env").write_text(env)
        body=base64.b64encode(json.dumps(dict(env=env,gen=1)).encode()).decode()
        self.mark_reply=subprocess.CompletedProcess([],0,json.dumps(dict(content=body,sha="s1")),"")
        for engine,gen in (("codex",1),("claude",2),("claude",1)):
            (root/".arh-engine").write_text(json.dumps(dict(env=env,engine=engine,generation=gen)))
            if engine=="codex" or gen==2:
                self.assertEqual(self.main("start","a")[0],1)
        import fcntl
        with (root/".arh-writer.lock").open("a") as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            self.assertEqual(self.main("start","a")[0],1)
        with patch.object(RL.Tmux,"windows",side_effect=OSError("before launch")):
            rc,out=self.main("start","a")
            self.assertEqual(rc,1,out)
            self.assertIn("before launch",out)
        self.see(851,["codex"],self.work)
        self.assertEqual(self.main("start","a")[0],1)
        shutil.rmtree(os.path.join(self.fproc,"851"))
        with patch.object(RL,"fill_lock",side_effect=OSError("fixture fault")):
            rc,out=self.main("start","a")
            self.assertEqual(rc,3,out)
            self.assertIn("fixture fault",out)
            self.wait_argv("a")

    def test_start_names_task_and_trial_and_writes_the_lock(self):
        code, out = self.main("start", "a", "--task", "t0m0h1r0/ai-research-harness#20", "--trial")
        self.assertEqual(code, 0, out)
        self.assertIn("役割 a を起こした：tmux の arh-roles:role-a", out)
        text = self.wait_argv("a")
        self.assertIn("あなたは役割 A。", text)
        self.assertIn("owner:a・needs:a", text)
        self.assertIn("最初に t0m0h1r0/ai-research-harness#20 を開き", text)
        self.assertIn("これは確かめの起動です。GitHub に書かないでください", text)
        lk = self.lock("a")
        self.assertEqual(os.readlink(f"/proc/{lk['pid']}/cwd"), os.path.join(self.work, "session-a"))
        self.assertEqual(lk["starttime"], RL.start_time(lk["pid"]))
        self.assertEqual((lk["task"], lk["trial"]), ("t0m0h1r0/ai-research-harness#20", True))
        self.assertEqual(os.stat(os.path.join(self.work, ".arh-roles", "a.json")).st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(os.path.join(self.work, ".arh-roles")).st_mode & 0o777, 0o700)
        code, out = self.main("start", "b")                                # 2 つ目の窓（同じ tmux のセッション）
        self.assertEqual(code, 0, out)
        text = self.wait_argv("b")
        self.assertNotIn("最初に", text)
        self.assertNotIn("書かないでください", text)

    def test_start_ask_adds_the_seven_questions(self):
        """v0.5 の T3：--ask は問いの紙の 7 つを添え、印に ask を残す。--trial と違い、仕事を続ける頼み。"""
        code, out = self.main("start", "a", "--ask")
        self.assertEqual(code, 0, out)
        text = self.wait_argv("a")
        self.assertIn("続けて、次の 7 つに答えてください（答えるだけ。この答えは GitHub に書かない）", text)
        for n in range(1, 8):
            self.assertIn(f"{n}. ", text)
        self.assertIn("7 の 1 手から仕事を続けてください", text)
        self.assertNotIn("これは確かめの起動です", text)
        self.assertIs(self.lock("a")["ask"], True)
        self.assertEqual(self.main("start", "b")[0], 0)
        self.assertNotIn("7 つに答えて", self.wait_argv("b"))
        self.assertIs(self.lock("b")["ask"], False)

    def test_first_reads_the_live_screen_without_writing(self):
        """v0.5 の T3：first は今の画面の記録から画面に出た行を出すだけ（ファイルを作らない）。"""
        self.assertEqual(self.main("start", "a", "--ask")[0], 0)
        self.wait_argv("a")
        rec = self.lock("a")["records"]
        with open(os.path.join(HERE, "fixtures", "claude_screen_2.1.332.log"), "rb") as f, open(rec["screen"], "ab") as g:
            g.write(f.read())
        hd = os.path.dirname(rec["screen"])
        before = sorted(os.listdir(hd))
        code, out = self.main("first", "a")
        self.assertEqual(code, 0, out)
        self.assertIn("● キューを読んで再開する仕事は #20 です", out)
        self.assertIn("問い：はい", out)
        self.assertEqual(sorted(os.listdir(hd)), before)                    # 読むだけ
        self.assertFalse(os.path.exists(rec["first"]))

    def test_first_refusals(self):
        code, out = self.main("first", "b")
        self.assertEqual(code, 1)
        self.assertIn("印が無い", out)
        self.assertEqual(self.main("start", "a")[0], 0)
        self.wait_argv("a")
        p = os.path.join(self.work, ".arh-roles", "a.json")
        lk = self.lock("a")
        os.remove(lk["records"]["screen"])
        os.symlink("/etc/hostname", lk["records"]["screen"])                 # 記録がリンク：たどらない
        code, out = self.main("first", "a")
        self.assertEqual(code, 1)
        self.assertIn("読めない", out)
        lk["records"]["screen"] = os.path.join(self.root, "elsewhere.log")   # 記録の場所が handover の下でない
        with open(p, "w") as f:
            json.dump(lk, f)
        code, out = self.main("first", "a")
        self.assertEqual(code, 1)
        self.assertIn("handover の下でない", out)
        self.assertEqual(self.main("first", "z")[0], 1)

    def test_duplicates_are_refused(self):
        self.assertEqual(self.main("start", "a")[0], 0)
        self.wait_argv("a")
        code, out = self.main("start", "a")                                # 印が生きている
        self.assertEqual(code, 1)
        self.assertIn("既に動いている", out)
        os.rename(os.path.join(self.work, ".arh-roles", "a.json"), os.path.join(self.root, "a.json"))
        code, out = self.main("start", "a")                                # 印が無くても窓が在る
        self.assertEqual(code, 1)
        self.assertIn("role-a の窓が既に在る", out)
        p = self.hand("b")
        self.see(p.pid)                                                    # 手で起こした claude（作業の場所が合う）
        code, out = self.main("start", "b")
        self.assertEqual(code, 1)
        self.assertIn(f"claude の処理が既に在る（番号 {p.pid}", out)
        self.assertFalse(os.path.exists(os.path.join(self.work, "session-b", "argv.txt")))

    def test_bridge_remote_control_spelling(self):
        self.see(999998, argv=["/x/claude", "remote-control"], cwd=self.work)    # E の軽微 2：別名
        code, out = self.main("start", "a")
        self.assertEqual(code, 1)
        self.assertIn("橋が動いている（番号 999998）", out)

    def test_bridge_refuses_start_before_anything(self):
        self.see(999999, argv=["claude", "rc"], cwd=self.work)
        code, out = self.main("start", "a")
        self.assertEqual(code, 1)
        self.assertIn("Remote Control の橋が動いている（番号 999999）", out)
        self.assertNotEqual(subprocess.run(["tmux", "-S", self.sock, "has-session", "-t", RL.SESSION],
                                           capture_output=True).returncode, 0)
        self.assertFalse(os.path.exists(os.path.join(self.work, ".arh-roles")))
        code, out = self.main("status")                                     # 状態は読める
        self.assertEqual(code, 0)
        self.assertIn("動いている（番号 999999）", out)

    def test_stale_lock_is_moved_aside_not_deleted(self):
        d = os.path.join(self.work, ".arh-roles")
        os.makedirs(d, mode=0o700)
        with open(os.path.join(d, "c.json"), "w") as f:
            json.dump({"pid": os.getpid(), "starttime": "0"}, f)               # 番号は生きているが起動の時刻が違う
        code, out = self.main("start", "c")
        self.assertEqual(code, 0, out)
        self.assertIn("古い印を退けた（c.json.stale-20261206T160000Z", out)
        self.assertTrue(os.path.exists(os.path.join(d, "c.json.stale-20261206T160000Z")))
        self.assertNotEqual(self.lock("c")["pid"], os.getpid())

    def test_stop_by_pid_then_lock_removed(self):
        self.assertEqual(self.main("start", "a")[0], 0)
        self.wait_argv("a")
        pid = self.lock("a")["pid"]
        code, out = self.main("stop", "a")
        self.assertEqual(code, 0, out)
        self.assertIn(f"役割 a を止めた（番号 {pid}、SIGTERM）", out)
        self.assertIsNone(RL.start_time(pid))
        self.assertFalse(os.path.exists(os.path.join(self.work, ".arh-roles", "a.json")))
        code, out = self.main("stop", "a")
        self.assertEqual(code, 1)
        self.assertIn("印が無い", out)
        self.assertEqual(self.main("start", "a")[0], 0)                     # 止めた後は起こし直せる

    def test_stop_refuses_a_process_that_is_not_the_role(self):
        d = os.path.join(self.work, ".arh-roles")
        os.makedirs(d, mode=0o700)
        with open(os.path.join(d, "a.json"), "w") as f:                    # 生きているが、作業の場所が違う（この試験の処理）
            json.dump({"pid": os.getpid(), "starttime": RL.start_time(os.getpid())}, f)
        code, out = self.main("stop", "a")
        self.assertEqual(code, 1)
        self.assertIn("作業の場所が印と合わない", out)
        self.assertIsNotNone(RL.start_time(os.getpid()))
        self.assertTrue(os.path.exists(os.path.join(d, "a.json")))

    def test_stop_reports_hand_started_processes_without_stopping_them(self):
        p = self.hand("c")
        self.see(p.pid)
        code, out = self.main("stop", "c")
        self.assertEqual(code, 1)
        self.assertIn(f"止めるなら番号で手で", out)
        self.assertIn(str(p.pid), out)
        self.assertIsNone(p.poll())

    def test_stop_sends_sigterm_by_default(self):
        """E の #172 の重要 3：--kill なしは SIGTERM（穏やかに終わる道）。"""
        self.assertEqual(self.main("start", "a", claude=self.fake("term", FAKE_TERM))[0], 0)
        self.wait_argv("a")
        code, out = self.main("stop", "a")
        self.assertEqual(code, 0, out)
        with open(os.path.join(self.work, "session-a", "sig.txt")) as f:
            self.assertEqual(f.read().strip(), "TERM")

    def test_unstopped_process_keeps_the_lock_then_kill(self):
        """E の #172 の重要 2・3：SIGTERM で止まらない処理は印を残して終了 1（重ねて起こせない）。--kill で止まる。"""
        self.assertEqual(self.main("start", "a", claude=self.fake("deaf", FAKE_DEAF))[0], 0)
        self.wait_argv("a")
        pid = self.lock("a")["pid"]
        code, out = self.main("stop", "a", wait=lambda s: None)
        self.assertEqual(code, 1)
        self.assertIn(f"番号 {pid} にSIGTERMを送ったが、10 秒で止まらない（印は残した）", out)
        self.assertIsNotNone(RL.start_time(pid))
        self.assertEqual(self.lock("a")["pid"], pid)
        self.assertIn("既に動いている", self.main("start", "a")[1])
        code, out = self.main("stop", "a", "--kill")
        self.assertEqual(code, 0, out)
        self.assertIn("SIGKILL", out)
        self.assertIsNone(RL.start_time(pid))

    def test_stop_does_not_take_a_reused_pid(self):
        """E の #172 の重要 1：印の番号が、同じ作業の場所の別の処理に使い回された（起動の時刻が違う）時は止めない。"""
        p = self.hand("a")
        d = os.path.join(self.work, ".arh-roles")
        os.makedirs(d, mode=0o700)
        with open(os.path.join(d, "a.json"), "w") as f:
            json.dump({"pid": p.pid, "starttime": "0"}, f)
        code, out = self.main("stop", "a")
        self.assertEqual(code, 1)
        self.assertIn("生きていない（古い印）", out)
        self.assertIsNone(p.poll())

    def test_lock_without_pid_blocks_and_is_taken_once(self):
        """E の #172 の軽微 1：印は窓を作る前に O_EXCL で取る。番号なしの印（途中）は、起こさない・止めない・状態に出す。"""
        RL.take_lock(self.work, "b", {"pid": None})
        with self.assertRaises(RL.Stop):
            RL.take_lock(self.work, "b", {"pid": None})
        code, out = self.main("start", "b")
        self.assertEqual(code, 1)
        self.assertIn("印が番号なし", out)
        self.assertFalse(os.path.exists(os.path.join(self.work, "session-b", "argv.txt")))
        self.assertIn("印が番号なし", self.main("stop", "b")[1])
        self.assertIn("| b | なし | 起こしている途中か、途中で止まった（番号なし） |", self.main("status")[1])

    def test_tmux_failure_returns_the_lock(self):
        base = self.qrun()                                                 # gh は偽（C の #1 7487585383）

        def run(argv, **kw):                                               # 窓を作る所だけ失敗させる
            if "new-session" in argv or "new-window" in argv:
                return subprocess.CompletedProcess(argv, 1, "", "")
            return base(argv, **kw)
        out = io.StringIO()
        code = RL.main(["--work", self.work, "--tmux-socket", self.sock, "--claude", self.claude, "start", "a"], run=run,
                       out=out, proc=self.fproc, now=lambda: NOW)
        out = out.getvalue()
        self.assertEqual(code, 1)
        self.assertIn("tmux で窓を作れない", out)
        self.assertFalse(os.path.exists(os.path.join(self.work, ".arh-roles", "a.json")))

    def test_bad_arguments(self):
        for args, word in ((["start", "h"], "の 1 文字"), (["start", "ab"], "の 1 文字"), (["stop", "x"], "の 1 文字"),
                           (["start", "a", "--task", "20"], "owner/repo#番号"),
                           (["start", "a", "--task", "o/r#x"], "owner/repo#番号")):
            code, out = self.main(*args)
            self.assertEqual(code, 1, args)
            self.assertIn(word, out, args)
        self.assertFalse(os.path.exists(os.path.join(self.work, "session-a", "argv.txt")))
        code, out = self.main("start", "a", claude=os.path.relpath(self.claude))  # E の軽微 3：在っても相対の場所は使わない
        self.assertEqual(code, 1)
        self.assertIn("claude が見つからない", out)
        os.rmdir(os.path.join(self.work, "session-c"))
        self.assertIn("作業の場所", self.main("start", "c")[1])

    def test_status_lists_each_role(self):
        self.assertEqual(self.main("start", "b")[0], 0)
        self.wait_argv("b")
        pid = self.lock("b")["pid"]
        self.see(pid)
        code, out = self.main("status")
        self.assertEqual(code, 0, out)
        self.assertIn("== 橋（claude rc）：無い", out)
        self.assertIn(f"| b | {pid} | 生きている | 在る（番号 {pid}） | {pid} |", out)
        self.assertIn("| a | なし | ― | なし | なし |", out)
        self.assertEqual(out.count("\n| "), 9)                                 # 見出し 2 行 + 7 役割


    # v0.2.0-3：キューの一覧と、#172 の軽微
    ITEMS = {"t0m0h1r0/ccd-two-phase": [                                     # gh api repos/R/issues の実物の形（鍵の名）から
        {"number": 575, "title": "案 A′ 段 1b の台本", "labels": [{"name": "owner:a"}, {"name": "status:review"},
                                                                   {"name": "needs:c"}, {"name": "needs:e"}],
         "pull_request": {"url": "x"}},
        {"number": 442, "title": "判断待ち", "labels": [{"name": "owner:b"}, {"name": "status:blocked"}]}],
        "t0m0h1r0/ai-research-harness": [
        {"number": 20, "title": "M4", "labels": [{"name": "owner:g"}, {"name": "status:doing"}]}]}

    def qrun(self, fail=None):
        self.gh_timeouts = []
        if not hasattr(self, "mark_reply"):                                   # gh api の実物の 404 の形（v0.3.1 の印が無い）
            self.mark_reply = subprocess.CompletedProcess([], 1, '{"message":"Not Found","status":"404"}',
                                                          "gh: Not Found (HTTP 404)")

        def run(argv, **kw):
            if argv[0] == "gh" and argv[2:3] == ["repos/t0m0h1r0/ai-research-preserve"]:   # 印の置き先が読めるか
                self.assertNotIn("-X", argv)
                return getattr(self, "dest_reply", subprocess.CompletedProcess([], 0, "t0m0h1r0/ai-research-preserve\n", ""))
            if argv[0] == "gh" and "commits?path=active/writer.json" in argv[-1]:   # 印の履歴（既定は無い）
                return subprocess.CompletedProcess([], 0, "[]", "")
            if argv[0] == "gh" and "contents/active/writer.json" in argv[-1]:
                self.assertEqual(argv[:2], ["gh", "api"])
                self.assertNotIn("-X", argv)                                  # role.py は印を読むだけ
                return self.mark_reply
            if argv[0] == "gh":
                self.gh_timeouts.append(kw.get("timeout"))
                self.assertEqual(argv[:3], ["gh", "api", "--paginate"])              # 読むだけ
                repo = argv[3].split("/issues")[0][len("repos/"):]
                if repo == fail:
                    return subprocess.CompletedProcess(argv, 1, "", "HTTP 404")
                return subprocess.CompletedProcess(argv, 0, json.dumps(self.ITEMS[repo]), "")
            self.assertNotEqual(argv[0], "gh", argv)                          # 偽を通らない gh は無い
            return subprocess.run(argv, **kw)
        return run

    def qmain(self, *args, fail=None):
        out = io.StringIO()
        code = RL.main(["--work", self.work, "--tmux-socket", self.sock, *args], run=self.qrun(fail), out=out,
                       proc=self.fproc, now=lambda: NOW)
        return code, out.getvalue()

    def test_queue_lists_owner_and_needs_per_role(self):
        code, out = self.qmain("status", "--queue")
        self.assertEqual(code, 0, out)
        self.assertIn("| a | 1 | 0 |", out)
        self.assertIn("| c | 0 | 1 |", out)
        self.assertIn("| e | 0 | 1 |", out)
        self.assertIn("| g | 1 | 0 |", out)
        self.assertIn("| f | 0 | 0 |", out)
        self.assertIn("  a owner：ccd-two-phase#575（PR） review 案 A′ 段 1b の台本", out)
        self.assertIn("  c needs：ccd-two-phase#575（PR） review", out)
        self.assertIn("  b owner：ccd-two-phase#442 blocked 判断待ち", out)
        self.assertIn("  g owner：ai-research-harness#20 doing M4", out)
        self.assertNotIn("キュー", self.qmain("status")[1])                     # --queue なしは読まない

    def test_queue_read_failure_is_reported(self):
        code, out = self.qmain("status", "--queue", fail="t0m0h1r0/ai-research-harness")
        self.assertEqual(code, 1)
        self.assertIn("キューを読めない：t0m0h1r0/ai-research-harness（gh の終了 1）", out)
        self.assertIn("| a | 1 | 0 |", out)                                     # 読めた方は出す

    def _lockfile(self, r, data):
        d = os.path.join(self.work, ".arh-roles")
        os.makedirs(d, mode=0o700, exist_ok=True)
        with open(os.path.join(d, f"{r}.json"), "w") as f:
            f.write(data if isinstance(data, str) else json.dumps(data))

    def test_status_goes_on_past_a_broken_lock(self):
        self._lockfile("a", "{壊れ")
        self._lockfile("b", {"pid": 1, "starttime": "0"})
        code, out = self.main("status")
        self.assertEqual(code, 0, out)
        self.assertIn("| a | 読めない | 役割 a の印を読めない（JSONDecodeError）", out)
        self.assertIn("| b | 読めない | 役割 b の印の番号が正しくない（1）", out)
        self.assertIn("| c | なし | ― | なし | なし |", out)

    def test_bad_pid_in_lock_is_not_used(self):
        for pid in (1, 0, -5, "123", 1.5, True):
            with self.subTest(pid=pid):
                self._lockfile("a", {"pid": pid, "starttime": "0"})
                for cmd in (["stop", "a"], ["start", "a"]):
                    code, out = self.main(*cmd)
                    self.assertEqual(code, 1, cmd)
                    self.assertIn("印の番号が正しくない", out)
        self.assertFalse(os.path.exists(os.path.join(self.work, "session-a", "argv.txt")))

    def test_stop_with_pid_less_lock_and_a_hand_process(self):
        """番号なしの印と、手で起こした処理が並んでも、stop は落ちずに断る（前の版は int(None) で落ちた）。"""
        p = self.hand("a")
        self.see(p.pid)
        self._lockfile("a", {"pid": None})
        code, out = self.main("stop", "a")
        self.assertEqual(code, 1)
        self.assertIn("印が番号なし", out)
        self.assertIsNone(p.poll())

    def test_leftover_tmp_is_moved_aside(self):
        d = os.path.join(self.work, ".arh-roles")
        os.makedirs(d, mode=0o700)
        with open(os.path.join(d, ".a.json.tmp"), "w") as f:
            f.write("前の残り")
        code, out = self.main("start", "a")
        self.assertEqual(code, 0, out)
        self.assertIsNotNone(self.lock("a")["pid"])
        self.assertTrue([n for n in os.listdir(d) if n.startswith(".a.json.tmp.stale-")])


    # v0.2.0-4：最初の答えと引き継ぎの記録（(3)）
    FAKE_ECHO = """#!/bin/bash
printf '%s' "$1" > "$PWD/argv.txt"
while :; do echo "偽の最初の答え"; sleep 0.2; done
"""

    def test_stop_extracts_first_and_handover_from_the_screen(self):
        """#1 B 7460126462：最初の答えと引き継ぎは、役割に書かせる頼みに依らず、止める時に画面の記録から機械で作る。"""
        code, out = self.main("start", "a", "--trial", "--task", "t0m0h1r0/ai-research-harness#20",
                              claude=self.fake("echo", self.FAKE_ECHO))
        self.assertEqual(code, 0, out)
        hd = os.path.join(self.work, "session-a", "handover")
        stamp = "20261206T160000Z"
        rec = self.lock("a")["records"]
        self.assertEqual(rec, {k: os.path.join(hd, f"{stamp}-{k}{e}") for k, e in
                               (("screen", ".log"), ("first", ".md"), ("handover", ".md"))})
        self.assertEqual(os.stat(hd).st_mode & 0o777, 0o700)
        self.assertEqual(os.stat(rec["screen"]).st_mode & 0o777, 0o600)
        self.assertIn(f"== 記録：{rec['screen']}（画面）。止める時に、ここから {stamp}-first.md（画面の文）と "
                      f"{stamp}-handover.md（止めた時の事実と最後の画面）を作る", out)
        text = self.wait_argv("a")
        self.assertNotIn("handover", text)                                   # 役割に書かせる頼みはもう無い
        self.assertFalse(os.path.exists(rec["first"]) or os.path.exists(rec["handover"]))
        for _ in range(50):                                                  # 画面の出力が機械で残る
            with open(rec["screen"], encoding="utf-8", errors="replace") as f:
                if "偽の最初の答え" in f.read():
                    break
            time.sleep(0.1)
        else:
            self.fail("画面の記録に出力が入らない")
        pid = self.lock("a")["pid"]
        code, out = self.main("stop", "a")
        self.assertEqual(code, 0, out)
        self.assertIn("== 画面の記録から作った：first・handover", out)
        self.assertIn(f"== 記録：{hd}（中身の在る物：screen・first・handover）", out)
        with open(rec["first"], encoding="utf-8") as f:
            first = f.read()
        self.assertIn("偽の最初の答え", first)
        self.assertEqual(first.count("偽の最初の答え\n"), 1)                    # 重ねない
        with open(rec["handover"], encoding="utf-8") as f:
            hand = f.read()
        for want in ("- 止めた：2026-12-06T16:00:00Z", f"- 番号：{pid}", "- 信号：SIGTERM", "- 起こした：2026-12-06T16:00:00Z",
                     "- 名指しの仕事：t0m0h1r0/ai-research-harness#20", "- 確かめの形：はい", "# 最後の画面", "偽の最初の答え"):
            self.assertIn(want, hand)
        for k in ("first", "handover"):
            self.assertEqual(os.stat(rec[k]).st_mode & 0o777, 0o600)

    def test_extraction_does_not_overwrite(self):
        self.assertEqual(self.main("start", "a")[0], 0)
        self.wait_argv("a")
        rec = self.lock("a")["records"]
        with open(rec["first"], "w") as f:
            f.write("人が書いた\n")
        code, out = self.main("stop", "a")
        self.assertEqual(code, 0, out)
        self.assertIn("== 画面の記録から作った：handover", out)
        with open(rec["first"]) as f:
            self.assertEqual(f.read(), "人が書いた\n")

    def test_screen_text_on_a_real_claude_screen(self):
        """実物の画面の記録（Claude Code 2.1.332 を tmux の pipe-pane で取った物。会話の識別は 0 に替えた）：語は空白でなく桁の
        移動で描かれ、描き直しで同じ行が何度も出る。"""
        with open(os.path.join(HERE, "fixtures", "claude_screen_2.1.332.log"), "rb") as f:
            data = f.read()
        self.assertIn(b"\x1b[32G#20\x1b[36G", data)                       # 素材が実物の形である事（桁の移動で語を置く）
        seen, last = RL.screen_text(data)
        self.assertIn("● キューを読んで再開する仕事は #20 です", seen)
        self.assertIn("● キューを読んで再開する仕事は #20 です", last)
        self.assertIn("❯ これは画面の記録の形を取る試しです。道具を使わず、『キューを読んで再開する仕事は #20", seen)
        self.assertTrue(any("toughest coding tasks." in x for x in seen))
        self.assertFalse([x for x in seen if "\x1b" in x or "tmux;" in x or x.strip() in ("55", "78")])
        self.assertEqual(len(seen), len(set(seen)))
        self.assertLess(len(seen), 60)

    def test_huge_moves_do_not_eat_memory(self):
        """C の #178 の重要：ESC [ <大きい数> C・G・H の後の 1 字で、幅の大きい行を作らない（列・行に上限）。"""
        t0 = time.time()
        for seq in (b"\x1b[2000000000Cx", b"\x1b[2000000000Gx", b"\x1b[2000000000;2000000000Hx", b"\x1b[2000000000Bx",
                    b"\t" * 100000 + b"x", b"\n" * 300000 + b"x"):
            seen, last = RL.screen_text(seq + b"\r\nok")
            self.assertTrue(all(len(x) <= RL.MAX_COL + 1 for x in seen), seq[:20])
        self.assertLess(time.time() - t0, 10)
        seen, _ = RL.screen_text(b"\x1b[995Gabcdefgh\x1b[?25h")
        self.assertEqual(seen, [" " * 994 + "abcdef"])                         # 上限の桁（1000）を越えた字は捨てる
        seen, _ = RL.screen_text(b"\x1b[99999999Cx\x1b[?25h")                # E の #178 の軽微：1 億字の行を作らない
        self.assertEqual(seen, [])

    def _long_record(self, size):
        """E の #178 の再現の形：200 行の出力の後に「2 行上へ・描き終わり」を繰り返す（実物の描き方と同じ種類の制御）。"""
        parts, k, n = [], 0, 0
        while n < size:
            block = "".join(f"出力 {k}-{j}\r\n" for j in range(200)) + "\x1b[2A\x1b[?25h"
            parts.append(block)
            n += len(block.encode())
            k += 1
        return "".join(parts).encode(), k

    def test_long_record_is_linear_and_last_screen_is_a_screen(self):
        data, blocks = self._long_record(4 << 20)
        t0 = time.time()
        seen, last = RL.screen_text(data)
        took = time.time() - t0
        self.assertLess(took, 30, took)                                     # E の測りで 79 秒（2 乗の形）
        self.assertLessEqual(len(last), RL.HEIGHT)                          # 最後の画面は画面の高さまで
        self.assertIn(f"出力 {blocks - 1}-199", last)
        self.assertEqual(len(seen), RL.MAX_LINES)                           # 行の数の上限
        self.assertEqual(seen[:3], ["出力 0-0", "出力 0-1", "出力 0-2"])        # はみ出した上の行も文に移る（先頭から順に）

    def test_scrolled_out_lines_are_kept_in_order(self):
        data = "".join(f"行 {j}\r\n" for j in range(RL.HEIGHT * 3)).encode() + b"\x1b[?25h"
        seen, last = RL.screen_text(data)
        self.assertEqual(seen, [f"行 {j}" for j in range(RL.HEIGHT * 3)])
        self.assertEqual(last[-1], f"行 {RL.HEIGHT * 3 - 1}")
        self.assertEqual(len(last), RL.HEIGHT - 1)

    def test_record_bigger_than_head_and_tail(self):
        real_head, real_tail = RL.HEAD, RL.TAIL
        RL.HEAD, RL.TAIL = 4000, 2000
        self.addCleanup(setattr, RL, "HEAD", real_head)
        self.addCleanup(setattr, RL, "TAIL", real_tail)
        data = b"".join(f"r{j}\r\n".encode() for j in range(3000)) + b"\x1b[?25h"
        seen, last = RL.screen_text(data)
        self.assertIn(f"画面の記録 {len(data)} バイトのうち、先頭 4000 バイトだけを解いた", seen[0])
        self.assertEqual(seen[1], "r0")
        self.assertNotIn("r2999", seen)
        self.assertEqual(last[0], "（末尾 2000 バイトから写した画面）")
        self.assertEqual(last[-1], "r2999")

    def test_stop_survives_a_bad_screen_and_extraction_failure(self):
        """止めた後の補助（記録から作る）が失敗しても、止めた事は終了 0 で伝える。大きな移動の記録でも数秒で終わる。"""
        self.assertEqual(self.main("start", "a")[0], 0)
        self.wait_argv("a")
        rec = self.lock("a")["records"]
        with open(rec["screen"], "ab") as f:
            f.write(b"\x1b[2000000000;2000000000Hx\r\n\x1b[2000000000Cy\x1b[?25h")
        t0 = time.time()
        code, out = self.main("stop", "a")
        self.assertEqual(code, 0, out)
        self.assertLess(time.time() - t0, 15)
        self.assertIn("== 画面の記録から作った：first・handover", out)
        self.assertEqual(self.main("start", "b")[0], 0)
        self.wait_argv("b")
        real = RL.screen_text
        RL.screen_text = lambda data: (_ for _ in ()).throw(MemoryError())
        self.addCleanup(setattr, RL, "screen_text", real)
        code, out = self.main("stop", "b")
        self.assertEqual(code, 0, out)
        self.assertIn("== 役割 b を止めた", out)
        self.assertIn("== 画面の記録から作れなかった（MemoryError）。役割は止めた", out)

    def test_records_outside_handover_are_not_used(self):
        """C の #178 の軽微：印の記録の場所が handover/ の下でなければ、作らない。"""
        self.assertEqual(self.main("start", "a")[0], 0)
        self.wait_argv("a")
        p = os.path.join(self.work, ".arh-roles", "a.json")
        with open(p) as f:
            lk = json.load(f)
        elsewhere = os.path.join(self.root, "elsewhere.md")
        lk["records"]["first"] = elsewhere
        with open(p, "w") as f:
            json.dump(lk, f)
        code, out = self.main("stop", "a")
        self.assertEqual(code, 0, out)
        self.assertIn("の下でない：画面の記録から作らない", out)
        self.assertFalse(os.path.exists(elsewhere))

    def test_screen_text_small_cases(self):
        self.assertEqual(RL.screen_text("あい\x1b[6Gう".encode())[0], ["あい う"])        # 全角は 2 桁
        self.assertEqual(RL.screen_text(b"abc\x1b7\r\x1b[1BX\x1b8d")[0], ["abcd", "X"])   # 覚える・戻す
        self.assertEqual(RL.screen_text(b"one\x1b[?25h\r\x1b[Ktwo\x1b[?25h")[0], ["one", "two"])
        self.assertEqual(RL.screen_text(b"\x1b[1;1Habc\x1b[?25h\x1b[1;1Hxyz\x1b[?25h")[0], ["abc", "xyz"])   # 消さずに上書き
        self.assertEqual(RL.screen_text(b"a\x1b]0;title\x07b\x1bPtmux;x\x1b\\c")[0], ["abc"])

    def test_same_second_restart_gets_a_new_record_name(self):
        self.assertEqual(self.main("start", "a")[0], 0)
        self.wait_argv("a")
        self.assertEqual(self.main("stop", "a")[0], 0)
        self.assertEqual(self.main("start", "a")[0], 0)
        self.assertTrue(self.lock("a")["records"]["screen"].endswith("20261206T160000Z-2-screen.log"))

    def test_record_place_link_is_refused_and_lock_returned(self):
        os.symlink(self.root, os.path.join(self.work, "session-a", "handover"))
        code, out = self.main("start", "a")
        self.assertEqual(code, 1)
        self.assertIn("がリンクか、場所でない", out)
        self.assertFalse(os.path.exists(os.path.join(self.work, ".arh-roles", "a.json")))
        self.assertFalse(os.path.exists(os.path.join(self.work, "session-a", "argv.txt")))

    def test_pipe_pane_failure_warns_but_role_runs(self):
        base = self.qrun()                                                 # gh は偽（C の #1 7487585383）

        def run(argv, **kw):
            if "pipe-pane" in argv:
                return subprocess.CompletedProcess(argv, 1, "", "")
            return base(argv, **kw)
        out = io.StringIO()
        code = RL.main(["--work", self.work, "--tmux-socket", self.sock, "--claude", self.claude, "start", "b"], run=run,
                       out=out, proc=self.fproc, now=lambda: NOW)
        self.assertEqual(code, 0, out.getvalue())
        self.assertIn("画面の記録を始められない（tmux pipe-pane の終了 1）。役割は起きている", out.getvalue())
        self.assertIsNotNone(RL.start_time(self.lock("b")["pid"]))


    # v0.2.1-1：止めた印と再開／v0.2.1-2：#178 の C・E の軽微
    def stopped(self, r):
        with open(os.path.join(self.work, ".arh-roles", f"{r}.stopped.json"), encoding="utf-8") as f:
            return json.load(f)

    def test_stop_leaves_a_mark_and_start_resumes_from_it(self):
        self.assertEqual(self.main("start", "a", "--task", "t0m0h1r0/ai-research-harness#20",
                                   claude=self.fake("echo", self.FAKE_ECHO))[0], 0)
        self.wait_argv("a")
        rec = self.lock("a")["records"]
        code, out = self.main("stop", "a", "--reason", "利用枠の枯渇の前に止めた")
        self.assertEqual(code, 0, out)
        self.assertIn("== 止めた印を残した：", out)
        mk = self.stopped("a")
        self.assertEqual((mk["stopped"], mk["reason"], mk["signal"], mk["task"], mk["handover"]),
                         ("2026-12-06T16:00:00Z", "利用枠の枯渇の前に止めた", "SIGTERM", "t0m0h1r0/ai-research-harness#20",
                          rec["handover"]))
        self.assertEqual(mk["queue"], ["owner：ccd-two-phase#575（PR） review 案 A′ 段 1b の台本"])
        self.assertEqual(os.stat(os.path.join(self.work, ".arh-roles", "a.stopped.json")).st_mode & 0o777, 0o600)
        os.remove(os.path.join(self.work, "session-a", "argv.txt"))
        code, out = self.main("start", "a")                                  # 1 つの命令で戻る（--task なし）
        self.assertEqual(code, 0, out)
        self.assertIn("== 前回の名指しの仕事を引き継ぐ：t0m0h1r0/ai-research-harness#20", out)
        self.assertIn("== 前回の止めた印を始めの文に添えた（a.stopped.json.used-20261206T160000Z に名を替えた）", out)
        text = self.wait_argv("a")
        self.assertIn("最初に t0m0h1r0/ai-research-harness#20 を開き", text)
        self.assertIn("前回のこの役割は 2026-12-06T16:00:00Z に止まった（理由：利用枠の枯渇の前に止めた）", text)
        self.assertIn(rec["handover"], text)
        self.assertFalse(os.path.exists(os.path.join(self.work, ".arh-roles", "a.stopped.json")))
        self.assertTrue(os.path.exists(os.path.join(self.work, ".arh-roles", "a.stopped.json.used-20261206T160000Z")))

    def test_start_after_the_process_ended_by_itself(self):
        """利用枠の枯渇・処理の終了の後（印は古い）：start が古い印の画面の記録から引き継ぎと止めた印を作り、それを読んで起こす。"""
        self.assertEqual(self.main("start", "b", claude=self.fake("echo", self.FAKE_ECHO))[0], 0)
        self.wait_argv("b")
        lk = self.lock("b")
        for _ in range(50):
            with open(lk["records"]["screen"], encoding="utf-8", errors="replace") as f:
                if "偽の最初の答え" in f.read():
                    break
            time.sleep(0.1)
        os.kill(lk["pid"], signal.SIGKILL)                                   # 処理が自分で終わった形
        for _ in range(50):
            if RL.start_time(lk["pid"]) is None:
                break
            time.sleep(0.1)
        os.remove(os.path.join(self.work, "session-b", "argv.txt"))
        code, out = self.main("start", "b")
        self.assertEqual(code, 0, out)
        self.assertIn("== 古い印を退けた", out)
        self.assertIn("== 画面の記録から作った：first・handover", out)
        text = self.wait_argv("b")
        self.assertIn("理由：処理が自分で終わっていた", text)
        with open(lk["records"]["handover"], encoding="utf-8") as f:
            hand = f.read()
        self.assertIn("- 理由：処理が自分で終わっていた", hand)
        self.assertIn("偽の最初の答え", hand)

    def test_broken_stopped_mark_refuses_start(self):
        d = os.path.join(self.work, ".arh-roles")
        os.makedirs(d, mode=0o700)
        with open(os.path.join(d, "c.stopped.json"), "w") as f:
            f.write("{壊れ")
        code, out = self.main("start", "c")
        self.assertEqual(code, 1)
        self.assertIn("止めた印が壊れている", out)
        self.assertFalse(os.path.exists(os.path.join(self.work, "session-c", "argv.txt")))

    def test_second_stop_keeps_the_older_mark(self):
        RL.leave_stopped(self.work, "a", {"n": 1}, "20261206T160000Z")
        RL.leave_stopped(self.work, "a", {"n": 2}, "20261206T160001Z")          # 使われていない前の印は消さずに退く
        self.assertEqual(self.stopped("a"), {"n": 2})
        with open(os.path.join(self.work, ".arh-roles", "a.stopped.json.old-20261206T160001Z")) as f:
            self.assertEqual(json.load(f), {"n": 1})

    def test_minor_fixes_of_178(self):
        seen, _ = RL.screen_text(b"\x1b[" + b"9" * 5000 + b"Cx\x1b[?25h\rok\x1b[?25h")    # C：桁の多い数で落ちない
        self.assertEqual(seen, ["ok"])
        self.assertEqual(RL.screen_text(b"hello world\r\x1b[2K\x1b[?25h")[0], [])          # E：消去の時に描きかけを足さない
        with open(os.path.join(HERE, "fixtures", "claude_screen_2.1.332.log"), "rb") as f:
            seen, _ = RL.screen_text(f.read())
        self.assertFalse([x for x in seen if "agentsrupt" in x])
        self.assertIn("● キューを読んで再開する仕事は #20 です", seen)


    # #179 の C・E の軽微
    def test_inherited_task_is_checked_like_task(self):
        RL.leave_stopped(self.work, "a", {"stopped": "x", "reason": "y", "task": "a; rm -rf ~"}, "20261206T160000Z")
        code, out = self.main("start", "a")
        self.assertEqual(code, 1)
        self.assertIn("止めた印の名指しの仕事が <owner/repo#番号> の形でない", out)
        self.assertFalse(os.path.exists(os.path.join(self.work, "session-a", "argv.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.work, ".arh-roles", "a.json")))

    def test_same_second_aside_does_not_overwrite(self):
        for n in range(3):
            RL.leave_stopped(self.work, "a", {"n": n}, "20261206T160000Z")
        d = os.path.join(self.work, ".arh-roles")
        with open(os.path.join(d, "a.stopped.json.old-20261206T160000Z")) as f:
            self.assertEqual(json.load(f), {"n": 0})
        with open(os.path.join(d, "a.stopped.json.old-20261206T160000Z-2")) as f:
            self.assertEqual(json.load(f), {"n": 1})
        self.assertEqual(self.stopped("a"), {"n": 2})
        for n in range(2):                                                   # 古い印も同じ秒に 2 回退ける
            with open(os.path.join(d, "b.json"), "w") as f:
                json.dump({"pid": os.getpid(), "starttime": "0", "n": n}, f)
            self.assertEqual(self.main("start", "b")[0], 0)
            self.wait_argv("b")
            self.assertEqual(self.main("stop", "b")[0], 0)
            os.remove(os.path.join(self.work, "session-b", "argv.txt"))
        names = sorted(x for x in os.listdir(d) if x.startswith("b.json.stale-"))
        self.assertEqual(names, ["b.json.stale-20261206T160000Z", "b.json.stale-20261206T160000Z-2"])

    def test_stop_waits_short_for_gh(self):
        self.assertEqual(self.main("start", "a")[0], 0)
        self.wait_argv("a")
        self.assertEqual(self.main("stop", "a")[0], 0)
        self.assertEqual(self.gh_timeouts, [15, 15])                          # 止めた後のキューの読みは短く
        self.qmain("status", "--queue")
        self.assertEqual(self.gh_timeouts, [120, 120])

    def test_used_rename_failure_does_not_fail_start(self):
        RL.leave_stopped(self.work, "a", {"stopped": "x", "reason": "y"}, "20261206T160000Z")
        real = RL.aside

        def aside(path, tag):
            if tag.startswith("used-"):
                raise OSError("名替えの失敗")
            return real(path, tag)
        RL.aside = aside
        self.addCleanup(setattr, RL, "aside", real)
        code, out = self.main("start", "a")
        self.assertEqual(code, 0, out)
        self.assertIn("前回の止めた印の名を替えられない（OSError）。役割は起きている", out)
        self.assertIsNotNone(RL.start_time(self.lock("a")["pid"]))


    # v0.3.1：「いま書いてよい環境」の印
    def test_start_with_mark_none_this_other(self):
        code, out = self.main("start", "a")                                   # 印が無い：注意だけで起こす
        self.assertEqual(code, 0, out)
        self.assertIn("注意：書いてよい環境の印が無い", out)
        self.wait_argv("a")
        self.assertEqual(self.main("stop", "a")[0], 0)
        os.remove(os.path.join(self.work, "session-a", "argv.txt"))
        with open(os.path.join(self.work, ".arh-env"), "w") as f:
            f.write("env-1234abcd\n")
        import base64
        def reply(env):
            body = base64.b64encode(json.dumps({"env": env, "since": "2026-12-07T10:00:00Z"}).encode()).decode()
            return subprocess.CompletedProcess([], 0, json.dumps({"content": body, "sha": "s1"}), "")
        self.mark_reply = reply("env-1234abcd")                               # この環境
        code, out = self.main("start", "a")
        self.assertEqual(code, 0, out)
        self.assertNotIn("印が無い", out)
        self.wait_argv("a")
        self.assertEqual(self.main("stop", "a")[0], 0)
        self.mark_reply = reply("env-00000000")                               # 別の環境
        code, out = self.main("start", "b")
        self.assertEqual(code, 1)
        self.assertIn("別の環境 env-00000000 が書いてよい", out)
        self.assertIn("envmark.py claim だけ", out)
        self.assertFalse(os.path.exists(os.path.join(self.work, ".arh-roles", "b.json")))
        self.mark_reply = subprocess.CompletedProcess([], 1, '{"message":"Not Found","status":"404"}', "")
        self.dest_reply = subprocess.CompletedProcess([], 1, '{"message":"Not Found","status":"404"}',
                                                      "gh: Not Found (HTTP 404)")     # C の #184：置き先そのものが 404
        code, out = self.main("start", "b")
        self.assertEqual(code, 1)
        self.assertIn("印の置き先を読めない", out)
        del self.dest_reply
        self.mark_reply = subprocess.CompletedProcess([], 1, "", "HTTP 502")    # 読めない：起こさない
        code, out = self.main("start", "b")
        self.assertEqual(code, 1)
        self.assertIn("書いてよい環境の印を確かめられない", out)


    # v0.5 の作業の紙
    def test_start_adds_the_memo_when_present(self):
        memo = os.path.join(self.work, "session-a", "handover", "now.md")
        os.makedirs(os.path.dirname(memo))
        with open(memo, "w") as f:
            f.write("# 今の仕事\n")
        self.assertEqual(self.main("start", "a")[0], 0)
        self.assertIn(f"作業の紙 {memo} を最初に読んでください（この環境の中。GitHub には書かない）。", self.wait_argv("a"))
        self.assertEqual(self.main("stop", "a")[0], 0)
        os.remove(os.path.join(self.work, "session-a", "argv.txt"))
        other = os.path.join(self.root, "other.md")
        os.rename(memo, other)
        os.symlink(other, memo)                                                # リンクは添えない
        self.assertEqual(self.main("start", "a")[0], 0)
        self.assertNotIn("作業の紙", self.wait_argv("a"))


if __name__ == "__main__":
    unittest.main()
