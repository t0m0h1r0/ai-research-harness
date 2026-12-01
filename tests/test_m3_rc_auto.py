"""M3 の確かめ（#107）の自動の段 tools/m3/rc_auto.sh と回収 rc_collect.sh の試験。

全て偽物で動かす：PATH は偽の systemctl・journalctl・hostname・getent と、決まった本物の道具へのリンクだけ（本物の
systemctl・reboot に届かない）。偽の systemctl は start・restart・reboot で、偽の journal（FAKE_DIR/journal：「秒 本文」の行）
に Remote Control の出力の形の行（セッションの URL）を足す。偽の journalctl は --since @秒 より後の行を出す。
"""
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AUTO = os.path.join(ROOT, "tools", "m3", "rc_auto.sh")
COLLECT = os.path.join(ROOT, "tools", "m3", "rc_collect.sh")
REAL = ["bash", "sh", "python3", "date", "cat", "tr", "awk", "grep", "sleep", "sync", "mkdir", "touch", "dirname",
        "cut", "head", "tail", "install", "printf", "env", "ls"]
UNIT = "arh-rc-test.service"

SYSTEMCTL = r"""#!/bin/bash
echo "systemctl $*" >> "$FAKE_DIR/calls"
sid() { cat "$FAKE_DIR/sid-$1" 2>/dev/null || cat "$FAKE_DIR/sid"; }
say() { echo "$(date +%s) Remote Control: https://claude.ai/code/$1" >> "$FAKE_DIR/journal"; }
case "$1" in
  start) [ -e "$FAKE_DIR/no-session" ] || say "$(sid start)" ;;
  restart) echo "$(date +%s) ExecStop: 打ち切り no" >> "$FAKE_DIR/journal"; [ -e "$FAKE_DIR/no-session" ] || say "$(sid restart)" ;;
  reboot) echo boot-2 > "$FAKE_DIR/boot_id"
          # 起動の後の行は、起動の時刻（試験では M3_BOOT_EPOCH = 9000000000）より後に書く
          [ -e "$FAKE_DIR/no-boot-session" ] || echo "9000000001 Remote Control: https://claude.ai/code/$(sid boot)" >> "$FAKE_DIR/journal"
          kill -KILL "$PPID" ;;
  show) p=$2; [ "$2" = -p ] && p=$3
        case "$p" in
          ActiveState) cat "$FAKE_DIR/active" 2>/dev/null || echo active ;;
          NRestarts) cat "$FAKE_DIR/restarts" 2>/dev/null || echo 0 ;;
          MainPID) cat "$FAKE_DIR/mainpid" 2>/dev/null || echo 4242 ;;
          ExecMainStartTimestampMonotonic) echo 123456 ;;
        esac ;;
esac
exit 0
"""
JOURNALCTL = r"""#!/bin/bash
since=0
while [ $# -gt 0 ]; do case "$1" in --since) since=${2#@}; shift ;; esac; shift; done
[ -f "$FAKE_DIR/journal" ] || exit 0
awk -v s="$since" '$1 >= s { $1 = ""; sub(/^ /, ""); print }' "$FAKE_DIR/journal"
"""
HOSTNAME = "#!/bin/bash\necho testbox\n"
GETENT = ("#!/bin/bash\ncase \"$2\" in root) echo \"root:x:0:0::$FAKE_DIR:/bin/sh\";; '' ) "
          "echo \"root:x:0:0::$FAKE_DIR:/bin/sh\"; echo 'alice:x:1000:1000::/srv/a:/bin/sh';; esac\n")
SID = "session_" + "A" * 24


