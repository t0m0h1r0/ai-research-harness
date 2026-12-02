"""M5 の自動の段（tools/m5/auto.sh）と回収（tools/m5/collect.sh）の試験。

全て偽物で動かす：PATH は偽の命令と、決まった本物の道具（bash・python3・coreutils の一部）へのリンクだけの場所にし、
本物の systemctl・systemd-run・reboot・id・nvidia-smi には届かない。/proc は偽の場所（M5_PROC）、kill は偽物（M5_KILL）。
要求仕様 R-OPS-6 の (5)：各段に失敗を注入すると次の段が動かず、止まった段がファイルに残る。完了の印が無ければ、
時間（見回りの回数）がたっても次の段が動かない。完了の印が無い状態で取り消せない操作（止める・判定・再起動）を呼ばない。
"""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AUTO = os.path.join(ROOT, "tools", "m5", "auto.sh")
COLLECT = os.path.join(ROOT, "tools", "m5", "collect.sh")
REAL_TOOLS = ["bash", "sh", "python3", "date", "cat", "tr", "awk", "grep", "sleep", "sync", "mkdir", "touch", "dirname",
              "cut", "paste", "tail", "sha256sum", "wc", "printf", "rm", "ls", "env", "head", "timeout", "exec"]
FAKE_PIDS = [4194301, 4194302, 4194303]        # 実在しない pid（偽の kill が使われなくても、本物に当たらない）

SYSTEMCTL = r"""#!/bin/bash
echo "systemctl $*" >> "$FAKE_DIR/calls"
case "$1" in
  list-jobs) cat "$FAKE_DIR/jobs" 2>/dev/null ;;
  show) u=${@: -1}
    if [ -e "$FAKE_DIR/seq-$u" ]; then                       # 1 回目だけ inactive、その後は動作中（1 回の確かめでは見逃す形）
      if [ -e "$FAKE_DIR/seen-$u" ]; then echo activating; else : > "$FAKE_DIR/seen-$u"; echo inactive; fi
    else cat "$FAKE_DIR/unit-$u" 2>/dev/null || echo inactive; fi ;;
  reboot)
    [ -e "$FAKE_DIR/reboot-fails" ] && exit 1
    echo "boot-2" > "$FAKE_DIR/boot_id"
    [ -e "$FAKE_DIR/reboot-noop" ] || kill -KILL "$PPID" ;;      # 停止で auto.sh が止まる形
  is-system-running) echo running ;;
  is-active) cat "$FAKE_DIR/user-manager" 2>/dev/null || echo active ;;
esac
exit 0
"""
SYSTEMD_RUN = r"""#!/bin/bash
echo "systemd-run $*" >> "$FAKE_DIR/calls"
n=$(grep -c '^systemd-run ' "$FAKE_DIR/calls")
for a in "$@"; do case "$a" in StandardOutput=file:*) out=${a#StandardOutput=file:} ;; esac; done
[ "$n" = "${FAKE_KICK_NOREPORT:-0}" ] && exit 0
if [ "$n" = "${FAKE_CLAUDE_REOPEN:-0}" ]; then                  # 判定の間に会話が開かれた形
  mkdir -p "$M5_PROC/4194320"; printf 'claude\0rc\0' > "$M5_PROC/4194320/cmdline"; echo "4194320 (x) S 1 0" > "$M5_PROC/4194320/stat"
fi
printf '{"at": "x", "kick": %s}\n' "$n" > "$out"
exit 0
"""
KILL = r"""#!/bin/bash
echo "kill $*" >> "$FAKE_DIR/calls"
sig=$1; shift
for p in "$@"; do
  [ "$sig" = -TERM ] && [ -e "$FAKE_DIR/term-ignored" ] && continue
  rm -rf "$M5_PROC/$p"
done
"""
ID = "#!/bin/bash\necho 4001\n"
GETENT = "#!/bin/bash\necho \"$2:x:4001:4001::/home/$2:/bin/sh\"\n"
# 役割 a の利用者で流す `arh job status` の偽物：FAKE_DIR/jobstatus を出す。中身は試験が**本物の arh.job.status()** で
# 作る（出力の形を道具と同じにする：PR #105 の E の重大。前の偽物は配列で、本物の {"jobs": […]} と違った）
RUNUSER = r"""#!/bin/bash
echo "runuser $*" >> "$FAKE_DIR/calls"
cat "$FAKE_DIR/jobstatus"
"""
JR = "arh-job-m5keep-0123456789ab"
SECTION_C = r"""#!/bin/bash
echo "section-c $1" >> "$FAKE_DIR/calls"
echo "C の出力"
printf 'QUJD' > "$1/evidence.gz.b64"
exit "${FAKE_C_EXIT:-0}"
"""


