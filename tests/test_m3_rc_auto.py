"""M3 の確かめ（#107）の自動の段 tools/m3/rc_auto.sh・開始 rc_setup.sh・回収 rc_collect.sh の試験。

全て偽物で動かす：PATH は偽の systemctl・journalctl・hostname・getent と、決まった本物の道具へのリンクだけ（本物の
systemctl・reboot に届かない）。偽の journal（FAKE_DIR/journal）の行は「秒 起動の単位 本文」。偽の systemctl は start・
restart・reboot で起動の単位（InvocationID）を新しくし、その単位に Remote Control の出力の形の行（セッションの URL）を、
止める側の単位に ExecStop の語の行を足す。偽の journalctl は _SYSTEMD_INVOCATION_ID=… でその単位の行だけを出す。
"""
import os
import shutil
import subprocess
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AUTO = os.path.join(ROOT, "tools", "m3", "rc_auto.sh")
COLLECT = os.path.join(ROOT, "tools", "m3", "rc_collect.sh")
SETUP = os.path.join(ROOT, "tools", "m3", "rc_setup.sh")
REAL = ["bash", "sh", "python3", "date", "cat", "tr", "awk", "grep", "sync", "mkdir", "touch", "dirname",
        "cut", "head", "tail", "install", "printf", "env", "ls", "sort", "cp"]
UNIT = "arh-rc-test.service"
AUTO_UNIT = "arh-m3-auto.service"
RUN = "r2"                                     # 回ごとの名（rc_setup.sh の引数。F の判断、#107）
RUN_UNIT = f"arh-rc-test-{RUN}.service"
RUN_AUTO = f"arh-m3-auto-{RUN}.service"
S1 = "env_" + "A" * 24                          # 環境の識別（CLI 2.1.332 の形。#107 の段 2）
S2 = "env_" + "B" * 24
S3 = "env_" + "C" * 24

SYSTEMCTL = r"""#!/bin/bash
echo "systemctl $*" >> "$FAKE_DIR/calls"
J="$FAKE_DIR/journal"
inv() { cat "$FAKE_DIR/inv" 2>/dev/null; }
newinv() { n=$(( $(cat "$FAKE_DIR/invn" 2>/dev/null || echo 0) + 1 )); echo "$n" > "$FAKE_DIR/invn"; echo "inv$n" > "$FAKE_DIR/inv"; }
say() { for s in "$@"; do { echo "$(date +%s) $(inv) ·✔︎· Connected · arh-rc"
  echo "$(date +%s) $(inv)     Capacity: 0/32 · New sessions will be created in the current directory"
  echo "$(date +%s) $(inv) Continue coding in the Claude mobile app or https://claude.ai/code?environment=$s"; } >> "$J"; done; }
stopline() { w=$(cat "$FAKE_DIR/stop-$1" 2>/dev/null || echo "sent-exited 2"); [ "$w" = none ] || echo "$(date +%s) $(inv) ExecStop: $w" >> "$J"; }
case "$1" in
  start) newinv; [ -e "$FAKE_DIR/no-session" ] || say $(cat "$FAKE_DIR/sids-start") ;;
  restart) stopline control
           [ -e "$FAKE_DIR/old-line" ] && say $(cat "$FAKE_DIR/sids-start")    # 止まる側が自分の行をもう一度出す形
           newinv; say $(cat "$FAKE_DIR/sids-restart" 2>/dev/null || cat "$FAKE_DIR/sids-start") ;;
  reboot) stopline reboot; echo boot-2 > "$FAKE_DIR/boot_id"; newinv
          for s in $(cat "$FAKE_DIR/sids-boot" 2>/dev/null || cat "$FAKE_DIR/sids-restart" 2>/dev/null || cat "$FAKE_DIR/sids-start"); do
            echo "9000000001 $(inv) Continue coding in the Claude mobile app or https://claude.ai/code?environment=$s" >> "$J"; done
          kill -KILL "$PPID" ;;
  disable) [ "$2" = --now ] && echo inactive > "$FAKE_DIR/active"; echo disabled > "$FAKE_DIR/enabled" ;;
  is-enabled) e=$(cat "$FAKE_DIR/en-$2" 2>/dev/null || cat "$FAKE_DIR/enabled" 2>/dev/null || echo enabled); echo "$e"; [ "$e" = enabled ] || exit 1 ;;   # 本物と同じ終了
  is-active) a=$(cat "$FAKE_DIR/act-$2" 2>/dev/null || echo inactive); echo "$a"; [ "$a" = active ] || exit 3 ;;
  show) p=$2; [ "$2" = -p ] && p=$3
        case "$p" in
          InvocationID) inv ;;
          ActiveState) cat "$FAKE_DIR/active" 2>/dev/null || echo active ;;
          NRestarts) cat "$FAKE_DIR/restarts" 2>/dev/null || echo 0 ;;
          MainPID) cat "$FAKE_DIR/mainpid" 2>/dev/null || echo 4242 ;;
          ExecMainStartTimestampMonotonic) echo 123456 ;;
        esac ;;
esac
exit 0
"""
JOURNALCTL = r"""#!/bin/bash
echo "journalctl $*" >> "$FAKE_DIR/jcalls"
want=""; fmt=cat
for a in "$@"; do case "$a" in _SYSTEMD_INVOCATION_ID=*) want=${a#*=} ;; short-iso) fmt=iso ;; json) fmt=json ;; esac; done
[ -f "$FAKE_DIR/journal" ] || exit 0
if [ "$fmt" = json ]; then          # -u・--since @t・--until @t の時刻の範囲。行の本文が「systemd: 」で始まれば systemd 自身の行
  exec python3 -I -c '
import json, sys
a = sys.argv[2:]
since = int(a[a.index("--since") + 1][1:]) if "--since" in a else 0
until = int(a[a.index("--until") + 1][1:]) if "--until" in a else 10**12
for line in open(sys.argv[1]):
    t, inv, msg = (line.rstrip("\n").split(" ", 2) + ["", ""])[:3]
    if not since <= int(t) <= until:
        continue
    sysd = msg.startswith("systemd: ")
    e = {"__REALTIME_TIMESTAMP": str(int(t) * 1000000), "SYSLOG_IDENTIFIER": "systemd" if sysd else "script",
         "MESSAGE": msg[len("systemd: "):] if sysd else msg}
    e["INVOCATION_ID" if sysd else "_SYSTEMD_INVOCATION_ID"] = inv
    print(json.dumps(e))
' "$FAKE_DIR/journal" "$@"
fi
awk -v w="$want" -v f="$fmt" '(w == "" || $2 == w) { t = $1; $1 = ""; $2 = ""; sub(/^  /, "");
  if (f == "iso") print t, "testbox", $0; else print $0 }' "$FAKE_DIR/journal"
"""
HOSTNAME = "#!/bin/bash\necho testbox\n"
# 本物の sleep の前に、注入の印（FAKE_DIR/late：「<起動の単位> <識別>」）があれば、今の起動の単位がそれと同じ時に 1 回だけ、
# その単位に識別の行を足す（戻る行が、最初の識別の後に遅れて出る形）
SLEEP = r"""#!/bin/bash
L="$FAKE_DIR/late"
if [ -f "$L" ] && [ "$(cut -d' ' -f1 "$L")" = "$(cat "$FAKE_DIR/inv" 2>/dev/null)" ]; then
  echo "$(date +%s) $(cut -d' ' -f1 "$L") Continue coding in the Claude mobile app or https://claude.ai/code?environment=$(cut -d' ' -f2 "$L")" >> "$FAKE_DIR/journal"; rm -f "$L"
fi
exec REALSLEEP "$@"
"""
GETENT = ("#!/bin/bash\ncase \"$2\" in root) echo \"root:x:0:0::$FAKE_DIR:/bin/sh\";; '' ) "
          "echo \"root:x:0:0::$FAKE_DIR:/bin/sh\"; echo 'alice:x:1000:1000::/srv/a:/bin/sh';; esac\n")