class M3Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.fake = os.path.join(self.tmp, "fake")
        self.bin = os.path.join(self.tmp, "bin")
        self.work = os.path.join(self.tmp, "arh-m3")
        for d in (self.fake, self.bin, self.work):
            os.makedirs(d)
        for t in REAL:
            p = shutil.which(t)
            if p:
                os.symlink(p, os.path.join(self.bin, t))
        for name, body in (("systemctl", SYSTEMCTL), ("journalctl", JOURNALCTL), ("hostname", HOSTNAME),
                           ("getent", GETENT)):
            self._script(os.path.join(self.bin, name), body)
        self._write(os.path.join(self.fake, "boot_id"), "boot-1\n")
        self._write(os.path.join(self.fake, "sid"), SID)
        self._write(os.path.join(self.work, "test-host.ok"), "boot-1")
        self._write(os.path.join(self.work, "env"), f'declare -- RC_UNIT="{UNIT}"\n')

    def _write(self, p, s):
        with open(p, "w") as f:
            f.write(s)

    def _script(self, p, body):
        self._write(p, body)
        os.chmod(p, 0o755)

    def env(self, **kw):
        e = {"PATH": self.bin, "FAKE_DIR": self.fake, "M5_BOOT_ID_FILE": os.path.join(self.fake, "boot_id"),
             "M3_POLL": "0", "M3_LIMIT": "3", "M3_SETTLE": "2", "M3_BOOT_EPOCH": "9000000000", "HOME": self.tmp,
             "LANG": "C.UTF-8"}
        e.update(kw)
        return e

    def run_auto(self, **kw):
        return subprocess.run([os.path.join(self.bin, "bash"), AUTO, self.work], env=self.env(**kw),
                              capture_output=True, text=True, timeout=60)

    def stages(self):
        with open(os.path.join(self.work, "state")) as f:
            return [" ".join(l.split()[:2]) for l in f.read().splitlines()]

    def state(self):
        with open(os.path.join(self.work, "state")) as f:
            return [l.split()[:2] + l.split()[3:4] for l in f.read().splitlines()]

    def obs(self):
        with open(os.path.join(self.work, "obs.tsv")) as f:
            return dict(l.rstrip("\n").split("\t", 1) for l in f)

    def calls(self):
        try:
            with open(os.path.join(self.fake, "calls")) as f:
                return f.read().splitlines()
        except FileNotFoundError:
            return []


class RcAutoTest(M3Base):
    def test_no_real_system_commands_on_path(self):
        for c in ("systemctl", "journalctl"):
            self.assertEqual(os.path.realpath(shutil.which(c, path=self.bin)), os.path.realpath(os.path.join(self.bin, c)))
        self.assertIsNone(shutil.which("reboot", path=self.bin))

    def test_full_run_same_session_returns(self):
        p = self.run_auto()
        self.assertEqual(p.returncode, -9, p.stderr)                       # 偽の再起動が止めた
        self.assertEqual(self.stages(), ["check done", "start-rc done", "control done", "reboot requested"])
        p = self.run_auto()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.stages()[-3:], ["after-boot done", "settle done", "final done"])
        o = self.obs()
        self.assertEqual((o["m3.control_same"], o["m3.after_boot_session"], o["m3.boot_same"]), ("yes", "yes", "yes"))
        self.assertEqual((o["m3.settle_active"], o["m3.settle_same_process"], o["m3.settle_restarts"]),
                         ("active", "yes", "0"))
        self.assertEqual(o["m3.control_stop"], "0")
        # セッションの識別は結果に出さない（<WORK>/private にだけ置く）
        with open(os.path.join(self.work, "obs.tsv")) as f:
            self.assertNotIn("session_", f.read())
        n = len(self.calls())
        self.assertEqual(self.run_auto().returncode, 0)                    # 終わっていれば何もしない
        self.assertEqual(len(self.calls()), n)

    def test_different_session_after_boot_is_recorded(self):
        self._write(os.path.join(self.fake, "sid-boot"), "session_" + "B" * 24)
        self.run_auto()
        self.run_auto()
        o = self.obs()
        self.assertEqual((o["m3.boot_same"], o["m3.control_same"]), ("no", "yes"))

    def test_no_session_after_boot_is_recorded(self):
        self._write(os.path.join(self.fake, "no-boot-session"), "")
        self.run_auto()
        self.run_auto()
        self.assertEqual(self.obs()["m3.after_boot_session"], "no")
        self.assertIn("final done", self.stages())

    def test_no_session_at_start_stops_before_reboot(self):
        self._write(os.path.join(self.fake, "no-session"), "")
        self.assertEqual(self.run_auto().returncode, 1)
        self.assertIn(["start-rc", "failed", "no-session"], self.state())
        self.assertNotIn("systemctl reboot", self.calls())

    def test_rc_not_active_before_reboot_stops(self):
        self._write(os.path.join(self.fake, "active"), "failed\n")
        self.run_auto()
        self.assertIn(["reboot", "failed", "rc-not-active-before-reboot"], self.state())
        self.assertNotIn("systemctl reboot", self.calls())

    def test_not_test_host_does_nothing(self):
        os.unlink(os.path.join(self.work, "test-host.ok"))
        self.assertEqual(self.run_auto().returncode, 1)
        self.assertEqual(self.calls(), [])

    def test_unexpected_exit_after_boot_is_recorded(self):
        self.run_auto()
        self.run_auto(M3_FAULT="after-boot")
        st = self.state()
        self.assertIn(["after-boot", "failed", "unexpected-exit=1"], st)
        self.assertEqual(st[-1][:2], ["final", "failed"])

    def test_same_second_old_lines_are_not_taken_as_new(self):
        # 前の行と同じ秒でも、新しい行が出るまで待つ（数が増えたことを印に）。restart で別の識別が出れば「違う」
        self._write(os.path.join(self.fake, "sid-restart"), "session_" + "C" * 24)
        self.run_auto()
        self.assertEqual(self.obs()["m3.control_same"], "no")

    def test_restarts_during_settle_are_seen(self):
        self.run_auto()
        self._write(os.path.join(self.fake, "restarts"), "2\n")
        self._write(os.path.join(self.fake, "mainpid"), "4243\n")
        # after-boot の時の pid を残す前に変わる形を作らないため、after-boot を先に済ませる
        self.run_auto(M3_SETTLE="0")
        o = self.obs()
        self.assertEqual(o["m3.settle_restarts"], "2")

    def test_env_is_read_as_data_not_executed(self):
        canary = os.path.join(self.tmp, "executed")
        with open(os.path.join(self.work, "env"), "a") as f:
            f.write(f'touch "{canary}"\n')
        self.run_auto()
        self.assertFalse(os.path.exists(canary))
        self.assertIn("start-rc done", self.stages())

    def test_env_with_bad_unit_is_refused(self):
        self._write(os.path.join(self.work, "env"), 'declare -- RC_UNIT="ssh.service"\n')
        self.run_auto()
        self.assertIn(["env", "failed", "env-read"], self.state())
        self.assertEqual([c for c in self.calls() if c.startswith("systemctl start")], [])


