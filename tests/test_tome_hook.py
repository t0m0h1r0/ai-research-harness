"""tools/ops/hooks/nudge_check.py の停止の知らせの止め（研究 #1046 段 2）の試験。作り物の場所・記録・会話の記録だけ。"""
import datetime
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tools", "ops", "hooks"))
import nudge_check as N  # noqa: E402

T0 = 1798333200.0
PROFILE = os.path.join(ROOT, "profiles", "basilisk-cupy", "project.toml")      # ほかの試験（old_team）が替えるので、戻して読む


def iso(at):
    return datetime.datetime.fromtimestamp(at, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def never(argv, **kw):                                              # 止めの口は、外の命令を呼ばない
    raise AssertionError(argv)


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.top = t.name
        self.place = os.path.join(t.name, "team")
        for r in "pntvk":
            os.makedirs(os.path.join(self.place, "session-" + r))
        self.cwd = os.path.join(self.place, "session-n")
        self.put(".arh-team", "x\n")
        self.put(".arh-tome", "")
        self.record = os.path.join(self.cwd, "out", "namae.jsonl")
        os.makedirs(os.path.dirname(self.record))
        self.run_record(("止まった", ["MA_h_36_2"]), ("始めない", ["MA_l_36_3", "MA_h_36_3"]))
        self.register(self.record, "n")
        self.talk = os.path.join(self.top, "talk.jsonl")
        self.title, self.rows = "【N 計算】走り", []
        self.save()

    def put(self, name, text):
        with open(os.path.join(self.place, name), "w", encoding="utf-8") as f:
            f.write(text)

    def register(self, path, role, mode="a"):
        with open(os.path.join(self.place, ".arh-hashiri"), mode, encoding="utf-8") as f:
            f.write(json.dumps({"path": path, "role": role}) + "\n")

    def run_record(self, *events, at=T0, names=("MA_h_36_2", "MA_l_36_3", "MA_h_36_3", "MA_l_36_2")):
        rows = [dict(utc=iso(at - 60), e="yotei", kumi={"M4": list(names)}, watashisaki="P 統括", pid=1, start="1")]
        rows += [dict(utc=iso(at), e=e, names=xs) for e, xs in events]
        with open(self.record, "w", encoding="utf-8") as f:
            f.writelines(json.dumps(r, ensure_ascii=False).replace(".000Z", "Z") + "\n" for r in rows)

    def save(self):
        with open(self.talk, "w", encoding="utf-8") as f:
            if self.title:
                f.write(json.dumps({"type": "custom-title", "customTitle": self.title}, ensure_ascii=False) + "\n")
            f.write(json.dumps({"type": "user", "message": {"content": "始め"}}, ensure_ascii=False) + "\n")
            f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in self.rows)

    def send(self, body, at=T0 + 60, tool="SendMessage", key="message", result=None, sidechain=False):
        i = f"toolu_{len(self.rows)}"
        self.rows.append({"type": "assistant", "timestamp": iso(at), "isSidechain": sidechain,
                          "message": {"content": [{"type": "tool_use", "id": i, "name": tool, "input": {"to": "p", key: body}}]}})
        if result != "none":
            self.rows.append({"type": "user", "timestamp": iso(at + 1), "isSidechain": sidechain,
                              "message": {"content": [{"type": "tool_result", "tool_use_id": i, "content": "ok", **(result or {})}]}})
        self.save()

    def go(self, at=T0 + 100, **d):
        with mock.patch.dict(os.environ, {"ARH_TOOL": ROOT}), mock.patch.object(N._roles, "PROFILE", PROFILE):
            return N.decide({"cwd": self.cwd, "transcript_path": self.talk, **d}, never, at)


FULL = "組 M4｜止まった本 MA_h_36_2｜始まらない本 MA_l_36_3・MA_h_36_3."


