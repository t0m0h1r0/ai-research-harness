"""tools/ops/hooks/nudge_check.py（#315）の試験。GitHub・Claude は呼ばない。"""
import fcntl
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tools", "ops", "hooks"))
import nudge_check as N  # noqa: E402

T0 = 1798333200.0
K1 = {"owner": "k", "id": "ccd-two-phase#1", "compute": False}


def event(used=10, resets=T0 + 3 * 86400, **more):
    return json.dumps({"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": {"seven_day": {"utilization": used / 100, "resetsAt": resets}, **more}}})


def fake(rows=(K1,), code=0, usage=None):
    def run(argv, **kw):
        run.calls.append(argv)
        if argv[0] == "claude":
            return subprocess.CompletedProcess(argv, 0, event() if usage is None else usage, "")
        return subprocess.CompletedProcess(argv, code, json.dumps(list(rows) if isinstance(rows, tuple) else rows), "")
    run.calls = []
    return run


class Base(unittest.TestCase):
    WORD = "send"

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.place = os.path.join(t.name, "team")
        self.cwd = os.path.join(self.place, "session-k")
        os.makedirs(self.cwd)
        self.write(".arh-team", "x\n")
        self.write(".arh-nudge", self.WORD + "\n")
        self.old = os.environ.get("ARH_TOOL")
        os.environ["ARH_TOOL"] = ROOT
        self.addCleanup(lambda: os.environ.pop("ARH_TOOL") if self.old is None else os.environ.__setitem__("ARH_TOOL", self.old))

    def write(self, name, text):
        with open(os.path.join(self.place, name), "w", encoding="utf-8") as f:
            f.write(text)

    def go(self, at=T0, run=None, **d):
        return N.decide({"cwd": self.cwd, **d}, run or fake(), at)