class RcCollectTest(M3Base):
    def run_collect(self, **kw):
        return subprocess.run([os.path.join(self.bin, "bash"), COLLECT, self.work], env=self.env(**kw),
                              capture_output=True, text=True, timeout=60)

    def test_early_collect_says_unfinished(self):
        self._write(os.path.join(self.work, "state"), "check done 1 -\n")
        p = self.run_collect(M3_LIMIT="1")
        self.assertIn("=== M3 未完了 stage=check done ===", p.stdout)

    def test_collect_redacts_session_url_and_names(self):
        self.run_auto()
        self.run_auto()
        with open(os.path.join(self.fake, "journal"), "a") as f:
            f.write("9999999999 started on testbox by alice\n")
        p = self.run_collect()
        self.assertIn("final done", p.stdout)
        self.assertNotIn("session_", p.stdout)
        self.assertNotIn("https://", p.stdout)
        self.assertNotIn("testbox", p.stdout)
        self.assertNotIn("alice", p.stdout)
        self.assertIn("<URL>", p.stdout)


SETUP = os.path.join(ROOT, "tools", "m3", "rc_setup.sh")


class RcSetupTest(M3Base):
    def setUp(self):
        super().setUp()
        for t in ("id", "chmod", "pgrep", "kill", "script", "python3"):
            p = shutil.which(t)
            if p and not os.path.exists(os.path.join(self.bin, t)):
                os.symlink(p, os.path.join(self.bin, t))
        self._script(os.path.join(self.bin, "systemd-analyze"), '#!/bin/bash\necho "systemd-analyze $*" >> "$FAKE_DIR/calls"\n')
        self.units = os.path.join(self.tmp, "units")
        self.rcdir = os.path.join(self.tmp, "rc")
        os.makedirs(self.units)
        os.makedirs(self.rcdir)
        self.claude = os.path.join(self.tmp, "claude")
        self._script(self.claude, "#!/bin/bash\nexit 0\n")
        self.w2 = os.path.join(self.tmp, "w2")

    def run_setup(self, **kw):
        e = self.env(M3_UNIT_DIR=self.units, M3_WORK=self.w2, M3_RC_DIR=self.rcdir, M3_CLAUDE=self.claude, **kw)
        return subprocess.run([os.path.join(self.bin, "bash"), SETUP], env=e, capture_output=True, text=True, timeout=60)

    def test_setup_writes_units_and_starts_auto(self):
        if os.geteuid() != 0:
            self.skipTest("root だけ")
        p = self.run_setup()
        self.assertIn("=== M3-SETUP END ===", p.stdout, p.stdout + p.stderr)
        with open(os.path.join(self.units, UNIT)) as f:
            unit = f.read()
        self.assertIn(f'ExecStart=/usr/bin/script -q -e -f -c "exec {self.claude} remote-control --name arh-rc-test" /dev/null', unit)
        self.assertIn("Restart=always", unit)
        self.assertIn(f"Environment=HOME={self.fake}", unit)                # root のホームは実行時に読む
        self.assertIn("After=network-online.target", unit)
        self.assertNotIn("--no-create-session-in-dir", unit)
        c = self.calls()
        self.assertIn(f"systemctl enable --quiet {UNIT} arh-m3-auto.service", c)
        self.assertIn("systemctl start --no-block arh-m3-auto.service", c)
        self.assertTrue([x for x in c if x.startswith("systemd-analyze verify")])
        with open(os.path.join(self.w2, "env")) as f:
            self.assertEqual(f.read(), f'declare -- RC_UNIT="{UNIT}"\n')

    def test_execstop_sends_sigint_to_script_child(self):
        # unit の ExecStop の行に、systemd と同じ置き換え（$$ → $、$MAINPID → pid）をして、本物の script の子に流す。
        # 子が受けるのは SIGINT だけで、後始末の後に終わる（#107 の 0.4。C・E が手元で確かめた形）
        if os.geteuid() != 0:
            self.skipTest("root だけ")
        self.run_setup()
        with open(os.path.join(self.units, UNIT)) as f:
            stop = next(l for l in f if l.startswith("ExecStop="))[len("ExecStop="):].rstrip("\n")
        child = os.path.join(self.tmp, "child.py")
        log = os.path.join(self.tmp, "sig.log")
        self._write(child, "import signal,sys,time\n"
                           "def h(s,_):\n    log.write(signal.Signals(s).name+'\\n'); log.flush(); time.sleep(1); sys.exit(0)\n"
                           "signal.signal(signal.SIGINT,h); signal.signal(signal.SIGTERM,h)\nlog=open(sys.argv[1],'a')\n"
                           "time.sleep(60)\n")
        sc = subprocess.Popen(["script", "-q", "-e", "-f", "-c", f"exec {shutil.which('python3')} -I {child} {log}", "/dev/null"],
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            import time
            for _ in range(100):                     # 子が信号の受け手を置き終わる（記録のファイルを開く）まで待つ
                if os.path.exists(log):
                    break
                time.sleep(0.1)
            time.sleep(0.2)
            cmd = stop.replace("$MAINPID", str(sc.pid)).replace("$$", "$")
            argv = ["/bin/sh", "-c", cmd.split("-c ", 1)[1].strip().strip("'")]
            out = subprocess.run(argv, capture_output=True, text=True, timeout=70)
            sc.wait(timeout=30)
        finally:
            if sc.poll() is None:
                sc.kill()
        with open(log) as f:
            self.assertEqual(f.read().split(), ["SIGINT"])
        self.assertIn("ExecStop: 打ち切り no", out.stdout)

    def test_setup_refuses_gpu_host_and_earlier_run(self):
        self._script(os.path.join(self.bin, "nvidia-smi"), "#!/bin/bash\nexit 0\n")
        p = self.run_setup()
        self.assertIn("ABORT step=gpu-present", p.stdout)
        self.assertEqual(os.listdir(self.units), [])
        os.unlink(os.path.join(self.bin, "nvidia-smi"))
        os.makedirs(self.w2)
        p = self.run_setup()
        self.assertIn("ABORT step=earlier-run", p.stdout)
        self.assertEqual(os.listdir(self.units), [])


if __name__ == "__main__":
    unittest.main()