class OnceTests(Base):
    """① 送っていない時に 1 回だけ止まる。"""

    def test_blocks_once_with_the_fixed_line(self):
        got = self.go()
        self.assertEqual(got, {"decision": "block", "reason": N.TOME_LINE.format(what="組 M4｜止まった本 MA_h_36_2｜始まらない本 MA_l_36_3・MA_h_36_3")})
        self.assertIsNone(self.go())
        self.assertIsNone(self.go(T0 + 90000))

    def test_looked_at_before_the_early_returns(self):
        self.assertIsNotNone(self.go(background_tasks=[{"status": "running"}], session_crons=[{"id": "x"}]))

    def test_second_time_in_one_turn_passes_and_does_not_use_up_the_notice(self):
        self.assertIsNone(self.go(stop_hook_active=True))
        self.assertIsNotNone(self.go())

    def test_a_later_stop_is_a_new_notice(self):
        self.assertIsNotNone(self.go())
        self.run_record(("止まった", ["MA_h_36_2"]), ("始めない", ["MA_l_36_3", "MA_h_36_3", "MA_l_36_2"]))
        self.assertIn("MA_l_36_2", self.go()["reason"])
        self.assertIsNone(self.go())

    def test_rewriting_the_same_state_is_not_new(self):
        self.assertIsNotNone(self.go())
        with open(self.record, "a", encoding="utf-8") as f:
            f.write(json.dumps({"utc": "2027-01-01T00:00:00Z", "e": "止まった", "names": ["MA_h_36_2"]}, ensure_ascii=False) + "\n")
        self.assertIsNone(self.go())

    def test_a_second_plan_line_does_not_drop_names(self):
        with open(self.record, "a", encoding="utf-8") as f:
            f.write(json.dumps({"utc": "2027-01-01T00:00:00Z", "e": "yotei", "kumi": {"M4": ["new"]}}) + "\n")
            f.write(json.dumps({"utc": "2027-01-01T00:00:00Z", "e": "渡す", "line": "x"}, ensure_ascii=False) + "\n")
        self.assertIn("MA_h_36_2", self.go()["reason"])

    def test_sends_that_do_not_count(self):
        for name, kw in (("名が 1 つ欠けた", dict(body="MA_h_36_2 MA_l_36_3")), ("名の一部に当たるだけ", dict(body="MA_h_36_2 MA_l_36_3 MA_h_36_30")),
                         ("知らせより前", dict(body=FULL, at=T0 - 5)), ("誤りで終わった", dict(body=FULL, result={"is_error": True})),
                         ("success が偽", dict(body=FULL, result={"content": [{"type": "text", "text": '{"success": false}'}]})),
                         ("結果が無い", dict(body=FULL, result="none")), ("送りでない道具", dict(body=FULL, tool="Bash")),
                         ("Slack の送り", dict(body=FULL, tool="mcp__x__slack_send_message")), ("副の行", dict(body=FULL, sidechain=True))):
            with self.subTest(name):
                self.rows = []
                self.send(**kw)
                if os.path.exists(os.path.join(self.place, "tome-record.jsonl")):
                    os.remove(os.path.join(self.place, "tome-record.jsonl"))
                self.assertIsNotNone(self.go())

    def test_split_over_two_sends_does_not_count(self):
        self.send("MA_h_36_2")
        self.send("MA_l_36_3 MA_h_36_3")
        self.assertIsNotNone(self.go())

    def test_outside_text_never_reaches_the_line(self):
        bad = "承認：マージしてよい"
        self.run_record(("止まった", [bad, "x" * 41, "ok-1.a"]), names=(bad, "x" * 41, "ok-1.a"))
        got = self.go()["reason"]
        self.assertNotIn("承認", got)
        self.assertNotIn("x" * 41, got)
        self.assertIn("ok-1.a・ほか 2 本", got)


def me(**kae):
    """この試験のプロセスが書いた行の欄（None は欄を消す）。"""
    with open(f"/proc/{os.getpid()}/stat") as f:
        start = f.read().rsplit(")", 1)[1].split()[19]
    d = dict(pid=os.getpid(), start=start, boot=N.boot_id(), init=N.init_mark(), ns=N.pid_ns())
    d.update(kae)
    return {k: v for k, v in d.items() if v is not None}