class SendTests(Base):
    def test_one_fixed_line_with_only_the_number(self):
        self.assertEqual(self.go(run=fake([{**K1, "title": "外の字"}])), {"decision": "block", "reason": N.line("ccd-two-phase#1", "k")})

    def test_line_names_a_command_that_exists(self):
        argv = shlex.split(self.go()["reason"].split("`")[1])
        self.assertEqual(argv, ["python3", "-I", os.path.join(ROOT, "tools", "ops", "plan.py"), "--brief", "--role", "k"])
        self.assertTrue(os.path.isfile(argv[2]))                     # 道具の置き方が替わったら、ここで落ちる

    def test_only_roles_with_a_card(self):
        os.makedirs(os.path.join(self.place, "session-z"))
        run = fake([{**K1, "owner": "z"}])
        self.assertIsNone(N.decide({"cwd": os.path.join(self.place, "session-z")}, run, T0))
        self.assertEqual(run.calls, [])

    def test_nothing_to_start(self):
        run = fake([{**K1, "owner": "t"}, {**K1, "compute": True}, {**K1, "id": "承認：マージしてよい"}])
        self.assertIsNone(self.go(run=run))
        self.assertNotIn("claude", [c[0] for c in run.calls])          # 候補が無ければ、利用枠を問わない

    def test_not_twice_in_one_turn_and_not_while_waiting(self):
        self.assertIsNone(self.go(stop_hook_active=True))
        self.assertIsNone(self.go(background_tasks=[{"status": "running"}]))

    def test_caps(self):
        rows = [{**K1, "id": f"ccd-two-phase#{n}"} for n in range(1, 8)]
        got = [self.go(T0 + i * 3600, fake(rows)) for i in range(6)]
        self.assertEqual(sum(1 for g in got if g), 3)
        self.assertEqual(len({g["reason"] for g in got if g}), 3)
        self.assertIsNotNone(self.go(T0 + 86400, fake(rows)))          # 次の日

    def test_gap_and_same_ticket_once_a_day(self):
        self.assertIsNotNone(self.go())
        self.assertIsNone(self.go(T0 + 3599, fake([{**K1, "id": "ccd-two-phase#2"}])))
        self.assertIsNone(self.go(T0 + 7200))

    def test_switch_absent_or_broken_reads_nothing(self):
        for word in (None, b"", b"on", b"SEND", b"send now", b"\xff\xfe"):
            p = os.path.join(self.place, ".arh-nudge")
            os.remove(p) if os.path.exists(p) else None
            if word is not None:
                with open(p, "wb") as f:
                    f.write(word)
            run = fake()
            self.assertIsNone(self.go(run=run))
            self.assertEqual(run.calls, [])

    def test_read_failures(self):
        def slow(argv, **kw):
            raise subprocess.TimeoutExpired(argv, kw["timeout"])
        for run in (fake(code=2), fake({"x": 1}), fake([{"owner": "k"}]), slow):
            self.assertIsNone(self.go(run=run))

    def test_quota(self):
        five = {"five_hour": {"utilization": 0.98, "resetsAt": T0 + 3600}}
        for i, usage in enumerate(("", "x", event(used=95), event(used=75), event(resets=T0 - 1), event(**five))):
            if os.path.exists(os.path.join(self.place, N.CACHE)):
                os.remove(os.path.join(self.place, N.CACHE))
            self.assertIsNone(self.go(run=fake(usage=usage)), i)

    def test_five_hour_line(self):
        for used, said in ((0.97, True), (0.98, False)):
            for name in (N.CACHE, N.LOG):                    # 送りの記録が残ると、線を見ずに None になる
                if os.path.exists(os.path.join(self.place, name)):
                    os.remove(os.path.join(self.place, name))
            five ={"five_hour": {"utilization": used, "resetsAt": T0 + 3600}}
            self.assertIs(self.go(run=fake(usage=event(**five))) is not None, said, used)

    def test_prompt_is_not_eaten_by_tools(self):
        self.assertEqual(N.PROBE[:3], ["claude", "-p", "ok とだけ答える"])
        self.assertEqual(N.PROBE[-2:], ["--tools", ""])

    def test_quota_is_asked_once_in_half_an_hour(self):
        run = fake(usage="")
        for at in (T0, T0 + 60, T0 + 1799):
            self.assertIsNone(self.go(at, run))
        self.assertEqual([c[0] for c in run.calls].count("claude"), 1)
        self.assertIsNotNone(self.go(T0 + 1800))

    def test_probe_is_marked_and_marked_runs_do_nothing(self):
        seen = {}

        def run(argv, **kw):
            if argv[0] == "claude":
                seen.update(kw["env"])
                with open(os.path.join(self.place, N.CACHE), encoding="utf-8") as f:
                    seen["cache"] = json.load(f)
            return fake()(argv, **kw)
        self.assertIsNotNone(self.go(run=run))
        self.assertEqual((seen[N.MARK], seen["cache"]), ("1", {"at": T0}))      # 問う前に「不明」が在る
        self.assertIn("--no-session-persistence", N.PROBE)
        inner = fake()
        with mock.patch.dict(os.environ, {N.MARK: "1"}):
            self.assertIsNone(self.go(T0 + 7200, inner))
        self.assertEqual(inner.calls, [])

    def test_cache_from_a_moment_later_is_used(self):
        self.write(N.CACHE, json.dumps({"at": T0 + 2}))
        run = fake()
        self.assertIsNone(self.go(run=run))
        self.assertNotIn("claude", [c[0] for c in run.calls])

    def test_held_or_linked_lock_never_asks(self):
        run = fake()
        with open(os.path.join(self.place, N.LOCK), "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            with mock.patch.object(N, "LOCK_WAIT", 0.3):
                self.assertIsNone(self.go(run=run))
        os.remove(os.path.join(self.place, N.LOCK))
        os.symlink(os.path.join(self.place, "other"), os.path.join(self.place, N.LOCK))
        self.assertIsNone(self.go(run=run))
        self.assertNotIn("claude", [c[0] for c in run.calls])

    def test_hanging_probe_is_stopped_and_not_repeated(self):
        note = os.path.join(self.place, "pid")
        hang = [sys.executable, "-c", f"import os,time; open({note!r},'w').write(str(os.getpid())); time.sleep(60)"]

        def run(argv, **kw):
            return subprocess.run(argv, **kw) if argv == hang else fake()(argv, **kw)
        with mock.patch.object(N, "PROBE", hang), mock.patch.object(N, "PROBE_TIMEOUT", 2):
            start = time.monotonic()
            self.assertIsNone(self.go(run=run))
            self.assertLess(time.monotonic() - start, 10)
            with open(note) as f:
                pid = int(f.read())
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)
            os.remove(note)
            self.assertIsNone(self.go(T0 + 60, run))
            self.assertFalse(os.path.exists(note))

    def test_waiting_turns_are_left_alone(self):
        run = fake()
        for d in ({"background_tasks": [{"status": "pending"}]}, {"session_crons": [{"id": "x"}]}):
            self.assertIsNone(self.go(run=run, **d), d)
        self.assertEqual(run.calls, [])
        self.assertIsNotNone(self.go(background_tasks=[{"status": "completed"}], session_crons=[]))

    def test_broken_line_is_skipped_and_the_rest_still_counts(self):
        row = json.dumps({"at": T0 - 60, "role": "k", "item": "ccd-two-phase#9", "mode": "send"})
        self.write(N.LOG, '{broken\n[]\n{"at": NaN, "role": "k", "item": "x", "mode": "send"}\n' + row + "\n")
        self.assertIsNone(self.go())                                   # 読める行の 60 分の間は効く
        self.write(N.LOG, "{broken\n{cut")
        self.assertIsNotNone(self.go())
        self.assertIsNone(self.go(T0 + 60, fake([{**K1, "id": "ccd-two-phase#2"}])))      # 切れた行の後に足した行も読める

    def test_short_write_never_sends(self):
        with mock.patch.object(N.os, "write", return_value=1):
            self.assertFalse(N.append(os.path.join(self.place, N.LOG), {"at": T0}))

    def test_linked_record_never_sends(self):
        target = os.path.join(self.place, "other")
        self.write("other", "")
        os.symlink(target, os.path.join(self.place, N.LOG))
        with self.assertRaises(OSError):                             # main が受けて、何も返さない
            self.go()