def real_job_status(tmp, status="running", alive=True):
    """本物の arh.job.status() の出力（`arh job status` の JSON と同じ形）を作る。alive=True は、この試験のプロセスの
    pid と開始の時刻を記録に書いて、本物の判定で動いている形にする。"""
    import json
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    from arh import job as jb
    st = jb.State(os.path.join(tmp, "jobstate"), "a")
    os.makedirs(st.jobs, exist_ok=True)
    rec = {"id": JR, "status": status}
    if status == "running":
        rec.update(pid=os.getpid(), proc_start=jb._proc_start(os.getpid()) if alive else "0")
    with open(st.rec(JR), "w") as f:
        json.dump(rec, f)
    return json.dumps({"jobs": jb.status(st)})


class M5AutoBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.fake = os.path.join(self.tmp, "fake")
        self.bin = os.path.join(self.tmp, "bin")
        self.proc = os.path.join(self.tmp, "proc")
        self.work = os.path.join(self.tmp, "arh-m5.x")
        self.auto = os.path.join(self.work, "auto")
        for d in (self.fake, self.bin, self.proc, self.auto):
            os.makedirs(d)
        for t in REAL_TOOLS:
            p = shutil.which(t)
            if p:
                os.symlink(p, os.path.join(self.bin, t))
        for name, body in (("systemctl", SYSTEMCTL), ("systemd-run", SYSTEMD_RUN), ("id", ID), ("getent", GETENT),
                           ("runuser", RUNUSER)):
            self._script(os.path.join(self.bin, name), body)
        self.kill = self._script(os.path.join(self.tmp, "fakekill"), KILL)
        self.section_c = self._script(os.path.join(self.tmp, "section_c.sh"), SECTION_C)
        self._write(os.path.join(self.fake, "jobstatus"), real_job_status(self.tmp))
        self._write(os.path.join(self.fake, "boot_id"), "boot-1\n")
        self._write(os.path.join(self.auto, "test-host.ok"), "boot-1")
        self._write(os.path.join(self.auto, "a4.done"), "4194399")          # A4 の bash は終わっている（偽の /proc に無い）
        # 区間 A4 の `declare -p TOOL P L FXB JR` の形（auto.sh はデータとして読む）
        self._write(os.path.join(self.auto, "env"),
                    'declare -- TOOL="/nonexistent"\ndeclare -- P="/p/project.toml"\ndeclare -- L="/p/local.toml"\n'
                    f'declare -- FXB="/p/fixture-b"\ndeclare -- JR="{JR}"\n')
        self._write(os.path.join(self.work, "state.env"), "WA=w\n")
        # 区間 A の lib.sh と同じ形（declare -f の出力：obs・pj・RA・jpid など。obs は $OBS に書く）。auto.sh の関数・変数を
        # 上書きしないことを見る（5 回目は obs が上書きされ、$OBS が未定義で印なしで落ちた）
        self._write(os.path.join(self.work, "lib.sh"),
                    "obs () \n{ \n    printf '%s\\t%s\\n' \"$1\" \"$2\" >> \"$OBS\"\n}\n"
                    "pj () \n{ \n    python3 -I -c \"import json,sys; d=json.load(sys.stdin); print($1)\"\n}\n"
                    "RA () \n{ \n    runuser -u arh-a -- env -i HOME=\"$HA\" \"$@\"\n}\n"
                    "mark () \n{ \n    echo overridden\n}\n"
                    'jpid () \n{ \n    cat "$FAKE_DIR/jpid" 2>/dev/null || echo "running True pid=7"\n}\n')
        for p in FAKE_PIDS:
            self.add_proc(p, ["claude", "rc"] if p == FAKE_PIDS[0] else ["/x/claude/versions/2.1", "--print"])
        self.add_proc(4194310, ["sshd"])                                     # Claude Code でない物は止めない

    def _write(self, p, s):
        with open(p, "w") as f:
            f.write(s)

    def _script(self, p, body):
        self._write(p, body)
        os.chmod(p, 0o755)
        return p

    def add_proc(self, pid, argv):
        d = os.path.join(self.proc, str(pid))
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "cmdline"), "wb") as f:
            f.write(b"\0".join(a.encode() for a in argv) + b"\0")
        self._write(os.path.join(d, "stat"), f"{pid} (x) S 1 0")

    def env(self, **kw):
        e = {"PATH": self.bin, "FAKE_DIR": self.fake, "FAKE_JR": JR, "M5_PROC": self.proc, "M5_KILL": self.kill,
             "M5_BOOT_ID_FILE": os.path.join(self.fake, "boot_id"), "M5_POLL": "0", "M5_LIMIT": "5",
             "M5_SECTION_C": self.section_c, "M5_RESEARCH_LOCAL": os.path.join(self.tmp, "opt-arh-tool-local"),
             "HOME": self.tmp, "LANG": "C.UTF-8"}
        e.update(kw)
        return e

    def run_auto(self, **kw):
        return subprocess.run([os.path.join(self.bin, "bash"), AUTO, self.work], env=self.env(**kw),
                              capture_output=True, text=True, timeout=120)

    def calls(self):
        try:
            with open(os.path.join(self.fake, "calls")) as f:
                return f.read().splitlines()
        except FileNotFoundError:
            return []

    def state(self):
        with open(os.path.join(self.auto, "state")) as f:
            return [l.split()[:2] + l.split()[3:4] for l in f.read().splitlines()]

    def stages(self):
        return [f"{a}:{b}" for a, b, *_ in self.state()]

    def irreversible(self):
        c = self.calls()
        return {"kill": [x for x in c if x.startswith("kill ")], "kick": [x for x in c if x.startswith("systemd-run ")],
                "reboot": [x for x in c if x == "systemctl reboot"]}