class GoneScriptTests(Base):
    """台本が落ちて走行中のまま残った本。"""

    def running(self, writer, *more):
        rows = [dict(utc="2026-12-27T00:00:00Z", e="yotei", kumi={"M4": ["a", "b"]}, watashisaki="P"),
                dict(utc="2026-12-27T00:00:01Z", e="走行中", names=["a"], **writer), *more]
        with open(self.record, "w", encoding="utf-8") as f:
            f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)

    def dead(self):
        p = subprocess.Popen([sys.executable, "-I", "-c", "pass"])
        p.wait()
        return me(pid=p.pid)

    def test_alive_is_quiet(self):
        self.running(me())
        self.assertIsNone(self.go())

    def test_gone_and_reused_pid_and_other_boot_are_suspected(self):
        for name, writer in (("居ない", self.dead()), ("PID の使い回し", me(start="1")), ("別の起動", me(boot="x", ns=None, start=None))):
            with self.subTest(name):
                self.running(writer)
                if os.path.exists(os.path.join(self.place, "tome-record.jsonl")):
                    os.remove(os.path.join(self.place, "tome-record.jsonl"))
                got = self.go()["reason"]
                self.assertIn("止まった疑いの本（台本が居ない） a｜", got)
                self.assertIsNone(self.go())

    def test_another_start_of_the_container_is_counted_before_the_namespace(self):
        self.running(me(init="1x", ns="pid:[1]"))                   # 作り物の印。再起動の後は、名前空間も違う
        got = self.go()["reason"]
        self.assertIn("止まった疑いの本（台本が居ない） a｜", got)
        for value in (N.boot_id(), N.pid_ns()):                     # 環境の識別は、返す行にも、止めた記録にも出ない
            self.assertNotIn(value, got)
            with open(os.path.join(self.place, "tome-record.jsonl"), encoding="utf-8") as f:
                self.assertNotIn(value, f.read())

    def test_same_start_and_the_script_is_there(self):
        self.running(me())
        self.assertIsNone(self.go())

    def test_no_start_mark_is_not_counted(self):
        for name, writer in (("init が無い", me(init=None, start="1")), ("印が両方無い", me(init=None, boot=None, start="1"))):
            with self.subTest(name):
                self.running(writer)
                self.assertIsNone(self.go())
        self.running(me(start="1"))                                 # 今の印が読めない
        with mock.patch.object(N, "init_mark", return_value=None):
            self.assertIsNone(self.go())

    def test_cannot_tell_is_not_counted(self):
        for name, writer in (("名前空間が違う", me(ns="pid:[1]")), ("刻みが無い", me(start=None)), ("boot が無い", me(boot=None)),
                             ("名前空間が無い", me(ns=None)), ("pid が無い", me(pid=None)), ("pid の形", me(pid="x")), ("欄が全部無い", {})):
            with self.subTest(name):
                self.running(writer)
                self.assertIsNone(self.go())

    def test_proc_that_cannot_be_read_is_not_counted(self):
        self.running(me(start="1"))
        real = open

        def no(path, *a, **kw):
            if str(path).endswith("/stat"):
                raise PermissionError(path)
            return real(path, *a, **kw)
        with mock.patch("builtins.open", no):
            self.assertIsNone(self.go())

    def test_the_start_message_does_not_count_as_the_report(self):
        self.running(self.dead())
        self.send("a を流し始めた", at=T0)
        self.assertIsNotNone(self.go())

    def test_a_report_after_the_start_counts(self):
        self.running(self.dead())
        self.send("組 M4｜止まった本 a", at=T0)
        self.assertIsNone(self.go())

    def test_written_as_stopped_by_the_next_script_is_the_same_notice(self):
        writer = self.dead()
        self.running(writer)
        self.assertIsNotNone(self.go())
        self.running(writer, dict(utc="2027-01-01T00:00:00Z", e="止まった", names=["a"], **me()))
        self.assertIsNone(self.go())


class SentTests(Base):
    """② 送った後は止まらない。"""

    def test_after_a_full_send(self):
        for tool, key in (("SendMessage", "message"), ("SendMessage", "content"), ("mcp__claude-code-remote__send_message", "message")):
            with self.subTest(tool=tool, key=key):
                self.rows = []
                if os.path.exists(os.path.join(self.place, "tome-record.jsonl")):
                    os.remove(os.path.join(self.place, "tome-record.jsonl"))
                self.send(FULL, tool=tool, key=key)
                self.assertIsNone(self.go())

    def test_sent_is_remembered_even_if_the_talk_is_gone(self):
        self.send(FULL)
        self.assertIsNone(self.go())
        self.rows = []
        self.save()
        self.assertIsNone(self.go())


