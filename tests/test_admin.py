"""arh/admin.py（デプロイの管理者の段、#37）の試験。利用者の作成と命令は偽物。一時の場所を根にする。"""

from __future__ import annotations

import os
import stat
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest import mock

from arh import admin as ad
from arh import deploy as dp

HERE = os.path.dirname(os.path.abspath(__file__))
PROFILE = os.path.join(HERE, "..", "profiles", "basilisk-cupy", "project.toml")


class User:
    def __init__(self, name, uid):
        self.pw_name, self.pw_uid, self.pw_gid = name, uid, uid
        self.pw_dir = f"/home/{name}"


class TimerSys:
    """stop_timer の試験の偽物（命令の終了と出力を決める）。"""

    def __init__(self, disable_rc=0, enabled="disabled", active="inactive", root="/", fake=True, missing=False):
        self.root, self.fake, self.calls = root, fake, []
        self.disable_rc, self.enabled, self.active, self.missing = disable_rc, enabled, active, missing

    def call(self, argv, **k):
        self.calls.append(argv)
        if argv[1] == "disable":
            return subprocess.CompletedProcess(argv, self.disable_rc, "", "")
        if self.missing:
            return subprocess.CompletedProcess(argv, 1, "", "Failed: No such file or directory")
        return subprocess.CompletedProcess(argv, 0, (self.enabled if argv[1] == "is-enabled" else self.active) + "\n", "")


class StopTimerTests(unittest.TestCase):
    def test_stops_whatever_the_state_and_reads_back(self):
        for state in ("enabled", "enabled-runtime", "disabled", "static"):
            ts = TimerSys(enabled="disabled")
            r = ad.stop_timer(ts)
            self.assertEqual(ts.calls[0], ["systemctl", "disable", "--now", "arh-dispatch.timer"], state)
            self.assertTrue(r["ok"])
        self.assertTrue(ad.stop_timer(TimerSys(missing=True))["ok"])          # unit が無い
        self.assertEqual(ad.stop_timer(TimerSys(missing=True))["state"], "not-found")

    def test_not_ok_when_still_enabled_active_or_failed(self):
        for kw in (dict(enabled="enabled"), dict(enabled="enabled-runtime"), dict(active="active"),
                   dict(enabled="unknown"), dict(disable_rc=1, enabled="enabled")):
            r = ad.stop_timer(TimerSys(**kw))
            self.assertFalse(r["ok"], kw)
            self.assertIn("確かめられない", r["detail"])

    def test_timeouts_are_failures(self):
        # 戻らない systemctl で止まらない（#70 の 3）：停止の時間切れは「止められたと確かめられない」
        class Slow(TimerSys):
            def call(self, argv, **k):
                self.calls.append((argv, k.get("timeout")))
                raise subprocess.TimeoutExpired(argv, k.get("timeout") or 0)
        ts = Slow()
        r = ad.stop_timer(ts)
        self.assertFalse(r["ok"])
        self.assertIn("時間切れ", r["detail"])

    def test_sys_call_has_a_default_timeout_and_cmd_reports_it(self):
        seen = []

        def run(argv, **k):
            seen.append(k.get("timeout"))
            raise subprocess.TimeoutExpired(argv, k.get("timeout"))
        sysx = ad.Sys(root="/", run=run, fake=True)
        plan = ad.Plan()
        with self.assertRaises(ad.AdminError) as cm:
            ad._cmd(sysx, ["systemctl", "daemon-reload"], False, plan, "systemctl daemon-reload")
        self.assertEqual(seen, [ad.CMD_TIMEOUT])
        self.assertIn("時間切れ", cm.exception.problems[0])

    def test_alternate_root_is_refused(self):
        ts = TimerSys(root="/tmp/x", fake=False)
        self.assertFalse(ad.stop_timer(ts)["ok"])
        self.assertEqual(ts.calls, [])


class FakeSys(ad.Sys):
    """利用者は辞書、命令は記録。useradd・loginctl の効果だけを真似る。所有の付け替えは本物（root の試験だけ）。"""

    def __init__(self, root):
        super().__init__(root=root, run=self.fake_run, fake=True)
        self.users: dict[str, User] = {}
        self.groups: dict[str, set[str]] = {}
        self.calls: list[list[str]] = []
        self.next_uid = 61000
        for b in (ad.POLKIT_BIN, ad.DBUS_BINS[0]):            # 既定は polkit の本体と D-Bus がある系（無い形は別の試験）
            self.touch(b)

    def touch(self, real):
        p = self.path(real)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").close()

    def fake_run(self, argv, **k):
        self.calls.append(argv)
        if argv[0] == "useradd":
            name = argv[-1]
            self.users[name] = User(name, self.next_uid)
            self.groups[name] = {name}
            if "-m" in argv:                                   # ホームを作る（利用者の所有・0700）
                h = self.path(self.users[name].pw_dir)
                os.makedirs(h, exist_ok=True)
                os.chown(h, self.next_uid, self.next_uid)
                os.chmod(h, 0o700)
            self.next_uid += 1
        elif argv[:5] == ["env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "install", "-y"]:
            out = ""
            if "polkitd" in argv:
                self.touch(ad.POLKIT_BIN)
                out += ("Unpacking polkitd (126-2) ...\nSetting up libpolkit-gobject-1-0:amd64 (126-2) ...\n"
                        "Setting up polkitd (126-2) ...\n")
            if "dbus" in argv:
                self.touch(ad.DBUS_BINS[0])
                out += "Setting up dbus (1.16.2-2) ...\n"
            return subprocess.CompletedProcess(argv, 0, out, "")
        elif argv[:2] == ["loginctl", "enable-linger"]:
            p = self.path(f"/var/lib/systemd/linger/{argv[2]}")
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "w").close()
        return subprocess.CompletedProcess(argv, 0, "", "")

    def user(self, name):
        return self.users.get(name)

    def groups_of(self, name):
        return self.groups.get(name, set())

    def root_ids(self):
        return os.getuid(), os.getgid()


_net = None
_refuse = None


def setUpModule():
    """root の権限で動く道具の試験は、既定が偽物（F の条件、PR #40）：試験の全体で本物の命令を「呼ばれたら失敗」に
    差し替える。どの試験が偽物を渡し忘れても、守りが壊れても、本物の useradd などに届かない。"""
    global _net, _refuse

    def refuse(argv, **k):
        raise AssertionError(f"本物の命令に届いた：{argv[:1]}")
    _refuse = refuse
    _net = mock.patch.object(ad.subprocess, "run", refuse)
    _net.start()