class AutoTest(M5AutoBase):
    def test_path_has_no_real_system_commands(self):
        # 網：偽の場所の外の systemctl・systemd-run・reboot・nvidia-smi に届かない
        for c in ("systemctl", "systemd-run", "id"):
            self.assertEqual(os.path.realpath(shutil.which(c, path=self.bin)), os.path.join(os.path.realpath(self.bin), c))
        for c in ("reboot", "nvidia-smi", "kill", "pkill"):
            self.assertIsNone(shutil.which(c, path=self.bin))

    def test_full_run_then_after_boot_then_noop(self):
        p = self.run_auto()
        self.assertEqual(p.returncode, -9, p.stderr)                       # 偽の再起動が止めた
        self.assertEqual(self.stages(), ["check:done", "wait-a:done", "stop-claude:done"]
                         + [f"kick-{i}:{s}" for i in range(1, 7) for s in ("started", "done")]
                         + ["pre-reboot:done", "reboot:requested"])
        ir = self.irreversible()
        self.assertEqual(len(ir["kick"]), 6)
        self.assertEqual(len(ir["reboot"]), 1)
        self.assertTrue(all("4194310" not in k for k in ir["kill"]), ir["kill"])      # Claude Code でない物は止めない
        self.assertEqual(sorted(os.listdir(self.proc)), ["4194310"])
        for i in range(1, 7):
            self.assertTrue(os.path.getsize(os.path.join(self.work, f"kick-{i}.json")) > 0)
        self.assertTrue(all("-p User=arh-orch" in k and "--wait" in k for k in ir["kick"]))
        self.assertFalse([c for c in self.calls() if c.startswith("section-c")])
        p = self.run_auto()                                                # 起動の後（起動の ID が変わった）
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.stages()[-3:], ["after-boot:done", "section-c:done", "final:done"])
        n = len(self.calls())
        self.assertEqual(self.irreversible()["kick"], ir["kick"])           # 起動の後に判定を流し直さない
        p = self.run_auto()                                                # 3 回目：終わっているので何もしない
        self.assertEqual(p.returncode, 0)
        self.assertEqual(len(self.calls()), n)
        with open(os.path.join(self.auto, "obs.tsv")) as f:
            obs = dict(l.rstrip("\n").split("\t", 1) for l in f)
        self.assertEqual(obs["auto.claude_stopped"], "3")
        self.assertEqual(obs["b1.claude_before"], "0")
        self.assertEqual(obs["auto.t14_before_reboot"], "running True")
        self.assertEqual(obs["auto.user_manager_wait"], "active")

    def _assert_stopped_at(self, stage, reason, kick=0, killed=False, c_ran=True):
        st = self.state()
        self.assertIn([stage, "failed", reason], st)
        self.assertEqual(st[-1][:2], ["final", "failed"])
        ir = self.irreversible()
        self.assertEqual(len(ir["kick"]), kick)
        self.assertEqual(ir["reboot"], [])
        self.assertEqual(bool(ir["kill"]), killed)
        self.assertEqual(bool([c for c in self.calls() if c.startswith("section-c")]), c_ran)

    def test_not_test_host_does_nothing(self):
        os.unlink(os.path.join(self.auto, "test-host.ok"))
        self.assertEqual(self.run_auto().returncode, 1)
        self._assert_stopped_at("check", "no-test-host-mark", c_ran=False)
        self.assertEqual(self.calls(), [])

    def test_research_tooling_present_does_nothing(self):
        # GPU の有無は使わない（ユーザーの指示その 35）。研究のホストの運用の道具の置き場があれば何もしない
        os.makedirs(os.path.join(self.tmp, "opt-arh-tool-local"))
        self.assertEqual(self.run_auto().returncode, 1)
        self._assert_stopped_at("check", "research-tooling", c_ran=False)

    def test_unexpected_reboot_still_makes_bundle(self):
        # 予定より前の再起動（4 回目の形）：止める・判定・再起動はせず、区間 C で束だけを作り、回収で出せる（C の重要 1）
        self._write(os.path.join(self.fake, "boot_id"), "boot-9\n")
        self.run_auto()
        self._assert_stopped_at("check", "boot-changed-before-reboot", c_ran=True)
        self.assertIn("section-c:done", self.stages())
        self.assertTrue(os.path.exists(os.path.join(self.work, "evidence.gz.b64")))

    def test_no_progress_without_a4_mark(self):
        # A4 の bash がまだ動いている（pid がある）：見回りの上限まで待っても、止める・判定・再起動をしない
        self.add_proc(4194399, ["bash"])
        self.assertEqual(self.run_auto(M5_LIMIT="20").returncode, 1)
        self._assert_stopped_at("wait-a", "a4-not-finished")
        os.unlink(os.path.join(self.auto, "a4.done"))
        shutil.rmtree(self.proc + "/4194399")

    def test_no_progress_without_a4_done_file(self):
        os.unlink(os.path.join(self.auto, "a4.done"))
        self.run_auto()
        self._assert_stopped_at("wait-a", "a4-not-finished")

    def test_claude_ignoring_term_gets_kill_then_left_fails(self):
        self._write(os.path.join(self.fake, "term-ignored"), "")
        self.run_auto(M5_LIMIT="40")
        self.assertTrue([c for c in self.calls() if c.startswith("kill -KILL")])
        self.assertIn("stop-claude:done", self.stages())                   # KILL で止まった
        # KILL も効かない（偽の kill が消さない）形：上限で失敗し、判定を流さない
        self.setUp()
        self._write(os.path.join(self.fake, "term-ignored"), "")
        self._script(self.kill, '#!/bin/bash\necho "kill $*" >> "$FAKE_DIR/calls"\n')
        self.run_auto(M5_LIMIT="20")
        self._assert_stopped_at("stop-claude", "claude-left", killed=True)

    def test_claude_opened_between_kicks_is_stopped_before_next(self):
        # 各回の前に Claude Code を 0 にする（E の軽微 2：各回の前の stop_claude を外す変異を捕まえる）
        self.run_auto(FAKE_CLAUDE_REOPEN="2")
        c = self.calls()
        k3 = [i for i, x in enumerate(c) if x.startswith("systemd-run ")][2]
        self.assertTrue([x for x in c[:k3] if x.startswith("kill ") and "4194320" in x])
        with open(os.path.join(self.auto, "obs.tsv")) as f:
            obs = dict(l.rstrip("\n").split("\t", 1) for l in f)
        self.assertEqual(obs["b3.claude_before"], "1")
        self.assertEqual(obs["b2.claude_before"], "0")

    def test_own_ancestors_are_not_stopped(self):
        # 自分（と祖先）は Claude Code の形でも止めない（E の軽微 2：祖先を除く行を外す変異を捕まえる）
        launcher = self._script(os.path.join(self.tmp, "launch.sh"), "#!/bin/bash\n"
                                'mkdir -p "$M5_PROC/$$"; printf "claude\\0rc\\0" > "$M5_PROC/$$/cmdline"\n'
                                'echo "$$ (bash) S 1 0" > "$M5_PROC/$$/stat"\n'
                                'exec bash "$@"\n')
        p = subprocess.run([os.path.join(self.bin, "bash"), launcher, AUTO, self.work], env=self.env(),
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, -9, p.stderr)                       # 最後まで進み、偽の再起動で止まった
        me = [d for d in os.listdir(self.proc) if d not in ("4194310",)]
        self.assertEqual(len(me), 1, me)                                   # 自分の印は残る（止めていない）
        self.assertFalse([x for x in self.calls() if x.startswith("kill ") and me[0] in x.split()])

    def test_units_idle_needs_two_consecutive_checks(self):
        # 1 回だけ inactive で、その後は動作中：2 回続けての確かめで止まる（E の軽微 2：1 回の確かめにする変異）
        self._write(os.path.join(self.fake, "seq-arh-role@a.service"), "")
        self.run_auto()
        self._assert_stopped_at("kick-1", "units-not-idle", kick=1, killed=True)

    def test_npm_installed_claude_is_stopped(self):
        # npm の導入（node …/claude-code/cli.js）も止める（E の軽微 4）
        self.add_proc(4194330, ["node", "/usr/lib/node_modules/@anthropic-ai/claude-code/cli.js", "rc"])
        # ほかの命令が引数でその場所を指すだけなら止めない（E の軽微 1）
        self.add_proc(4194331, ["python3", "/x/.claude/hooks/y.py"])
        self.add_proc(4194332, ["tail", "/x/.claude/log"])
        self.add_proc(4194333, ["vim", "/x/claude-code/notes"])
        self.run_auto()
        left = os.listdir(self.proc)
        self.assertNotIn("4194330", left)
        for p in ("4194331", "4194332", "4194333"):
            self.assertIn(p, left)

    def test_unexpected_exit_leaves_stage_and_bundle(self):
        # fail を通らない終わり方（set -u の未定義）でも、止まった段と理由が残り、束ができ、final failed になる
        # （R-OPS-6 の受け入れの条件 (5)。5 回目の形）。取り消せない操作はその後に呼ばない
        p = self.run_auto(M5_FAULT="kick-1")                                # kick-1 に入った所で未定義の変数
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("M5_FAULT_UNSET_FOR_TEST", p.stderr)
        st = self.state()
        self.assertEqual(st[-1][:2], ["final", "failed"])
        self.assertIn(["kick-1", "failed", "unexpected-exit=1"], st)
        self.assertIn("section-c:done", self.stages())
        self.assertEqual(self.irreversible()["kick"], [])
        self.assertEqual(self.irreversible()["reboot"], [])

    def test_unexpected_exit_after_boot_is_recorded(self):
        # 起動の後の想定外の終わり方も、段・理由・束が残る（PR #104 の C の重要 1）
        self._write(os.path.join(self.auto, "state"), "check done 1 -\nreboot requested 2 boot-1\n")
        self._write(os.path.join(self.fake, "boot_id"), "boot-2\n")
        self.assertNotEqual(self.run_auto(M5_FAULT="after-boot").returncode, 0)
        st = self.state()
        self.assertIn(["after-boot", "failed", "unexpected-exit=1"], st)
        self.assertIn("section-c:done", self.stages())
        self.assertEqual(st[-1][:2], ["final", "failed"])

    def test_unexpected_exit_names_the_running_stage(self):
        # 完了した段の後で落ちても、止まった段（今の段）を書く。5 回目の位置（kick-6 の後・pre-reboot）は pre-reboot
        self._write(os.path.join(self.auto, "state"), "check done 1 -\nwait-a done 1 -\nstop-claude done 1 -\n" +
                    "".join(f"kick-{i} started 1 -\nkick-{i} done 1 -\n" for i in range(1, 7)))
        self.run_auto(M5_FAULT="pre-reboot")
        st = self.state()
        self.assertIn(["pre-reboot", "failed", "unexpected-exit=1"], st)
        self.assertNotIn(["kick-6", "failed", "unexpected-exit=1"], st)
        self.assertEqual(self.irreversible()["reboot"], [])

    def test_unexpected_exit_between_mark_and_reboot_is_recorded(self):
        # reboot requested を書いた後、systemctl reboot の前に想定外に終わっても記録する（PR #104 の C の軽微 1）
        self._write(os.path.join(self.auto, "state"), "check done 1 -\nwait-a done 1 -\nstop-claude done 1 -\n" +
                    "".join(f"kick-{i} started 1 -\nkick-{i} done 1 -\n" for i in range(1, 7)) + "pre-reboot done 1 -\n")
        self.run_auto(M5_FAULT="reboot-call")                               # reboot requested の後、systemctl reboot の前
        st = self.state()
        self.assertIn(["reboot", "failed", "unexpected-exit=1"], st)
        self.assertEqual(self.irreversible()["reboot"], [])
        self.assertEqual(st[-1][:2], ["final", "failed"])

    def test_stop_signal_writes_no_marks(self):
        # 停止の信号（TERM）では印を書かず、区間 C も流さない（PR #104 の C の重要 3）。次に動いたときに続きから
        self.add_proc(4194399, ["bash"])                                   # A4 がまだ動いている：wait-a で待つ
        p = subprocess.Popen([os.path.join(self.bin, "bash"), AUTO, self.work],
                             env=self.env(M5_POLL="0.2", M5_LIMIT="1000"), stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True)
        import time
        for _ in range(50):
            time.sleep(0.1)
            if "check:done" in self.stages():
                break
        time.sleep(0.5)
        p.terminate()
        p.wait(timeout=30)
        self.assertEqual(p.returncode, 143)
        self.assertEqual(self.stages(), ["check:done"])                    # failed・final は無い
        self.assertFalse([c for c in self.calls() if c.startswith("section-c")])
        with open(os.path.join(self.auto, "log")) as f:
            self.assertIn("停止の信号で終わる（段 wait-a", f.read())

    def test_state_files_are_not_executed(self):
        # 区間 A の state.env・lib.sh と auto/env を、コードとして実行しない（F の判断。値はデータとして読む）
        canary = os.path.join(self.tmp, "executed")
        for f in ("state.env", "lib.sh"):
            with open(os.path.join(self.work, f), "a") as fh:
                fh.write(f'touch "{canary}"\n')
        with open(os.path.join(self.auto, "env"), "a") as fh:
            fh.write(f'touch "{canary}"\n')
        p = self.run_auto()
        self.assertEqual(p.returncode, -9, p.stderr)                       # 再起動の要求まで進む
        self.assertFalse(os.path.exists(canary))

    def test_env_with_unexpected_value_is_refused(self):
        # 許した形でない値（空白や $ を含む場所、形の違うジョブの ID）は読まない：env の段で止まり、判定を流さない
        self._write(os.path.join(self.auto, "env"), 'declare -- TOOL="/x $(touch /tmp/no)"\ndeclare -- P="/p"\n'
                    'declare -- L="/l"\ndeclare -- FXB="/f"\ndeclare -- JR="job1"\n')
        self.run_auto()
        st = self.state()
        self.assertIn(["env", "failed", "env-read"], st)
        self.assertEqual(self.irreversible()["kick"], [])

    def test_section_a_lib_does_not_break_pre_reboot(self):
        # 区間 A の lib.sh を読んでも、pre-reboot の観測は auto.sh の obs に書かれ、再起動まで進む
        p = self.run_auto()
        self.assertEqual(p.returncode, -9, p.stderr)
        self.assertIn("pre-reboot:done", self.stages())
        with open(os.path.join(self.auto, "obs.tsv")) as f:
            self.assertIn("auto.t14_before_reboot\trunning True\n", f.read())

    def test_kick_without_report_stops_there(self):
        self.run_auto(FAKE_KICK_NOREPORT="3")
        self._assert_stopped_at("kick-3", "no-report", kick=3, killed=True)
        self.assertNotIn("kick-4:started", self.stages())

    def test_units_not_idle_stops_there(self):
        self._write(os.path.join(self.fake, "unit-arh-role@e.service"), "activating\n")
        self.run_auto()
        self._assert_stopped_at("kick-1", "units-not-idle", kick=1, killed=True)

    def test_queued_job_counts_as_busy(self):
        self._write(os.path.join(self.fake, "jobs"), "12 arh-role@a.service start waiting\n")
        self.run_auto()
        self._assert_stopped_at("kick-1", "units-not-idle", kick=1, killed=True)

    def test_interrupted_kick_is_not_rerun(self):
        self._write(os.path.join(self.auto, "state"),
                    "check done 1 -\nwait-a done 1 -\nstop-claude done 1 -\nkick-1 started 1 -\n")
        self.run_auto()
        self._assert_stopped_at("kick-1", "interrupted-before", kick=0, killed=False)

    def test_t14_job_not_running_no_reboot(self):
        self._write(os.path.join(self.fake, "jobstatus"), real_job_status(self.tmp, status="running", alive=False))
        self.run_auto()
        self._assert_stopped_at("pre-reboot", "t14-job-not-running", kick=6, killed=True)

    def test_reboot_command_fails(self):
        self._write(os.path.join(self.fake, "reboot-fails"), "")
        self.run_auto()
        st = self.state()
        self.assertIn(["reboot", "failed", "systemctl-reboot"], st)
        self.assertEqual(st[-1][:2], ["final", "failed"])

    def test_reboot_not_happening_fails_by_limit(self):
        self._write(os.path.join(self.fake, "reboot-noop"), "")
        self._write(os.path.join(self.fake, "boot_id"), "boot-1\n")
        os.makedirs(self.fake + "/keep", exist_ok=True)
        # 偽の再起動が起動の ID を変えても、プロセスが止まらなければ上限で失敗（再起動を待ち続けない）
        self.run_auto()
        self.assertIn(["reboot", "failed", "not-rebooted"], self.state())

    def test_after_boot_same_boot_id_fails(self):
        self._write(os.path.join(self.auto, "state"), "check done 1 -\nreboot requested 2 boot-1\n")
        self.run_auto()
        self.assertIn(["after-boot", "failed", "same-boot-id"], self.state())
        self.assertEqual(self.irreversible()["reboot"], [])

    def test_section_c_failure_is_final_failed(self):
        self.run_auto()
        self.run_auto(FAKE_C_EXIT="3")
        self.assertEqual(self.stages()[-2:], ["section-c:failed", "final:failed"])

    def test_user_manager_not_active_still_runs_c(self):
        self.run_auto()
        self._write(os.path.join(self.fake, "user-manager"), "inactive\n")
        self.assertEqual(self.run_auto().returncode, 0)
        with open(os.path.join(self.auto, "obs.tsv")) as f:
            self.assertIn("auto.user_manager_wait\ttimeout\n", f.read())