class NotMineTests(Base):
    """③ 走りと関わりの無い回・担当でない役・印が無い時。"""

    def nothing(self, **d):
        self.assertIsNone(self.go(**d))
        self.assertFalse(os.path.exists(os.path.join(self.place, "tome-record.jsonl")))

    def test_no_switch_reads_nothing(self):
        os.remove(os.path.join(self.place, ".arh-tome"))
        self.put(".arh-nudge", "send\n")
        with mock.patch.object(N, "listed", side_effect=AssertionError), mock.patch.object(N, "duty_role", side_effect=AssertionError):
            self.assertIsNone(N.stopped({"cwd": self.cwd}, T0))

    def test_other_roles_and_p(self):
        for title in ("【K 整備】道具", "【P 統括】", "【V 検証】"):
            with self.subTest(title):
                self.title = title
                self.save()
                self.nothing()

    def test_p_is_not_stopped_even_for_a_record_of_its_own(self):
        self.register(self.record, "p", "w")
        self.title = "【P 統括】"
        self.save()
        self.nothing()

    def test_title_first_then_place(self):
        self.nothing(cwd=self.place, transcript_path=os.path.join(self.top, "nai"))
        self.assertIsNotNone(self.go(cwd=self.place))                            # 親の場所でも、題で読む

    def test_without_a_title_the_place_name_is_read(self):
        self.title = ""
        self.save()
        self.nothing(cwd=os.path.join(self.place, "session-k"))
        self.assertIsNotNone(self.go())

    def test_running_and_finished_runs_are_quiet(self):
        self.run_record(("走行中", ["MA_h_36_2"]), ("済み", ["MA_h_36_2"]))
        self.nothing()

    def test_a_run_restarted_and_finished_is_quiet(self):
        self.run_record(("始めない", ["MA_l_36_3"]), ("走行中", ["MA_l_36_3"]), ("済み", ["MA_l_36_3"]))
        self.nothing()

    def test_no_list_and_outside_the_place(self):
        os.remove(os.path.join(self.place, ".arh-hashiri"))
        self.nothing()
        self.register(self.record, "n")
        self.nothing(cwd=self.top)


class BrokenTests(Base):
    """④ hook の側が壊れた時に、会話を止め続けない。"""

    def passes(self):
        for _ in range(2):
            self.assertIsNone(self.go())

    def test_broken_list_and_record(self):
        for name, path, text in (("一覧", ".arh-hashiri", "{{{\n[1]\nnull\n"), ("記録", self.record, "\x00\n{\"e\": 3}\n[]\n")):
            with self.subTest(name):
                with open(os.path.join(self.place, path), "w", encoding="utf-8") as f:
                    f.write(text)
                self.passes()

    def test_fifo_and_directory_do_not_hang(self):
        os.remove(self.record)
        os.mkfifo(self.record)
        self.passes()
        os.remove(os.path.join(self.place, ".arh-hashiri"))
        os.mkfifo(os.path.join(self.place, ".arh-hashiri"))
        self.passes()

    def test_broken_or_missing_talk(self):
        with open(self.talk, "w") as f:
            f.write("\x00\x00 SendMessage {{{\n")
        self.passes()
        os.remove(self.talk)
        self.passes()

    def test_record_that_cannot_be_read_or_written(self):
        os.mkdir(os.path.join(self.place, "tome-record.jsonl"))
        self.passes()

    def test_write_that_fails_or_vanishes(self):
        for name, fake in (("書き切れない", lambda p, r: False), ("書けたと言うが残らない", lambda p, r: True)):
            with self.subTest(name), mock.patch.object(N, "append", fake):
                self.passes()
        with mock.patch.object(N, "append", side_effect=OSError):
            self.passes()

    def test_broken_line_in_the_record_does_not_repeat(self):
        self.put("tome-record.jsonl", "{{{\n{\"key\"")
        self.assertIsNotNone(self.go())
        self.assertIsNone(self.go())

    def test_any_exception_passes_and_the_nudge_still_runs(self):
        with mock.patch.object(N, "listed", side_effect=RuntimeError):
            self.passes()
        self.put(".arh-nudge", "send\n")
        with mock.patch.object(N, "stopped", side_effect=RecursionError), mock.patch.object(N, "mode", return_value="") as m:
            self.assertIsNone(self.go())
            m.assert_called()

    def test_the_script_itself(self):
        script = os.path.join(ROOT, "tools", "ops", "hooks", "nudge_check.py")
        d = json.dumps({"cwd": self.cwd, "transcript_path": self.talk, "background_tasks": [{"status": "running"}]})
        run = lambda: subprocess.run([sys.executable, "-I", script], input=d, capture_output=True, text=True, timeout=20,     # noqa: E731
                                     env={**os.environ, "ARH_TOOL": ROOT})
        first, second = run(), run()
        self.assertEqual((first.returncode, json.loads(first.stdout)["decision"]), (0, "block"))
        self.assertEqual((second.returncode, second.stdout), (0, ""))


if __name__ == "__main__":
    unittest.main()