class M3Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.fake = os.path.join(self.tmp, "fake")
        self.bin = os.path.join(self.tmp, "bin")
        self.work = os.path.join(self.tmp, "arh-m3")
        self.dev = os.path.join(self.tmp, "dev")               # 偽の /dev（GPU の装置を置いても止まらないことの確かめ）
        self.rlocal = os.path.join(self.tmp, "opt-arh-tool-local")   # 研究のホストの運用の道具の置き場（このホストの物に依らない）
        self.mark = os.path.join(self.tmp, "arh-test-host")     # 試験用のホストの印のファイル（利用者が置く）
        for d in (self.fake, self.bin, self.work, self.dev):
            os.makedirs(d)
        for t in REAL:
            p = shutil.which(t)
            if p:
                os.symlink(p, os.path.join(self.bin, t))
        for name, body in (("systemctl", SYSTEMCTL), ("journalctl", JOURNALCTL), ("hostname", HOSTNAME),
                           ("getent", GETENT), ("sleep", SLEEP.replace("REALSLEEP", shutil.which("sleep")))):
            self._script(os.path.join(self.bin, name), body)
        self._write(os.path.join(self.fake, "boot_id"), "boot-1\n")
        self._write(self.mark, "")
        self._write(os.path.join(self.fake, "sids-start"), S1)
        self._write(os.path.join(self.work, "test-host.ok"), "boot-1")
        self._write(os.path.join(self.work, "env"), f'declare -- RC_UNIT="{UNIT}"\ndeclare -- AUTO_UNIT="{AUTO_UNIT}"\n')

    def _write(self, p, s):
        with open(p, "w") as f:
            f.write(s)

    def _script(self, p, body):
        self._write(p, body)
        os.chmod(p, 0o755)

    def fk(self, name, text):
        self._write(os.path.join(self.fake, name), text)

    def env(self, **kw):
        e = {"PATH": self.bin, "FAKE_DIR": self.fake, "M5_BOOT_ID_FILE": os.path.join(self.fake, "boot_id"),
             "M3_RESEARCH_LOCAL": self.rlocal, "M3_HOST_MARK": self.mark, "M3_POLL": "0", "M3_LIMIT": "3", "M3_SETTLE": "2", "M3_CTRL_SETTLE": "2", "M3_BOOT_EPOCH": "9000000000", "HOME": self.tmp,
             "LANG": "C.UTF-8"}
        e.update(kw)
        return e

    def run_auto(self, **kw):
        return subprocess.run([os.path.join(self.bin, "bash"), AUTO, self.work], env=self.env(**kw),
                              capture_output=True, text=True, timeout=60)

    def both(self, **kw):
        p = self.run_auto(**kw)
        self.assertEqual(p.returncode, -9, p.stderr)                       # 偽の再起動が止めた
        return self.run_auto(**kw)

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

    def _req_epoch(self):
        with open(os.path.join(self.work, "state")) as f:
            return next(int(l.split()[2]) for l in f if l.startswith("reboot requested"))

    def test_full_run_same_session_returns_and_cleans_up(self):
        p = self.both()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.stages(), ["check done", "start-rc done", "control done", "reboot requested",
                                         "after-boot done", "settle done", "cleanup done", "final done"])
        o = self.obs()
        self.assertEqual((o["m3.control_same"], o["m3.boot_same"], o["m3.boot_same_as_first"]), ("all", "all", "all"))
        self.assertEqual((o["m3.control_returned"], o["m3.boot_returned"], o["m3.boot_returned_as_first"]), ("1/1",) * 3)
        self.assertEqual((o["m3.start_sessions"], o["m3.control_sessions"], o["m3.before_reboot_sessions"],
                          o["m3.boot_sessions"]), ("1", "1", "1", "1"))
        self.assertEqual((o["m3.control_stop"], o["m3.reboot_stop"]), ("sent-exited", "sent-exited"))
        self.assertEqual((o["m3.settle_active"], o["m3.settle_same_process"], o["m3.settle_restarts"]), ("active", "yes", "0"))
        self.assertEqual(o["m3.stop_to_boot_s"], str(9000000000 - self._req_epoch()))
        self.assertEqual(o["m3.cleanup"], "inactive disabled")             # root の Remote Control を残さない（C の重要 2）
        self.assertEqual(o["m3.cleanup_auto"], "disabled")                 # 自動の試験の unit も無効（ユーザーの判断、0.6）
        self.assertIn(f"systemctl disable --now {UNIT}", self.calls())
        self.assertIn(f"systemctl disable {AUTO_UNIT}", self.calls())
        self.assertNotIn(f"systemctl disable --now {AUTO_UNIT}", self.calls())   # 自分を止めない
        with open(os.path.join(self.work, "obs.tsv")) as f:
            self.assertNotIn("env_", f.read())                              # 識別は結果に出さない
        n = len(self.calls())
        self.assertEqual(self.run_auto().returncode, 0)                    # 終わっていれば何もしない
        self.assertEqual(len(self.calls()), n)

    def test_old_server_reprinting_its_line_is_not_a_return(self):
        # C の重要 1 (i)：止まる側が自分の行をもう一度出し、新しいサーバは何も出さない → 「同じ」と読まない
        self.fk("old-line", "")
        self.fk("sids-restart", "")
        self.run_auto()
        self.assertEqual(self.obs()["m3.control_same"], "no-session")

    def test_old_line_then_different_new_session_is_not_same(self):
        # C の重要 1 (ii)：古い行の後に、新しいサーバが別のセッションを出す → 「違う」
        self.fk("old-line", "")
        self.fk("sids-restart", S2)
        self.run_auto()
        self.assertEqual((self.obs()["m3.control_same"], self.obs()["m3.control_returned"]), ("none", "0/1"))

    def test_boot_order_new_then_returned_is_same(self):
        # E の重大 2：起動の後に新しいセッションの行が先、戻った前のセッションの行が後でも「同じ」（集合で読む）
        # 前のセッションは S3。起動の後は新しい S1 が先に出て、戻った S3 が後。並べ替えても行の順でも S3 は先頭にならない
        self.fk("sids-start", S3)
        self.fk("sids-boot", f"{S1} {S3}")
        self.both()
        o = self.obs()
        self.assertEqual((o["m3.boot_same"], o["m3.boot_returned"], o["m3.boot_sessions"]), ("all", "1/1", "2"))

    def test_returned_line_after_first_sid_is_read_at_end_of_watch(self):
        # 2 回目の判定 C の (i)・E の (a)：起動の後は新しい S3 だけが先に出て、前の S1 は観察の間に遅れて出る → all。
        # 対照でも同じ（新しい S2 が先、S1 が遅れて）
        self.fk("sids-restart", S2)
        self.fk("sids-boot", S3)
        self.fk("late", f"inv2 {S1}")
        self.run_auto()
        self.fk("late", f"inv3 {S1}")
        self.run_auto()
        o = self.obs()
        self.assertEqual((o["m3.control_same"], o["m3.control_sessions"]), ("all", "2"))
        # 直前の全て {S2, S1} のうち遅れて戻った S1 だけ → some 1/2。最初の物 {S1} とは all（読み直さなければ none）
        self.assertEqual((o["m3.boot_same"], o["m3.boot_returned"], o["m3.boot_sessions"]), ("some", "1/2", "2"))
        self.assertEqual(o["m3.boot_same_as_first"], "all")

    def test_compares_with_all_sessions_before_reboot(self):
        # 2 回目の判定 C の (ii)・E の (b)：対照の単位に、戻った S3 と新しい S1（文字の順で先）が出て、再起動の後は S3 だけが
        # 戻る → 直前の全て {S1, S3} のうち 1 つ：some 1/2。最初の物 {S3} とは all
        self.fk("sids-start", S3)
        self.fk("sids-restart", f"{S1} {S3}")
        self.fk("sids-boot", S3)
        self.both()
        o = self.obs()
        self.assertEqual((o["m3.control_same"], o["m3.before_reboot_sessions"]), ("all", "2"))
        self.assertEqual((o["m3.boot_same"], o["m3.boot_returned"]), ("some", "1/2"))
        self.assertEqual((o["m3.boot_same_as_first"], o["m3.boot_returned_as_first"]), ("all", "1/1"))

    def test_boot_compares_with_session_before_reboot(self):
        # 対照で別のセッションになったら、起動の後は対照の後の物（再起動の直前の物）と比べ、最初の物とも別に記録する
        self.fk("sids-restart", S2)
        self.both()
        o = self.obs()
        self.assertEqual((o["m3.control_same"], o["m3.boot_same"], o["m3.boot_same_as_first"]), ("none", "all", "none"))

    def test_different_session_after_boot(self):
        self.fk("sids-boot", S3)
        self.both()
        self.assertEqual((self.obs()["m3.boot_same"], self.obs()["m3.control_same"]), ("none", "all"))

    def test_no_session_after_boot(self):
        self.fk("sids-boot", "")
        self.both()
        self.assertEqual((self.obs()["m3.after_boot_session"], self.obs()["m3.boot_same"]), ("no", "no-session"))
        self.assertIn("final done", self.stages())

    def test_reboot_stop_words_are_recorded(self):
        # E の重大 1：再起動の時の止め方を、打ち切り・子が無い・行が無いと分けて残す
        for word, want in (("timeout 55", "timeout"), ("no-child", "no-child"), ("none", "no-line")):
            with self.subTest(word=word):
                self.setUp()
                self.fk("stop-reboot", word)
                self.both()
                self.assertEqual(self.obs()["m3.reboot_stop"], want)

    def test_control_stop_without_line_is_no_line(self):
        self.fk("stop-control", "none")
        self.run_auto()
        self.assertEqual(self.obs()["m3.control_stop"], "no-line")

    def test_no_session_at_start_stops_and_cleans_up(self):
        self.fk("no-session", "")
        self.assertEqual(self.run_auto().returncode, 1)
        self.assertIn(["start-rc", "failed", "no-session"], self.state())
        self.assertNotIn("systemctl reboot", self.calls())
        self.assertIn(f"systemctl disable --now {UNIT}", self.calls())    # 失敗の道でも残さない
        self.assertEqual(self.stages()[-2:], ["cleanup done", "final failed"])

    def test_old_session_url_form_is_not_counted(self):
        # 識別は環境の形（env_…）だけを数える。前の版の CLI のセッションの URL（session_…）だけの出力は、識別なしと読む
        # （#107 の段 2：今の CLI 2.1.332 は起動の時に環境の URL だけを出す。F の判断）
        self.fk("sids-start", "session_" + "D" * 24)
        self.assertEqual(self.run_auto().returncode, 1)
        self.assertIn(["start-rc", "failed", "no-session"], self.state())

    def test_env_word_outside_the_url_is_not_counted(self):
        # URL の外の env_ で始まる語（設定の名など）は識別と数えない（C の PR #124 の軽微 1）
        self.both()
        n0 = self.obs()["m3.boot_sessions"]
        self.setUp()
        with open(os.path.join(self.bin, "systemctl")) as f:
            body = f.read()
        body = body.replace('say() { for s in "$@"; do {', 'say() { for s in "$@"; do { echo "$(date +%s) $(inv) loaded env_configuration_value_long"\n')
        self._script(os.path.join(self.bin, "systemctl"), body)
        self.both()
        self.assertEqual(self.obs()["m3.boot_sessions"], n0)
        self.assertEqual(self.obs()["m3.boot_same"], "all")

    def test_current_cli_screen_lines_are_read(self):
        # 偽の systemctl は、起動の単位ごとに今の CLI の画面の形の行（接続の表示・容量・環境の URL。#107 の段 2 の写しを
        # 識別を伏せて写した形）を出す。環境の識別だけが数えられ、容量の「0/32」などは識別と読まない
        self.both()
        o = self.obs()
        self.assertEqual((o["m3.start_sessions"], o["m3.boot_same"]), ("1", "all"))
        with open(os.path.join(self.fake, "journal")) as f:
            j = f.read()
        self.assertIn("Capacity: 0/32", j)
        self.assertIn("Connected", j)

    def test_rc_not_active_before_reboot_stops(self):
        self.fk("active", "failed\n")
        self.run_auto()
        self.assertIn(["reboot", "failed", "rc-not-active-before-reboot"], self.state())
        self.assertNotIn("systemctl reboot", self.calls())

    def test_check_failures_only_clean_up(self):
        # 2 回目の判定 C・E の軽微：check の失敗でも、rc_setup.sh が有効にした unit を無効にする（ほかは何もしない）
        for case in ("no-mark", "research-tooling", "no-mark-file"):
            with self.subTest(case=case):
                self.setUp()
                if case == "no-mark":
                    os.unlink(os.path.join(self.work, "test-host.ok"))
                elif case == "research-tooling":
                    os.makedirs(self.rlocal)                              # 研究のホストの運用の道具の置き場がある
                else:
                    os.unlink(self.mark)                                  # 印のファイルが無いホスト（研究のホスト）
                self.assertEqual(self.run_auto().returncode, 1)
                self.assertEqual(self.calls(), [f"systemctl disable --now {UNIT}", f"systemctl disable {AUTO_UNIT}",
                                                f"systemctl is-enabled {UNIT}", f"systemctl show -p ActiveState --value {UNIT}",
                                                f"systemctl is-enabled {AUTO_UNIT}"])
                self.assertEqual(self.stages()[-2:], ["cleanup done", "final failed"])
                self.assertEqual(self.obs()["m3.cleanup"], "inactive disabled")   # is-enabled の終了 1 で行が増えない
                self.assertEqual(self.obs()["m3.cleanup_auto"], "disabled")
                with open(os.path.join(self.work, "obs.tsv")) as f:
                    self.assertEqual(len(f.read().splitlines()), 2)

    def test_unexpected_exit_after_boot_is_recorded_and_cleans_up(self):
        self.run_auto()
        self.run_auto(M3_FAULT="after-boot")
        st = self.state()
        self.assertIn(["after-boot", "failed", "unexpected-exit=1"], st)
        self.assertEqual(st[-1][:2], ["final", "failed"])
        self.assertIn(f"systemctl disable --now {UNIT}", self.calls())

    def test_restarts_during_settle_are_seen(self):
        self.run_auto()
        self.fk("restarts", "2\n")
        self.run_auto()
        self.assertEqual(self.obs()["m3.settle_restarts"], "2")

    def test_env_is_read_as_data_not_executed(self):
        canary = os.path.join(self.tmp, "executed")
        with open(os.path.join(self.work, "env"), "a") as f:
            f.write(f'touch "{canary}"\n')
        self.run_auto()
        self.assertFalse(os.path.exists(canary))

    def test_env_with_bad_or_missing_unit_is_refused(self):
        for text in (f'declare -- RC_UNIT="ssh.service"\ndeclare -- AUTO_UNIT="{AUTO_UNIT}"\n',
                     f'declare -- RC_UNIT="{UNIT}"\n'):
            with self.subTest(text=text):
                self.setUp()
                self._write(os.path.join(self.work, "env"), text)
                self.run_auto()
                self.assertIn(["env", "failed", "env-read"], self.state())
                self.assertEqual([c for c in self.calls() if "disable" not in c and "show" not in c and "is-enabled" not in c], [])
                self.assertIn(f"systemctl disable --now {UNIT}", self.calls())     # 読めない時は固定の名で後片付け
                self.assertFalse([c for c in self.calls() if "ssh.service" in c])