class CollectTest(M5AutoBase):
    def run_collect(self, *a, **kw):
        e = self.env(M5_WORK_GLOB=os.path.join(self.tmp, "arh-m5.*"), **kw)
        return subprocess.run([os.path.join(self.bin, "bash"), COLLECT, *a], env=e, capture_output=True, text=True,
                              timeout=60)

    def tree(self):
        h = hashlib.sha256()
        for d, _, fs in sorted(os.walk(self.work)):
            for f in sorted(fs):
                p = os.path.join(d, f)
                h.update(p.encode())
                with open(p, "rb") as fh:
                    h.update(fh.read())
        return h.hexdigest()

    def test_early_collect_says_unfinished_and_changes_nothing(self):
        self._write(os.path.join(self.auto, "state"), "check done 1 -\nkick-2 started 5 -\n")
        before = self.tree()
        p = self.run_collect()
        self.assertEqual(p.returncode, 0)
        self.assertIn("=== M5 未完了 stage=kick-2 started ===", p.stdout)
        self.assertEqual(self.tree(), before)
        self.assertEqual(self.run_collect("1").returncode, 1)              # 区切りも出さない

    def test_collect_after_final_is_same_every_time(self):
        self.run_auto()
        self.run_auto()
        self._write(os.path.join(self.work, "result-a.json"), '{"stage": "m5-a"}\n')
        a = self.run_collect()
        b = self.run_collect()
        self.assertEqual(a.stdout, b.stdout)
        self.assertIn("final done", a.stdout)
        self.assertIn("C の出力", a.stdout)
        self.assertIn("parts=1", a.stdout)
        self.assertNotRegex(a.stdout, r"\b1[0-9]{9}\b")                     # 段の記録の時刻は出さない
        p = self.run_collect("1")
        self.assertIn("=== M5 EVIDENCE PART 1/1 BEGIN ===\nQUJD\n", p.stdout)
        self.assertEqual(self.run_collect("2").returncode, 1)

    def test_two_work_dirs_refused(self):
        os.makedirs(os.path.join(self.tmp, "arh-m5.y"))
        self.assertIn("work-dir-not-one", self.run_collect().stdout)


if __name__ == "__main__":
    unittest.main()