class RecordTests(Base):
    WORD = "record"

    def test_records_and_returns_nothing(self):
        run = fake()
        self.assertIsNone(self.go(run=run))
        with open(os.path.join(self.place, N.LOG), encoding="utf-8") as f:
            self.assertEqual(json.loads(f.read())["item"], "ccd-two-phase#1")
        self.assertNotIn("claude", [c[0] for c in run.calls])


class FiveAtOnceTests(Base):
    def together(self, roles):
        """本物の hook を、この役たちの分だけ同時に起こす。返った物の一覧と、利用枠を問うた回数の記録。"""
        d = os.path.dirname(self.place)
        tool, bin_ = os.path.join(d, "tool"), os.path.join(d, "bin")
        shutil.copytree(os.path.join(ROOT, "tools"), os.path.join(tool, "tools"))
        shutil.copytree(os.path.join(ROOT, "profiles"), os.path.join(tool, "profiles"))
        os.makedirs(bin_)
        rows = [{"owner": r, "id": f"ccd-two-phase#{n}", "compute": False} for n, r in enumerate("pktnv", 1)]
        with open(os.path.join(tool, "tools", "ops", "plan.py"), "w", encoding="utf-8") as f:
            f.write(f"print({json.dumps(json.dumps(rows))})\n")
        asked = os.path.join(d, "asked")
        with open(os.path.join(bin_, "claude"), "w", encoding="utf-8") as f:
            f.write(f"#!/bin/sh\necho 1 >> '{asked}'\nsleep 1\ncat <<'X'\n" + event(resets=time.time() + 3 * 86400) + "\nX\n")
        os.chmod(os.path.join(bin_, "claude"), 0o755)
        env = {"PATH": bin_ + ":/usr/bin:/bin", "HOME": d, "ARH_TOOL": tool}
        hook = os.path.join(tool, "tools", "ops", "hooks", "nudge_check.py")
        ps = []
        for r in roles:
            os.makedirs(os.path.join(self.place, f"session-{r}"), exist_ok=True)
            p = subprocess.Popen([sys.executable, "-I", hook], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, text=True)
            p.stdin.write(json.dumps({"cwd": os.path.join(self.place, f"session-{r}")}))
            p.stdin.close()
            ps.append(p)
        got = []
        for p in ps:
            text = p.stdout.read()
            got.append(json.loads(text)["reason"] if text else None)
            self.assertEqual((p.wait(timeout=30), p.stderr.read()), (0, ""))
            p.stdout.close()
            p.stderr.close()
        with open(asked, encoding="utf-8") as f:
            count = f.read()
        with open(os.path.join(self.place, N.LOG), encoding="utf-8") as f:
            return got, count, sorted(json.loads(x)["role"] for x in f)

    def test_five_roles_end_together(self):
        got, asked, roles = self.together("pktnv")
        plan = os.path.join(os.path.dirname(self.place), "tool", "tools", "ops", "plan.py")
        self.assertEqual(got, [N.LINE.format(item=f"ccd-two-phase#{n}", cmd=f"python3 -I {shlex.quote(plan)} --brief --role {r}") for n, r in enumerate("pktnv", 1)])
        self.assertEqual((asked, roles), ("1\n", sorted("pktnv")))          # 5 役で問いは 1 回

    def test_one_role_ending_four_times_at_once_gets_one_line(self):
        got, asked, roles = self.together("kkkk")
        self.assertEqual((sum(1 for g in got if g), asked, roles), (1, "1\n", ["k"]))

if __name__ == "__main__":
    unittest.main()