class RcCollectTest(M3Base):
    def run_collect(self, **kw):
        return subprocess.run([os.path.join(self.bin, "bash"), COLLECT, self.work], env=self.env(**kw),
                              capture_output=True, text=True, timeout=60)

    def test_early_collect_says_unfinished(self):
        self._write(os.path.join(self.work, "state"), "check done 1 -\n")
        p = self.run_collect(M3_LIMIT="1")
        self.assertIn("=== M3 未完了 stage=check done ===", p.stdout)

    def test_collect_requires_work_argument_and_names_it(self):
        # 引数を忘れて前の回を黙って出さない（C の PR #116 の軽微 2）。読んだ場所の名を最初に出す
        p = subprocess.run([os.path.join(self.bin, "bash"), COLLECT], env=self.env(), capture_output=True, text=True,
                           timeout=60)
        self.assertIn("ABORT step=no-work-arg", p.stdout)
        self.both()
        p = self.run_collect()
        self.assertIn(f"=== M3 WORK {os.path.basename(self.work)}（{UNIT}） ===", p.stdout)

    def _state_time(self, stage):
        with open(os.path.join(self.work, "state")) as f:
            return next(int(l.split()[2]) for l in f if l.split()[:1] == [stage])

    def test_after_reboot_all_invocations_include_the_restarted_one(self):
        # 起動の後の全ての起動の単位を、再起動の要求から後片付けまで出す。起動し直しの原因（systemd の行）が読める
        # （0.5 の回の C の軽微 3、F の 0.6 の指示）。起動の単位の識別は出さない
        self.both()
        t0, t1 = self._state_time("reboot"), self._state_time("cleanup")
        first, second = "a" * 32, "b" * 32
        with open(os.path.join(self.fake, "journal"), "a") as f:
            f.write(f"{t0} {first} Connecting\n")
            f.write(f"{t0} {first} systemd: arh-rc-test.service: Main process exited, code=exited, status=1/FAILURE\n")
            f.write(f"{t0} {first} systemd: arh-rc-test.service: Scheduled restart job, restart counter is at 1.\n")
            for i in range(80):                                        # 画面の描き直しの行
                f.write(f"{t1} {second} redraw {i}\n")
            f.write(f"{t1 + 100} {second} after cleanup\n")              # 後片付けの後：範囲の外
        p = self.run_collect()
        out = p.stdout[p.stdout.index("=== M3 JOURNAL after-reboot-all BEGIN"):]
        self.assertIn("Main process exited, code=exited, status=1/FAILURE", out)
        self.assertIn("Scheduled restart job, restart counter is at 1.", out)
        self.assertIn("起動の単位 1", out)
        self.assertIn("再起動で止まる前の単位を含む", out)                 # 数を起動し直しの回数と読ませない（C の軽微 1）
        self.assertIn("redraw 0", out)
        self.assertIn("redraw 79", out)
        self.assertNotIn("redraw 30", out)                                 # 先頭 20・末尾 40 の間を省く
        self.assertIn("行を省いた", out)
        self.assertNotIn("after cleanup", out)
        self.assertNotIn(first, out)
        self.assertNotIn(second, out)
        jc = open(os.path.join(self.fake, "jcalls")).read()
        self.assertIn(f"-u {UNIT} --since @{t0} --until @{t1}", jc)

    def test_after_reboot_section_redacts_names_and_ids(self):
        # after の節にも、ホスト名・利用者名と 32 字の 16 進の識別の置き換えが効く（E の PR #118 の軽微 1・2）
        self.both()
        t0 = self._state_time("reboot")
        hexid = "c" * 32
        with open(os.path.join(self.fake, "journal"), "a") as f:
            f.write(f"{t0} {'d' * 32} systemd: started on testbox by alice, job {hexid}\n")
        p = self.run_collect()
        out = p.stdout[p.stdout.index("=== M3 JOURNAL after-reboot-all BEGIN"):]
        self.assertIn("started on <NAME> by <NAME>, job <ID>", out)
        for bad in ("testbox", "alice", hexid):
            self.assertNotIn(bad, out)

    def test_after_reboot_section_says_when_journal_is_gone(self):
        self.both()
        os.unlink(os.path.join(self.fake, "journal"))
        p = self.run_collect()
        self.assertIn("この時刻の範囲の journal は残っていない", p.stdout)

    def test_collect_has_each_invocation_and_redacts(self):
        self.both()
        mail = "a" + "@" + "b.example"                                   # 試験の値は実行の時に組む（漏えいの検査）
        ip = ".".join(["10", "1", "2", "3"])
        with open(os.path.join(self.fake, "journal"), "a") as f:
            f.write(f"9999999999 inv3 \x1b[2Kstarted by alice {mail} from {ip} env_ABCDEF123456\n")
        p = self.run_collect()
        self.assertIn("final done", p.stdout)
        for k in ("start", "control", "before-reboot", "boot"):
            self.assertIn(f"=== M3 JOURNAL {k} BEGIN", p.stdout)
        self.assertIn("ExecStop: sent-exited", p.stdout)                   # 止め方の行が写しに入る
        for bad in ("session_", "https://", "testbox", "alice", mail, ip, "env_ABC", "\x1b"):
            self.assertNotIn(bad, p.stdout)
        for good in ("<URL>", "<EMAIL>", "<IP>", "<env-ID>", "<NAME>"):
            self.assertIn(good, p.stdout)