def tearDownModule():
    _net.stop()


def cfg():
    with open(PROFILE, "rb") as f:
        return tomllib.load(f)


class NetTests(unittest.TestCase):
    def test_default_runner_never_reaches_real_commands(self):
        # 網そのものを確かめる。網が壊れても害が無いよう、破壊的な命令は使わない（E の判定 PR #40 の M1）
        self.assertIs(ad.subprocess.run, _refuse)                 # 差し替わっている（呼ばずに確かめる）
        with self.assertRaises(AssertionError):
            ad.Sys(root="/").call(["true"])                       # 既定の命令（指定なし）でも網で止まる


@unittest.skipUnless(os.geteuid() == 0, "所有の付け替えは root の試験だけ")
class AdminTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "root")
        home = os.path.join(self.tmp.name, "claude-home")
        os.makedirs(os.path.join(home, "sessions"))
        dp.deploy(PROFILE, None, self.root, claude_home=home, home=self.tmp.name + "/h", run_doctor=False)
        self.c = cfg()
        self.sys = FakeSys(self.root)
        self.st = self.c["deploy"]["state"]

    def p(self, real):
        return self.sys.path(real)

    def admin(self, dry=False):
        return ad.run_admin(self.c, dry_run=dry, sysx=self.sys, require_root=False)

    def test_progress_marks_each_stage(self):
        # 段の進みの印（#54：M5 の強制終了の試験が、段の開始を待ってから止める）。指定が無ければ書かない
        pf = os.path.join(self.tmp.name, "progress")
        with mock.patch.dict(os.environ, {"ARH_PROGRESS_FILE": pf}):
            self.admin()
        with open(pf) as f:
            ev = [l.split()[1:] for l in f]
        names = ["os-users", "ownership", "trust", "units", "scheduling"]
        self.assertEqual(ev, [x for n in names for x in ([n, "start"], [n, "done"])])
        os.unlink(pf)
        with mock.patch.dict(os.environ, {"ARH_PROGRESS_FILE": pf}):  # 本物の run_admin の dry-run は書かない（C の重要 1）
            self.admin(dry=True)
        self.assertFalse(os.path.exists(pf))
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ARH_PROGRESS_FILE", None)
            self.admin()
        self.assertFalse(os.path.exists(pf))

    def test_dry_run_plans_and_changes_nothing(self):
        before = {d: os.lstat(os.path.join(d, n)).st_uid for d, _, ns in os.walk(self.root) for n in ns}
        rep = self.admin(dry=True)
        self.assertTrue(rep["ok"])
        acts = [a for s in rep["stages"] for a in s["actions"]]
        self.assertIn("利用者 arh-orch を作る", acts)
        self.assertIn("linger arh-a を有効にする", acts)
        self.assertTrue(any(a.startswith(f"{self.st}/a/jobs：arh-a") for a in acts))
        self.assertIn("systemctl daemon-reload", acts)
        self.assertEqual(self.sys.calls, [["systemctl", "is-enabled", "arh-dispatch.timer"],      # 読むだけの命令だけ
                                          ["systemctl", "is-active", "arh-dispatch.timer"]])
        self.assertFalse(os.path.exists(self.p("/etc/systemd/system/arh-role@.service")))
        after = {d: os.lstat(os.path.join(d, n)).st_uid for d, _, ns in os.walk(self.root) for n in ns}
        self.assertEqual(before, after)

    def test_apply_then_idempotent(self):
        rep = self.admin()
        self.assertTrue(rep["ok"], rep)
        self.assertEqual(sorted(self.sys.users), sorted(["arh-orch"] + [f"arh-{r}" for r in self.c["roles"]]))
        jobs = os.lstat(self.p(f"{self.st}/a/jobs"))
        self.assertEqual((jobs.st_uid, stat.S_IMODE(jobs.st_mode)), (self.sys.users["arh-a"].pw_uid, 0o755))
        wd = os.lstat(self.p(os.path.join(self.c["deploy"]["root"], self.c["roles"]["a"]["workdir"])))
        self.assertEqual((wd.st_uid, stat.S_IMODE(wd.st_mode)), (self.sys.users["arh-a"].pw_uid, 0o700))   # 作業の場所
        self.assertEqual(stat.S_IMODE(os.lstat(self.p(self.c["deploy"]["root"])).st_mode), 0o755)
        disp = os.lstat(self.p(f"{self.st}/dispatch"))
        self.assertEqual(disp.st_uid, self.sys.users["arh-orch"].pw_uid)
        self.assertEqual(os.lstat(self.p(f"{self.st}/a/out")).st_uid, os.getuid())     # root（試験では実行者）
        self.assertEqual(stat.S_IMODE(os.lstat(self.p(f"{self.st}/a/out")).st_mode), 0o700)
        with open(self.p("/etc/systemd/system/arh-role@.service")) as f:
            unit = f.read()
        self.assertIn("User=arh-%i", unit)
        self.assertIn("--owner arh-%i", unit)
        self.assertNotIn("WorkingDirectory=", unit)
        body = [ln for ln in unit.splitlines() if not ln.startswith("#")]
        self.assertFalse(any("@" in ln.replace("arh-role@", "") for ln in body))
        with open(self.p("/etc/systemd/system/arh-role@a.service.d/10-arh.conf")) as f:
            self.assertIn(f"WorkingDirectory={self.c['deploy']['root']}/{self.c['roles']['a']['workdir']}", f.read())
        self.assertEqual(sum(c == ["systemctl", "daemon-reload"] for c in self.sys.calls), 1)
        self.sys.calls.clear()
        rep = self.admin()                                                 # 2 回目は daemon-reload だけ（毎回呼ぶ）
        self.assertTrue(rep["ok"])
        self.assertEqual([a for s in rep["stages"] for a in s["actions"]], ["systemctl daemon-reload"])
        self.assertEqual(self.sys.calls, [["systemctl", "daemon-reload"], ["pkaction", "--action-id", ad.MANAGE_UNITS],
                                          ["systemctl", "is-enabled", "arh-dispatch.timer"],
                                          ["systemctl", "is-active", "arh-dispatch.timer"]])

    def _claude(self, r):
        return self.p(os.path.join("/home", f"arh-{r}", ".claude"))

    def test_role_claude_dir_is_created_0700_and_owned_by_the_role(self):
        # K4-1 R2（#20 7453269390）：展開の中の Claude Code が ~/.claude を既定の 755 で作り、確かめの (c) が FAIL した
        for r in self.c["roles"]:                      # 試験の準備（前置きの展開）が作った物を消し、本物の計算機の形にする
            os.rmdir(self._claude(r))
        rep = self.admin()
        self.assertTrue(rep["ok"], rep)
        for r in self.c["roles"]:
            s = os.lstat(self._claude(r))
            self.assertEqual((stat.S_ISDIR(s.st_mode), s.st_uid, s.st_gid, stat.S_IMODE(s.st_mode)),
                             (True, self.sys.users[f"arh-{r}"].pw_uid, self.sys.users[f"arh-{r}"].pw_gid, 0o700), r)
        self.assertFalse(os.path.exists(self.p(os.path.join("/home", "arh-orch", ".claude"))))       # 判定の利用者には作らない
        acts = [a for s in rep["stages"] if s["stage"] == "os-users" for a in s["actions"]]
        self.assertIn("arh-c の ~/.claude を 0700 で作る", acts)

    def test_role_claude_dir_with_wrong_mode_or_owner_is_fixed(self):
        self.assertTrue(self.admin()["ok"])
        os.chmod(self._claude("c"), 0o755)
        os.chown(self._claude("a"), os.getuid(), os.getgid())
        dry = self.admin(dry=True)
        acts = [a for s in dry["stages"] if s["stage"] == "os-users" for a in s["actions"]]
        self.assertIn(f"arh-c の ~/.claude を arh-c の 0700 にする（今は uid {self.sys.users['arh-c'].pw_uid}・0o755）", acts)
        self.assertIn(f"arh-a の ~/.claude を arh-a の 0700 にする（今は uid {os.getuid()}・0o700）", acts)
        self.assertEqual(stat.S_IMODE(os.lstat(self._claude("c")).st_mode), 0o755)     # dry-run は変えない
        self.assertTrue(self.admin()["ok"])
        for r in ("a", "c"):
            s = os.lstat(self._claude(r))
            self.assertEqual((s.st_uid, stat.S_IMODE(s.st_mode)), (self.sys.users[f"arh-{r}"].pw_uid, 0o700), r)
        again = self.admin(dry=True)
        self.assertEqual([a for s in again["stages"] if s["stage"] == "os-users" for a in s["actions"]], [])

    def test_role_claude_dir_with_only_owner_or_only_group_wrong_is_fixed(self):
        # E 7453483829 の穴 1：権限は 0700 のまま、所有だけ（root）・群だけ（別の群）が違う物も直す
        self.assertTrue(self.admin()["ok"])
        ua, uc = self.sys.users["arh-a"], self.sys.users["arh-c"]
        os.chown(self._claude("a"), os.getuid(), ua.pw_gid)               # 所有だけが違う
        os.chown(self._claude("c"), uc.pw_uid, os.getgid())               # 群だけが違う
        for r in ("a", "c"):
            self.assertEqual(stat.S_IMODE(os.lstat(self._claude(r)).st_mode), 0o700)
        acts = [a for s in self.admin(dry=True)["stages"] if s["stage"] == "os-users" for a in s["actions"]]
        self.assertIn(f"arh-a の ~/.claude を arh-a の 0700 にする（今は uid {os.getuid()}・0o700）", acts)
        self.assertIn(f"arh-c の ~/.claude を arh-c の 0700 にする（今は uid {uc.pw_uid}・0o700）", acts)
        self.assertEqual(os.lstat(self._claude("a")).st_uid, os.getuid())     # dry-run は変えない
        self.assertTrue(self.admin()["ok"])
        for r, u in (("a", ua), ("c", uc)):
            s = os.lstat(self._claude(r))
            self.assertEqual((s.st_uid, s.st_gid, stat.S_IMODE(s.st_mode)), (u.pw_uid, u.pw_gid, 0o700), r)
        self.assertEqual([a for s in self.admin(dry=True)["stages"] if s["stage"] == "os-users" for a in s["actions"]], [])

    def test_dry_run_does_not_create_a_missing_role_claude_dir(self):
        # E 7453483829 の穴 2：無い時の dry-run は作らず、計画だけを書く
        self.assertTrue(self.admin()["ok"])
        os.rmdir(self._claude("c"))
        acts = [a for s in self.admin(dry=True)["stages"] if s["stage"] == "os-users" for a in s["actions"]]
        self.assertIn("arh-c の ~/.claude を 0700 で作る", acts)
        self.assertFalse(os.path.lexists(self._claude("c")))

    def test_role_claude_link_or_file_is_refused_and_not_followed(self):
        self.assertTrue(self.admin()["ok"])
        target = self.p("/srv/elsewhere")
        os.makedirs(target)
        os.chmod(target, 0o755)
        os.rmdir(self._claude("c"))
        os.symlink(target, self._claude("c"))
        rep = self.admin()
        self.assertFalse(rep["ok"])
        self.assertTrue(any("arh-c の ~/.claude がリンクかディレクトリでない" in p for s in rep["stages"] for p in s["problems"]))
        self.assertEqual((os.lstat(target).st_uid, stat.S_IMODE(os.lstat(target).st_mode)), (os.getuid(), 0o755))
        os.unlink(self._claude("c"))
        open(self._claude("c"), "w").close()
        rep = self.admin()
        self.assertFalse(rep["ok"])
        self.assertTrue(any("arh-c の ~/.claude がリンクかディレクトリでない" in p for s in rep["stages"] for p in s["problems"]))

    def test_role_claude_dir_needs_the_user_and_an_absolute_home(self):
        plan = ad.Plan()
        with self.assertRaises(ad.AdminError) as cm:
            ad._claude_dir(self.sys, "arh-nobody", False, plan)
        self.assertIn("利用者 arh-nobody が無い", cm.exception.problems[0])
        ad._claude_dir(self.sys, "arh-nobody", True, plan)                       # dry-run は計画に書くだけ
        self.assertIn("arh-nobody の ~/.claude を 0700 で作る（利用者は上で作る）", plan.actions)
        self.sys.users["arh-rel"] = User("arh-rel", 61999)
        self.sys.users["arh-rel"].pw_dir = "home/arh-rel"
        with self.assertRaises(ad.AdminError) as cm:
            ad._claude_dir(self.sys, "arh-rel", True, ad.Plan())
        self.assertIn("絶対パスでない", cm.exception.problems[0])

    def test_fix_dir_refuses_a_regular_file(self):
        # E 7453483829 の穴 3：lstat の後にファイルへ差し替えられても、O_DIRECTORY で開けずに止まり、ファイルを変えない
        f = self.p("/srv/plain")
        os.makedirs(os.path.dirname(f), exist_ok=True)
        open(f, "w").close()
        os.chmod(f, 0o644)
        with self.assertRaises(ad.AdminError):
            ad._fix_dir(f, 12345, 12345, "arh-x")
        self.assertEqual((os.lstat(f).st_uid, stat.S_IMODE(os.lstat(f).st_mode)), (os.getuid(), 0o644))

    def test_fix_dir_does_not_follow_a_link(self):
        target = self.p("/srv/t2")
        os.makedirs(target)
        os.chmod(target, 0o755)
        link = self.p("/srv/l2")
        os.symlink(target, link)
        with self.assertRaises(ad.AdminError):
            ad._fix_dir(link, 12345, 12345, "arh-x")
        self.assertEqual((os.lstat(target).st_uid, stat.S_IMODE(os.lstat(target).st_mode)), (os.getuid(), 0o755))

    def test_dry_run_right_after_apply_needs_no_user_or_ownership_change(self):
        # (c) 権限の分離（#128）は、当てた直後の dry-run で os-users・ownership の要る操作が 0 であることを PASS の条件にする：
        # その前提（管理者の段は冪等）を固定する（E の #128 の追加）
        self.assertTrue(self.admin()["ok"])
        rep = self.admin(dry=True)
        by = {s["stage"]: s for s in rep["stages"]}
        for k in ("os-users", "ownership"):
            self.assertEqual((by[k]["actions"], by[k]["problems"]), ([], []), k)

    def _no(self, *bins):
        for b in bins:
            os.unlink(self.p(b))

    def test_polkit_missing_is_installed_with_apt(self):
        # polkit の本体が無い系（M5 の 4 回目の試験のホスト）：apt で入れ、入れたことを操作に書く。2 回目は入れない
        self._no(ad.POLKIT_BIN)
        self.sys.touch(ad.APT_GET)
        rep = self.admin()
        self.assertTrue(rep["ok"], rep)
        apt = [c for c in self.sys.calls if "apt-get" in c]
        self.assertEqual(apt, [["env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "install", "-y",
                                "--no-install-recommends", "polkitd"]])
        sched = next(s for s in rep["stages"] if s["stage"] == "scheduling")
        # 入った包みと版（依存を含む）を報告の操作に残す（PR #103 の E の軽微 1）
        self.assertIn("polkitd を入れる（apt。判定の利用者が役割の unit を始めるのに要る）："
                      "入った包み libpolkit-gobject-1-0:amd64 126-2、polkitd 126-2", sched["actions"])
        self.sys.calls.clear()
        self.assertTrue(self.admin()["ok"])
        self.assertFalse([c for c in self.sys.calls if "apt-get" in c])          # 冪等

    def test_dbus_missing_is_installed_too(self):
        self._no(ad.POLKIT_BIN, ad.DBUS_BINS[0])
        self.sys.touch(ad.APT_GET)
        self.assertTrue(self.admin()["ok"])
        self.assertEqual([c[-2:] for c in self.sys.calls if "apt-get" in c], [["polkitd", "dbus"]])

    def test_polkit_missing_without_apt_stops_before_rules(self):
        # apt でない系：入れる物の名を示して止め、規則・unit を置かない
        self._no(ad.POLKIT_BIN)
        rep = self.admin()
        self.assertFalse(rep["ok"])
        sched = next(s for s in rep["stages"] if s["stage"] == "scheduling")
        self.assertIn("polkitd が無い", sched["problems"][0])
        self.assertFalse(os.path.exists(self.p(ad.POLKIT_RULE)))
        self.assertFalse([c for c in self.sys.calls if "apt-get" in c])

    def test_apt_failure_stops(self):
        self._no(ad.POLKIT_BIN)
        self.sys.touch(ad.APT_GET)
        real = self.sys.fake_run
        self.sys.run = lambda argv, **k: (subprocess.CompletedProcess(argv, 100, "", "") if "apt-get" in argv
                                          else real(argv, **k))
        rep = self.admin()
        self.assertFalse(rep["ok"])
        self.assertIn("失敗（終了 100）", next(s for s in rep["stages"] if s["stage"] == "scheduling")["problems"][0])

    def test_installed_but_binary_missing_stops(self):
        self._no(ad.POLKIT_BIN)
        self.sys.touch(ad.APT_GET)
        real = self.sys.fake_run
        self.sys.run = lambda argv, **k: (subprocess.CompletedProcess(argv, 0, "", "") if "apt-get" in argv
                                          else real(argv, **k))
        rep = self.admin()
        self.assertFalse(rep["ok"])
        self.assertIn("本体が見つからない", next(s for s in rep["stages"] if s["stage"] == "scheduling")["problems"][0])

    def test_polkit_unreachable_stops(self):
        # 本体に問い合わせられない（D-Bus で起動しない）なら、展開を成功と報告しない（C の 4 回目の重要 1 の (b)）
        real = self.sys.fake_run
        self.sys.run = lambda argv, **k: (subprocess.CompletedProcess(argv, 1, "", "") if argv[0] == "pkaction"
                                          else real(argv, **k))
        rep = self.admin()
        self.assertFalse(rep["ok"])
        self.assertIn("polkit に問い合わせられない", next(s for s in rep["stages"] if s["stage"] == "scheduling")["problems"][0])

    def test_dry_run_reports_polkit_install_without_running(self):
        self._no(ad.POLKIT_BIN)
        self.sys.touch(ad.APT_GET)
        rep = ad.run_admin(self.c, dry_run=True, sysx=self.sys, require_root=False)
        sched = next(s for s in rep["stages"] if s["stage"] == "scheduling")
        self.assertTrue(any("polkitd を入れる" in a for a in sched["actions"]))
        self.assertFalse([c for c in self.sys.calls if "apt-get" in c or c[0] == "pkaction"])

    def test_existing_user_in_admin_group_refused(self):
        self.sys.users["arh-a"] = User("arh-a", 60500)
        self.sys.groups["arh-a"] = {"arh-a", "sudo"}
        rep = self.admin()
        self.assertFalse(rep["ok"])
        self.assertIn("管理者の群", rep["stages"][0]["problems"][0])
        self.assertEqual(len(rep["stages"]), 1)                            # 後の段に進まない
        self.assertFalse(any(c[0] == "useradd" for c in self.sys.calls))   # 拒むときはほかの利用者も作らない

    def test_writable_parent_of_state_refused(self):
        self.admin()
        os.chmod(self.p("/var/lib"), 0o777)
        rep = self.admin()
        st = next(s for s in rep["stages"] if s["stage"] == "ownership")
        self.assertEqual(st["status"], "failed")
        self.assertTrue(any("/var/lib：" in x for x in st["problems"]))

    def test_symlinked_out_refused(self):
        import shutil
        out = self.p(f"{self.st}/a/out")
        shutil.rmtree(out)
        os.symlink(self.tmp.name, out)
        rep = self.admin()
        st = next(s for s in rep["stages"] if s["stage"] == "ownership")
        self.assertEqual(st["status"], "failed")
        self.assertTrue(any("/a/out：種類が違う" in x for x in st["problems"]))

    def test_unit_start_args_work_without_local_override(self):
        import json as _json
        from arh import __main__ as m
        self.admin()
        local = self.p(os.path.join(self.c["deploy"]["config"], "local.toml"))
        st = os.stat(local)
        self.assertEqual((st.st_size, stat.S_IMODE(st.st_mode)), (0, 0o644))   # 指定が無くても空で置く・読める
        with open(self.p("/etc/systemd/system/arh-role@.service")) as f:
            line = next(ln for ln in f.read().splitlines() if ln.startswith("ExecStartPre=+"))
        args = line.split("bin/arh", 1)[1].split()
        args = [a.replace("%i", "a") for a in args]
        args = [self.p(a) if a.startswith(("/etc/", "/var/")) else a for a in args]   # 展開した場所に向ける
        import sys as _sys
        _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from tests_helpers_token import fake_token_file
        tok = fake_token_file(self.tmp.name)
        with mock.patch.dict(os.environ, {"INVOCATION_ID": "0123abcd", "GH_TOKEN": "arh-test-" + "token-" + "mark"}), \
                mock.patch("arh.admin.token_file", lambda cfg, u: tok):
            self.assertEqual(m.main(args), 0)                                 # unit の引数で実際に読める
        with open(self.p(f"{self.st}/a/record.json")) as f:
            self.assertEqual(_json.load(f)["status"], "running")

    def test_alternate_root_without_fake_refused(self):
        # 守りが壊れても本物の計算機を変えないよう、命令は「呼ばれたら記録するだけ」の偽物にする（旗は偽物でない）
        called = []

        def rec(argv, **k):
            called.append(argv)
            return subprocess.CompletedProcess(argv, 0, "", "")
        notfake = ad.Sys(root=self.root, run=rec)
        with self.assertRaises(ad.AdminError):
            ad.run_admin(self.c, sysx=notfake, require_root=False)
        self.assertEqual(called, [])                                        # 命令を 1 つも動かさない
        from arh import __main__ as m
        with mock.patch.object(m.admin, "Sys", lambda root: ad.Sys(root=root, run=rec)):
            self.assertEqual(m.main(["deploy-admin", "--profile", PROFILE, "--root", self.root]), 2)
        self.assertEqual(called, [])

    def test_writable_tool_or_config_refused(self):
        import shutil
        tool = os.path.join(self.tmp.name, "tool")
        shutil.copytree(ad.TOOL, tool, ignore=shutil.ignore_patterns(".git", "__pycache__", "tests"))
        os.chmod(os.path.join(tool, "arh", "dispatch.py"), 0o666)            # ほかの利用者が書ける道具
        rep = ad.run_admin(self.c, sysx=self.sys, require_root=False, tool=tool)
        st = next(x for x in rep["stages"] if x["stage"] == "trust")
        self.assertEqual(st["status"], "failed")
        self.assertTrue(any("道具の arh/dispatch.py" in x for x in st["problems"]))
        self.assertFalse(os.path.exists(self.p("/etc/systemd/system/arh-role@.service")))   # unit を置かない
        os.chmod(os.path.join(tool, "arh", "dispatch.py"), 0o644)
        os.chmod(self.p(self.c["deploy"]["config"]), 0o777)                   # 設定の場所が書ける
        rep = ad.run_admin(self.c, sysx=self.sys, require_root=False, tool=tool)
        st = next(x for x in rep["stages"] if x["stage"] == "trust")
        self.assertEqual(st["status"], "failed")

    def test_trust_refuses_symlinks(self):
        import shutil
        tool = os.path.join(self.tmp.name, "tool")
        shutil.copytree(ad.TOOL, tool, ignore=shutil.ignore_patterns(".git", "__pycache__", "tests"))
        outside = os.path.join(self.tmp.name, "outside")
        os.makedirs(outside)
        os.chmod(outside, 0o777)                                           # 書ける場所
        os.symlink(outside, os.path.join(tool, "arh", "extra"))            # 道具の木の中のリンク
        rep = ad.run_admin(self.c, sysx=self.sys, require_root=False, tool=tool)
        st = next(x for x in rep["stages"] if x["stage"] == "trust")
        self.assertTrue(any("リンクがある" in x for x in st["problems"]))
        os.unlink(os.path.join(tool, "arh", "extra"))
        link = os.path.join(self.tmp.name, "tool-link")                    # 道具の場所そのものがリンク
        os.symlink(tool, link)
        rep = ad.run_admin(self.c, sysx=self.sys, require_root=False, tool=link)
        st = next(x for x in rep["stages"] if x["stage"] == "trust")
        self.assertTrue(any("リンク" in x for x in st["problems"]))
        conf = self.p(self.c["deploy"]["config"])                          # 設定の木の中のリンク
        os.symlink(outside, os.path.join(conf, "roles", "a", "extra"))
        rep = ad.run_admin(self.c, sysx=self.sys, require_root=False, tool=tool)
        st = next(x for x in rep["stages"] if x["stage"] == "trust")
        self.assertTrue(any("設定の roles/a/extra：リンク" in x for x in st["problems"]))
        self.assertFalse(os.path.exists(self.p("/etc/systemd/system/arh-role@.service")))

    def py_at(self, d, name="python3"):
        import shutil
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, name)
        shutil.copy2(os.path.realpath(sys.executable), p)
        os.chmod(p, 0o755)
        return p

    def trust(self, python):
        rep = ad.run_admin(self.c, sysx=self.sys, require_root=False, python=python)
        return rep, next(x for x in rep["stages"] if x["stage"] == "trust")

    def test_python_link_chain_is_resolved_to_the_real_path(self):
        # C・E の判定（PR #40 の軽微・Minor 1）：root の場所のリンク → 書ける場所のリンク → 実体
        real = self.py_at(os.path.join(self.tmp.name, "rootpy", "bin"), "python3.13")   # 版の番号のある実体
        os.makedirs(os.path.join(self.tmp.name, "rootpy", "lib", "python3.13"))         # その標準ライブラリ
        w = os.path.join(self.tmp.name, "w")
        os.makedirs(w)
        os.chmod(w, 0o777)
        os.symlink(real, os.path.join(w, "l2"))
        r = os.path.join(self.tmp.name, "r")
        os.makedirs(r)
        os.symlink(os.path.join(w, "l2"), os.path.join(r, "l1"))
        rep, st = self.trust(os.path.join(r, "l1"))
        self.assertEqual(st["status"], "done", st)
        with open(self.p("/etc/systemd/system/arh-role@.service")) as f:
            unit = f.read()
        self.assertIn(f"ExecStart={real} -I", unit)                 # unit には実体（途中を張り替えられても変わらない）
        self.assertNotIn("/l1 ", unit)
        self.assertNotIn("/l2 ", unit)
        with open(self.p("/etc/systemd/system/arh-dispatch.service")) as f:   # 判定の unit も（E の判定 PR #43 の Minor 2）
            self.assertIn(f"ExecStart={real} -I", f.read())

    def test_python_resolved_once(self):
        calls = []
        real = ad.real_python

        def spy(p):
            calls.append(p)
            return real(p)
        with mock.patch.object(ad, "real_python", spy):              # 確かめた物と unit に書く物を同じに（C・E の判定 PR #43）
            self.admin()
        self.assertEqual(len(calls), 1)

    def test_python_file_itself_writable_refused(self):
        real = self.py_at(os.path.join(self.tmp.name, "rb2"))
        os.chmod(real, 0o777)
        rep, st = self.trust(real)
        self.assertEqual(st["status"], "failed")
        self.assertTrue(any(f"解釈系 {real}" in x for x in st["problems"]))

    def test_custom_python_with_writable_site_packages_refused(self):
        prefix = os.path.join(self.tmp.name, "opt-py")
        real = self.py_at(os.path.join(prefix, "bin"), "python3.13")
        site = os.path.join(prefix, "lib", "python3.13", "site-packages")
        os.makedirs(site)
        os.chmod(site, 0o777)                                       # 誰でも .pth を置ける（E の判定 PR #43 の Minor 1）
        rep, st = self.trust(real)
        self.assertEqual(st["status"], "failed")
        self.assertTrue(any("site-packages" in x for x in st["problems"]))
        os.chmod(site, 0o755)
        with open(os.path.join(site, "x.pth"), "w") as f:
            f.write("import os\n")
        os.chmod(os.path.join(site, "x.pth"), 0o666)                # 書ける .pth
        rep, st = self.trust(real)
        self.assertTrue(any("x.pth" in x for x in st["problems"]))

    def test_python_real_path_under_writable_dir_refused(self):
        w = os.path.join(self.tmp.name, "w2")
        real = self.py_at(os.path.join(w, "bin"))
        os.chmod(w, 0o777)                                         # 実体の上の階層が書ける
        link = os.path.join(self.tmp.name, "dirlink")
        os.symlink(os.path.join(w, "bin"), link)                    # ディレクトリのリンクを経る
        rep, st = self.trust(os.path.join(link, "python3"))
        self.assertEqual(st["status"], "failed")
        self.assertTrue(any("解釈系の上の階層" in x for x in st["problems"]))

    def test_venv_python_refused(self):
        v = os.path.join(self.tmp.name, "venv")
        self.py_at(os.path.join(v, "bin"))
        with open(os.path.join(v, "pyvenv.cfg"), "w") as f:
            f.write("home = /usr/bin\n")
        rep, st = self.trust(os.path.join(v, "bin", "python3"))
        self.assertEqual(st["status"], "failed")
        self.assertTrue(any("仮想環境の python" in x for x in st["problems"]))

    def test_python_without_version_refused(self):
        real = self.py_at(os.path.join(self.tmp.name, "nover", "bin"), "python3")   # 版の番号の無い実体
        rep, st = self.trust(real)
        self.assertEqual(st["status"], "failed")
        self.assertTrue(any("版の番号" in x for x in st["problems"]))

    def test_python_stdlib_file_writable_refused(self):
        prefix = os.path.join(self.tmp.name, "py313")
        real = self.py_at(os.path.join(prefix, "bin"), "python3.13")
        lib = os.path.join(prefix, "lib", "python3.13")
        os.makedirs(lib)
        with open(os.path.join(lib, "os.py"), "w") as f:
            f.write("# stdlib\n")
        os.chmod(os.path.join(lib, "os.py"), 0o666)                    # 標準ライブラリのファイルを誰でも書ける
        rep, st = self.trust(real)
        self.assertTrue(any("標準ライブラリの os.py" in x for x in st["problems"]))
        os.chmod(os.path.join(lib, "os.py"), 0o644)
        w = os.path.join(self.tmp.name, "wdir")
        os.makedirs(w)
        os.chmod(w, 0o777)
        with open(os.path.join(w, "sc.py"), "w") as f:
            f.write("")
        os.symlink(os.path.join(w, "sc.py"), os.path.join(lib, "sitecustomize.py"))   # 書ける場所へのリンク
        rep, st = self.trust(real)
        self.assertTrue(any("リンク先の場所が書ける" in x for x in st["problems"]))

    def test_python_lib_parent_zip_and_dir_links_refused(self):
        prefix = os.path.join(self.tmp.name, "py313b")
        real = self.py_at(os.path.join(prefix, "bin"), "python3.13")
        lib = os.path.join(prefix, "lib")
        os.makedirs(os.path.join(lib, "python3.13"))
        os.chmod(lib, 0o777)                                       # <prefix>/lib が書ける（木ごと差し替え）
        rep, st = self.trust(real)
        self.assertTrue(any("標準ライブラリの上の階層" in x for x in st["problems"]))
        os.chmod(lib, 0o755)
        with open(os.path.join(lib, "python313.zip"), "w") as f:
            f.write("")
        os.chmod(os.path.join(lib, "python313.zip"), 0o666)        # 標準ライブラリより前の zip が書ける
        rep, st = self.trust(real)
        self.assertTrue(any("python313.zip" in x for x in st["problems"]))
        os.unlink(os.path.join(lib, "python313.zip"))
        w = os.path.join(self.tmp.name, "wpkg")
        os.makedirs(w)
        os.chmod(w, 0o777)
        os.symlink(w, os.path.join(lib, "python3.13", "json"))     # 標準ライブラリの中のディレクトリへのリンク
        rep, st = self.trust(real)
        self.assertTrue(any("ディレクトリへのリンク" in x for x in st["problems"]))

    def test_python_stdlib_multi_level_links(self):
        # 多段のリンクの途中が書ける場所にあると、確かめた後に張り替えられる（C の軽微・E の Minor 1、PR #46）。
        # 系の python にも多段のリンク（libpython の .so）があるので、多段そのものは拒まず、途中の場所を確かめる
        prefix = os.path.join(self.tmp.name, "py313c")
        real = self.py_at(os.path.join(prefix, "bin"), "python3.13")
        lib = os.path.join(prefix, "lib", "python3.13")
        os.makedirs(lib)
        safe = os.path.join(self.tmp.name, "etcpy")
        os.makedirs(safe)
        with open(os.path.join(safe, "sc.py"), "w") as f:
            f.write("")
        hop = os.path.join(self.tmp.name, "hop")
        os.makedirs(hop)
        os.symlink(os.path.join(safe, "sc.py"), os.path.join(hop, "sc.py"))
        os.symlink(os.path.join(hop, "sc.py"), os.path.join(lib, "sitecustomize.py"))   # lib → hop → safe
        rep, st = self.trust(real)
        self.assertEqual(st["status"], "done", st.get("problems"))     # 途中も root の所有で書けない：通る
        os.chmod(hop, 0o777)                                          # 途中のリンクの場所が書ける
        rep, st = self.trust(real)
        self.assertTrue(any("リンクの途中の場所" in x and hop in x for x in st["problems"]), st["problems"])
        os.chmod(hop, 0o755)
        wp = os.path.join(self.tmp.name, "wparent")                   # 途中の場所は書けないが、その上が書ける
        os.makedirs(os.path.join(wp, "hop2"))
        os.chmod(wp, 0o777)
        os.symlink(os.path.join(safe, "sc.py"), os.path.join(wp, "hop2", "sc.py"))
        os.unlink(os.path.join(lib, "sitecustomize.py"))
        os.symlink(os.path.join(wp, "hop2", "sc.py"), os.path.join(lib, "sitecustomize.py"))
        rep, st = self.trust(real)
        self.assertTrue(any("リンクの途中の場所" in x and "hop2" in x for x in st["problems"]), st["problems"])
        dl = os.path.join(self.tmp.name, "dirlink")
        os.symlink(safe, dl)                                          # 途中のディレクトリのリンク
        wd = os.path.join(self.tmp.name, "wd")
        os.makedirs(wd)
        os.chmod(wd, 0o777)
        os.symlink(dl, os.path.join(wd, "d"))                         # 書ける場所に置いたディレクトリのリンクを経る
        os.unlink(os.path.join(lib, "sitecustomize.py"))
        os.symlink(os.path.join(wd, "d", "sc.py"), os.path.join(lib, "sitecustomize.py"))
        rep, st = self.trust(real)
        self.assertTrue(any("リンクの途中の場所" in x and wd in x for x in st["problems"]), st["problems"])
        os.unlink(os.path.join(lib, "sitecustomize.py"))
        os.symlink("loop-a", os.path.join(lib, "loop-b"))             # 解けないリンク（輪）
        os.symlink("loop-b", os.path.join(lib, "loop-a"))
        rep, st = self.trust(real)
        self.assertEqual(st["status"], "failed")

    def test_link_dirs_lists_every_hop(self):
        a = os.path.join(self.tmp.name, "la")
        b = os.path.join(self.tmp.name, "lb")
        os.makedirs(a)
        os.makedirs(b)
        with open(os.path.join(b, "f"), "w") as f:
            f.write("")
        os.symlink("../lb/f", os.path.join(a, "g"))                   # 相対のリンク
        os.symlink(os.path.join(a, "g"), os.path.join(self.tmp.name, "top"))
        real_tmp = os.path.realpath(self.tmp.name)
        self.assertEqual(ad._link_dirs(os.path.join(real_tmp, "top")), [real_tmp, os.path.join(real_tmp, "la")])
        self.assertIsNone(ad._link_dirs(os.path.join(real_tmp, "missing")))
        self.assertEqual(ad._link_dirs("/usr/lib/python3.13" if os.path.isdir("/usr/lib/python3.13") else "/"), [])

    def test_writable_parent_of_deploy_root_refused(self):
        self.admin()
        parent = self.p(os.path.dirname(self.c["deploy"]["root"]))
        os.chmod(parent, 0o777)
        rep = self.admin()
        st = next(s for s in rep["stages"] if s["stage"] == "ownership")
        self.assertEqual(st["status"], "failed")

    def test_uid0_alias_refused(self):
        self.sys.users["arh-b"] = User("arh-b", 0)
        self.sys.groups["arh-b"] = {"arh-b"}
        rep = self.admin()
        self.assertFalse(rep["ok"])
        self.assertIn("uid が 0", rep["stages"][0]["problems"][0])

    def test_unit_files_modes_do_not_depend_on_umask(self):
        old = os.umask(0o077)
        try:
            self.admin()
        finally:
            os.umask(old)
        f = self.p("/etc/systemd/system/arh-role@a.service.d/10-arh.conf")
        self.assertEqual(stat.S_IMODE(os.stat(f).st_mode), 0o644)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(f)).st_mode), 0o755)
        os.chmod(f, 0o600)                                                   # 内容が同じでも権限が違えば直す
        rep = self.admin()
        self.assertIn("/etc/systemd/system/arh-role@a.service.d/10-arh.conf を置く",
                      [a for x in rep["stages"] for a in x["actions"]])
        self.assertEqual(stat.S_IMODE(os.stat(f).st_mode), 0o644)
    def test_scheduling_units_polkit_and_timer_not_enabled_by_default(self):
        rep = self.admin()
        self.assertTrue(rep["ok"], rep)
        with open(self.p("/etc/systemd/system/arh-dispatch.service")) as f:
            svc = f.read()
        self.assertIn("User=arh-orch", svc)
        self.assertIn("--launcher systemd", svc)
        self.assertNotIn("--no-lease", svc)                               # 明示が無ければ渡さない
        with open(self.p("/etc/systemd/system/arh-dispatch.timer")) as f:
            self.assertIn(f"OnUnitInactiveSec={self.c['dispatch']['interval']}", f.read())
        with open(self.p("/etc/polkit-1/rules.d/50-arh.rules")) as f:
            rule = f.read()
        self.assertIn('subject.user == "arh-orch"', rule)
        self.assertIn('verb == "start"', rule)
        self.assertIn("/^arh-role@[a-z0-9][a-z0-9-]*\\.service$/", rule)
        self.assertFalse(any(c[:2] == ["systemctl", "enable"] for c in self.sys.calls))   # timer は有効にしない
        self.sys.calls.clear()
        rep = ad.run_admin(self.c, sysx=self.sys, require_root=False, enable_timer=True, no_lease=True)
        self.assertIn(["systemctl", "enable", "--now", "arh-dispatch.timer"], self.sys.calls)
        with open(self.p("/etc/systemd/system/arh-dispatch.service")) as f:
            self.assertIn("--no-lease", f.read())
        self.assertEqual(sum(c == ["systemctl", "daemon-reload"] for c in self.sys.calls), 1)

    def test_timer_state_reported_and_disable(self):
        def run(argv, **k):
            r = self.sys.fake_run(argv, **k)
            if argv[:2] == ["systemctl", "is-enabled"]:
                return subprocess.CompletedProcess(argv, 0, "enabled\n", "")
            return r
        self.sys.run = run
        rep = self.admin()                                                 # 前に有効にした timer：そのまま・状態を出す
        st = next(x for x in rep["stages"] if x["stage"] == "scheduling")
        self.assertEqual(st["timer"], "enabled")
        self.assertFalse(any(c[:2] == ["systemctl", "disable"] for c in self.sys.calls))
        rep = ad.run_admin(self.c, sysx=self.sys, require_root=False, disable_timer=True)
        self.assertIn(["systemctl", "disable", "--now", "arh-dispatch.timer"], self.sys.calls)
        rep = ad.run_admin(self.c, sysx=self.sys, require_root=False, disable_timer=True, enable_timer=True)
        self.assertFalse(rep["ok"])

    def test_dispatch_unit_args_load_config(self):
        from arh import config as cfgmod
        self.admin()
        with open(self.p("/etc/systemd/system/arh-dispatch.service")) as f:
            line = next(ln for ln in f.read().splitlines() if ln.startswith("ExecStart="))
        args = line.split("bin/arh", 1)[1].split()
        prof, local = args[args.index("--profile") + 1], args[args.index("--local") + 1]
        self.assertTrue(os.path.isfile(self.p(local)))                     # 判定の unit の local.toml がある（#41 の C の重要）
        self.assertTrue(cfgmod.load(self.p(prof), self.p(local)))

    def test_cli_dry_run_through_all_stages_without_runner(self):
        # 出荷の形（run を渡さない）で CLI から全ての段を通す（C・E の判定 PR #41）。網があるので、命令を動かせば失敗する
        import io
        from contextlib import redirect_stdout
        from arh import __main__ as m
        out = io.StringIO()
        with redirect_stdout(out):
            rc = m.main(["deploy-admin", "--profile", PROFILE, "--root", self.root, "--dry-run"])
        import json as _json
        rep = _json.loads(out.getvalue())
        self.assertEqual(rc, 0, rep)
        self.assertEqual([x["stage"] for x in rep["stages"]], ["os-users", "ownership", "trust", "units", "scheduling"])
        self.assertTrue(rep["stages"][-1]["timer"].startswith("unknown（代わりの根"))   # 本物の計算機に聞かない

    def test_default_runner_apply_uses_call(self):
        calls = []

        def rec(argv, **k):
            calls.append(argv)
            if argv[:2] == ["useradd", "-m"] or argv[0] == "useradd":
                self.sys.users[argv[-1]] = User(argv[-1], 61500 + len(self.sys.users))
                self.sys.groups[argv[-1]] = {argv[-1]}
            return subprocess.CompletedProcess(argv, 0, "disabled\n" if argv[:2] == ["systemctl", "is-enabled"] else "", "")
        self.sys.run = None                                               # 命令を渡さない（呼ぶときに引く）
        with mock.patch.object(ad.subprocess, "run", rec):                # 網の代わりに記録だけの偽物
            rep = ad.run_admin(self.c, sysx=self.sys, require_root=False)
        self.assertTrue(rep["ok"], rep)
        self.assertEqual(rep["stages"][-1]["timer"], "disabled")
        self.assertIn(["systemctl", "is-enabled", "arh-dispatch.timer"], calls)

    def test_polkit_rule_full_text_is_fixed(self):
        # この環境に JavaScript の実行系が無いので、規則の全文を固定する（末尾に「ほかは許す」を足すような変更を拒む）
        with open(os.path.join(ad.UNITS, "50-arh.rules"), encoding="utf-8") as f:
            body = [ln.strip() for ln in f.read().splitlines() if ln.strip() and not ln.strip().startswith("//")]
        self.assertEqual(body, [
            "polkit.addRule(function(action, subject) {",
            'if (action.id == "org.freedesktop.systemd1.manage-units" && subject.user == "arh-orch") {',
            'var unit = action.lookup("unit");',
            'var verb = action.lookup("verb");',
            'if (verb == "start" && unit && /^arh-role@[a-z0-9][a-z0-9-]*\\.service$/.test(unit)) {',
            "return polkit.Result.YES;",
            "}", "}", "});"])

    def test_polkit_rule_regex_allows_only_role_units(self):
        import re
        with open(os.path.join(ad.UNITS, "50-arh.rules")) as f:
            pat = re.search(r"/(\^arh-role@.*\$)/", f.read()).group(1)
        rx = re.compile(pat)
        for ok in ("arh-role@a.service", "arh-role@f.service"):
            self.assertTrue(rx.match(ok), ok)
        for bad in ("arh-dispatch.service", "ssh.service", "arh-role@a.service;x", "arh-role@.service",
                    "arh-role@A.service", "arh-role@a.service.d"):
            self.assertFalse(rx.match(bad), bad)

    def test_non_root_apply_refused(self):
        with mock.patch.object(ad.os, "geteuid", return_value=1000):
            with self.assertRaises(ad.AdminError):
                ad.run_admin(self.c, sysx=self.sys)
            rep = ad.run_admin(self.c, dry_run=True, sysx=self.sys)       # dry-run は誰でも
            self.assertTrue(rep["ok"])


if __name__ == "__main__":
    unittest.main()