class SetupBase(M3Base):
    """rc_setup.sh の試験の共通の準備（試験は持たない。C の PR #116 の軽微 3：親の試験を重ねて流さない）"""

    def setUp(self):
        super().setUp()
        for t in ("id", "chmod", "kill", "script"):
            p = shutil.which(t)
            if p and not os.path.exists(os.path.join(self.bin, t)):
                os.symlink(p, os.path.join(self.bin, t))
        self._script(os.path.join(self.bin, "systemd-analyze"), '#!/bin/bash\necho "systemd-analyze $*" >> "$FAKE_DIR/calls"\n')
        # 偽の pgrep：動いている Remote Control のサーバの数（FAKE_DIR/rc-count、既定 0）。このホストの本物のプロセスに依らない
        self._script(os.path.join(self.bin, "pgrep"),
                     '#!/bin/bash\necho "pgrep $*" >> "$FAKE_DIR/calls"\n'
                     '[ -f "$FAKE_DIR/pgrep-exit" ] && exit "$(cat "$FAKE_DIR/pgrep-exit")"\n'
                     'n=$(cat "$FAKE_DIR/rc-count" 2>/dev/null || echo 0)\necho "$n"; [ "$n" -gt 0 ]\n')
        self.units = os.path.join(self.tmp, "units")
        self.rcdir = os.path.join(self.tmp, "rc")
        self.jdir = os.path.join(self.tmp, "journal-dir")
        for d in (self.units, self.rcdir, self.jdir):
            os.makedirs(d)
        self.claude = os.path.join(self.tmp, "claude")
        self._script(self.claude, "#!/bin/bash\nexit 0\n")
        self.w2 = os.path.join(self.tmp, "w2")
        self.args = [RUN]

    def run_setup(self, **kw):
        e = self.env(M3_UNIT_DIR=self.units, M3_WORK=self.w2, M3_RC_DIR=self.rcdir, M3_CLAUDE=self.claude,
                     M3_JOURNAL_DIR=self.jdir)
        e.update(kw)
        return subprocess.run([os.path.join(self.bin, "bash"), SETUP, *self.args], env=e, capture_output=True, text=True,
                              timeout=60)



@unittest.skipUnless(os.geteuid() == 0, "root だけ（rc_setup.sh は root でなければ何もしない）")
class RcSetupTest(SetupBase):
    def test_setup_writes_units_and_starts_auto(self):
        self.fk("rc-count", "1")              # 試験用のホストの形：指示を受ける root の会話が Remote Control のサーバ（C の重要 1）
        p = self.run_setup()
        self.assertIn("=== M3-SETUP END ===", p.stdout, p.stdout + p.stderr)
        with open(os.path.join(self.units, RUN_UNIT)) as f:
            unit = f.read()
        self.assertIn(f'ExecStart=/usr/bin/script -q -e -f -c "exec {self.claude} remote-control --name arh-rc-test-{RUN}" /dev/null', unit)
        self.assertIn("Restart=always", unit)
        self.assertIn(f"Environment=HOME={self.fake}", unit)
        self.assertIn("After=network-online.target", unit)
        c = self.calls()
        self.assertIn(f"systemctl enable --quiet {RUN_UNIT} {RUN_AUTO}", c)
        self.assertIn(f"systemctl start --no-block {RUN_AUTO}", c)
        self.assertTrue([x for x in c if x.startswith("systemd-analyze verify")])
        with open(os.path.join(self.w2, "env")) as f:
            self.assertEqual(f.read(), f'declare -- RC_UNIT="{RUN_UNIT}"\ndeclare -- AUTO_UNIT="{RUN_AUTO}"\n')

    def _run_stop(self, mainpid):
        with open(os.path.join(self.units, RUN_UNIT)) as f:
            stop = next(l for l in f if l.startswith("ExecStop="))[len("ExecStop="):].rstrip("\n")
        cmd = stop.replace("$MAINPID", str(mainpid)).replace("$$", "$")       # systemd と同じ置き換え
        self.assertTrue(cmd.startswith("/bin/sh -c '") and cmd.endswith("'"), cmd)
        return subprocess.run(["/bin/sh", "-c", cmd[len("/bin/sh -c '"):-1]], capture_output=True, text=True, timeout=70)

    def test_execstop_sends_sigint_to_script_child(self):
        # 作った unit の ExecStop を、本物の script の子（代わりの小さいプロセス）に流す：子が受けるのは SIGINT だけで、
        # 待ちの内に終わり、語は sent-exited（#107 の 0.4、PR #110 の E の重大 1）
        self.run_setup()
        child = os.path.join(self.tmp, "child.py")
        log = os.path.join(self.tmp, "sig.log")
        self._write(child, "import signal,sys,time\n"
                           "def h(s,_):\n    log.write(signal.Signals(s).name+'\\n'); log.flush(); time.sleep(1); sys.exit(0)\n"
                           "signal.signal(signal.SIGINT,h); signal.signal(signal.SIGTERM,h)\nlog=open(sys.argv[1],'a')\n"
                           "time.sleep(60)\n")
        sc = subprocess.Popen(["script", "-q", "-e", "-f", "-c", f"exec {shutil.which('python3')} -I {child} {log}", "/dev/null"],
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):                     # 子が信号の受け手を置き終わる（記録のファイルを開く）まで待つ
                if os.path.exists(log):
                    break
                time.sleep(0.1)
            time.sleep(0.2)
            out = self._run_stop(sc.pid)
            sc.wait(timeout=30)
        finally:
            if sc.poll() is None:
                sc.kill()
        with open(log) as f:
            self.assertEqual(f.read().split(), ["SIGINT"])
        self.assertRegex(out.stdout.strip(), r"^ExecStop: sent-exited \d+$")

    def test_execstop_without_child_says_no_child(self):
        self.run_setup()
        sl = subprocess.Popen(["sleep", "30"])                     # 子の無いプロセス
        try:
            out = self._run_stop(sl.pid)
        finally:
            sl.kill()
            sl.wait()
        self.assertEqual(out.stdout.strip(), "ExecStop: no-child")

    def test_setup_refuses_research_host_volatile_journal_and_earlier_run(self):
        os.makedirs(self.rlocal)                                             # 研究のホストの運用の道具の置き場
        self.assertIn("ABORT step=research-tooling", self.run_setup().stdout)
        os.rmdir(self.rlocal)
        self._script(os.path.join(self.bin, "nvidia-smi"), "#!/bin/bash\nexit 0\n")   # GPU は止める理由にしない（指示その 35）
        self._write(os.path.join(self.dev, "nvidia0"), "")
        self.fk("rc-count", "2")                       # ホストの検査を越えて、次の検査（サーバの数）で止まる＝GPU では止まらない
        self.assertIn("ABORT step=rc-servers-many", self.run_setup().stdout)
        os.unlink(os.path.join(self.bin, "nvidia-smi"))
        os.unlink(os.path.join(self.dev, "nvidia0"))
        self.fk("rc-count", "2")                                             # サーバが 2 つ以上（指示の会話のほかにもある）
        self.assertIn("ABORT step=rc-servers-many", self.run_setup().stdout)
        self.assertTrue([c for c in self.calls() if c.startswith("pgrep -c -f ") and "remote-control" in c])
        self.fk("rc-count", "1")                                             # 指示を受ける会話のサーバだけ：止めない（C の重要 1）
        os.unlink(self.mark)
        self.assertIn("ABORT step=no-test-host-mark-file", self.run_setup().stdout)   # 印のファイルが無い（研究のホスト）
        self._write(os.path.join(self.tmp, "elsewhere"), "")
        os.symlink(os.path.join(self.tmp, "elsewhere"), self.mark)                    # 在る物へのリンク
        self.assertIn("ABORT step=no-test-host-mark-file", self.run_setup().stdout)   # リンクは印と読まない
        os.unlink(self.mark)
        self._write(self.mark, "")
        for code in ("2", "3"):                                              # pgrep の誤り（何も出さない）を 0 個と読まない
            self.fk("pgrep-exit", code)
            self.assertIn("ABORT step=pgrep-failed", self.run_setup().stdout)
        os.unlink(os.path.join(self.fake, "pgrep-exit"))
        self.assertIn("ABORT step=journal-not-persistent",
                      self.run_setup(M3_JOURNAL_DIR=os.path.join(self.tmp, "none")).stdout)
        shutil.rmtree(self.w2, True)                              # 上の止まりは作業の場所を作る前
        os.makedirs(self.w2)
        self.assertIn("ABORT step=earlier-run", self.run_setup().stdout)
        self.assertEqual(os.listdir(self.units), [])




@unittest.skipUnless(os.geteuid() == 0, "root だけ（rc_setup.sh は root でなければ何もしない）")
class RcSetupPerRunTest(SetupBase):
    """回ごとの名（F の判断、#107）：前の回の unit は、無効・停止なら残したまま次の回を始める。違えば何も変えずに止まる。"""

    def _old_units(self):
        for u in (UNIT, AUTO_UNIT):                                    # 0.5 の回の名（回が無い名）
            self._write(os.path.join(self.units, u), "[Unit]\nDescription=old\n")

    def test_previous_run_units_disabled_and_inactive_are_kept(self):
        self._old_units()
        for u in (UNIT, AUTO_UNIT):
            self.fk(f"en-{u}", "disabled")
        self.fk("rc-count", "1")
        p = self.run_setup()
        self.assertIn("=== M3-SETUP END ===", p.stdout, p.stdout + p.stderr)
        self.assertEqual(sorted(os.listdir(self.units)), sorted([UNIT, AUTO_UNIT, RUN_UNIT, RUN_AUTO]))
        for u in (UNIT, AUTO_UNIT):                                    # 前の回の物は変えていない
            self.assertEqual(open(os.path.join(self.units, u)).read(), "[Unit]\nDescription=old\n")
        self.assertFalse([c for c in self.calls() if ("disable" in c or "enable --" in c) and (f" {UNIT}" in c.split("--quiet")[0])])
        with open(os.path.join(self.units, RUN_AUTO)) as f:
            self.assertIn(f"rc_auto.sh {self.w2} {RUN}", f.read())     # 自動の段に回の名を渡す

    def test_previous_run_unit_enabled_or_active_stops_without_change(self):
        for state, step in ((("enabled", "inactive"), "prev-unit-enabled"), (("disabled", "active"), "prev-unit-active"),
                            (("", "inactive"), "prev-unit-enabled")):
            with self.subTest(state=state):
                self.setUp()
                self._old_units()
                self.fk(f"en-{AUTO_UNIT}", "disabled")
                self.fk(f"act-{AUTO_UNIT}", "inactive")
                self.fk(f"en-{UNIT}", state[0])
                self.fk(f"act-{UNIT}", state[1])
                p = self.run_setup()
                self.assertIn(f"ABORT step={step}", p.stdout)
                self.assertEqual(sorted(os.listdir(self.units)), sorted([UNIT, AUTO_UNIT]))   # 何も足していない
                self.assertFalse(os.path.exists(self.w2))

    def test_same_run_or_bad_name_stops(self):
        self._write(os.path.join(self.units, RUN_UNIT), "x")
        self.assertIn("ABORT step=units-exist", self.run_setup().stdout)
        for bad in ([], ["2"], ["r"], ["r1234"], ["r2;x"], ["../r2"]):
            self.args = bad
            self.assertIn("ABORT step=bad-run-name", self.run_setup().stdout)


class RcAutoPerRunTest(M3Base):
    def test_unreadable_env_cleans_up_this_runs_units(self):
        self._write(os.path.join(self.work, "env"), 'declare -- RC_UNIT="ssh.service"\n')
        p = subprocess.run([os.path.join(self.bin, "bash"), AUTO, self.work, RUN], env=self.env(), capture_output=True,
                           text=True, timeout=60)
        self.assertEqual(p.returncode, 1)
        self.assertIn(f"systemctl disable --now {RUN_UNIT}", self.calls())
        self.assertIn(f"systemctl disable {RUN_AUTO}", self.calls())
        self.assertNotIn(f"systemctl disable --now {UNIT}", self.calls())    # 前の回の unit に触れない


if __name__ == "__main__":
    unittest.main()
