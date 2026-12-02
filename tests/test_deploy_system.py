"""arh deploy --system（本物の計算機への展開、#37・R-DEP-10）の試験。**既定が偽物**：試験の全体で、展開の書き込み
（ディレクトリ・ファイル・印）が一時の場所の外に向かえば失敗にする。本物の / には書かない。
1 つの入口（展開 → 管理者の段 → 動作の確認）の管理者の段も、試験の全体で「呼ばれたら失敗」に差し替え、
試験は記録するだけの偽物の管理者の段を渡す（本物の useradd・systemctl に届かない）。"""

from __future__ import annotations

import json
import os
import stat
import tempfile
import time
import unittest
from unittest import mock

from arh import admin as ad
from arh import deploy as dp

HERE = os.path.dirname(os.path.abspath(__file__))
PROFILE = os.path.join(HERE, "..", "profiles", "basilisk-cupy", "project.toml")
TMP = os.path.realpath(tempfile.gettempdir())
REAL_STOP_TIMER = dp._stop_timer      # 網の前の本物（配線の試験だけが、admin.stop_timer を差し替えて呼ぶ）
_nets = []


def _inside(p: str) -> bool:
    rp = os.path.realpath(os.path.dirname(p) if not os.path.exists(p) else p)
    return rp == TMP or rp.startswith(TMP + os.sep)


def setUpModule():
    real = {"_create": dp._create, "_mkdirs": dp._mkdirs, "_touch": dp._touch}

    def guard(name):
        def f(x):
            path = x.path if hasattr(x, "path") else x
            if not _inside(path):
                raise AssertionError(f"一時の場所の外に書こうとした：{name}")
            return real[name](x)
        f.net = True
        return f
    for name in real:
        n = mock.patch.object(dp, name, guard(name))
        n.start()
        _nets.append(n)

    def no_admin(*a, **k):
        raise AssertionError("本物の管理者の段に届いた（試験は偽物を渡す）")
    no_admin.net = True

    def no_run(*a, **k):
        raise AssertionError("管理者の段の本物の命令に届いた")
    no_run.net = True
    def no_run_admin(*a, **k):
        raise AssertionError("本物の管理者の段（arh.admin.run_admin）に届いた")
    no_run_admin.net = True
    # 試験の全体の網（F の条件、PR #63）：本物の管理者の段の入口・本体・命令のどれに届いても失敗
    def no_stop(*a, **k):
        raise AssertionError("本物の timer の停止（deploy._stop_timer）に届いた")
    no_stop.net = True

    def no_def(*a, **k):
        raise AssertionError("本物の動作の確認の (d)(e)(f) に届いた（試験は偽物を渡す）")
    no_def.net = True
    def no_repos(*a, **k):
        raise AssertionError("本物の repositories・dependencies の段（git・pip）に届いた")
    no_repos.net = True
    for target, attr, fn in ((dp, "_run_admin", no_admin), (ad.subprocess, "run", no_run), (ad, "run_admin", no_run_admin),
                             (dp, "_stop_timer", no_stop), (dp, "_run_def", no_def), (dp, "_run_repos", no_repos)):
        n = mock.patch.object(target, attr, fn)
        n.start()
        _nets.append(n)


def tearDownModule():
    for n in _nets:
        n.stop()


class NetTests(unittest.TestCase):
    def test_net_is_in_place_and_refuses_outside(self):
        for name in ("_create", "_mkdirs", "_touch"):
            self.assertTrue(getattr(getattr(dp, name), "net", False), name)
        # 網が壊れていても何も作れない場所で確かめる（procfs には root でも作れない。E の判定 PR #44 の Minor 1）
        target = "/proc/arh-should-not-exist-xyz"
        with self.assertRaises(AssertionError):        # 網が止めたときだけ合格（網が壊れれば OSError で失敗する。E の判定 PR #46）
            dp._mkdirs(target)
        self.assertFalse(os.path.exists(target))
        self.assertTrue(getattr(dp._run_admin, "net", False))          # 管理者の段の網
        with self.assertRaises(AssertionError):
            dp._run_admin({}, False, "/")
        self.assertTrue(getattr(ad.subprocess.run, "net", False))
        self.assertTrue(getattr(ad.run_admin, "net", False))
        from arh import __main__ as m
        with self.assertRaises(AssertionError):                         # CLI の deploy-admin も本体に届かない
            m.main(["deploy-admin", "--profile", PROFILE, "--dry-run"])


class FakeStop:
    """記録するだけの timer の停止。"""

    def __init__(self, ok=True):
        self.calls, self.ok = [], ok

    def __call__(self, root):
        self.calls.append(root)
        return {"ok": self.ok, "state": "disabled" if self.ok else "enabled", "active": "inactive",
                "detail": "止めた" if self.ok else "止められたと確かめられない"}


class FakeRepos:
    """記録するだけの repositories・dependencies の段。"""

    def __init__(self, fail=None, partial=False):
        self.calls, self.fail, self.partial = [], fail, partial

    def __call__(self, cfg, root, dry, locks):
        self.calls.append((dry, locks))
        out = []
        for st in ("repositories", "dependencies"):
            failed = self.fail == st
            part = self.partial and st == "dependencies" and not dry
            out.append({"stage": st, "status": "failed" if failed else ("planned" if dry else "partial" if part else "done"),
                        "actions": ["x"], "same": 0, "not_installed": ["a：一覧が無い"] if part else [],
                        "problems": ["偽の失敗"] if failed else []})
            if failed:
                break
        return out


class FakeDef:
    """記録するだけの (d)(e)(f)。"""

    def __init__(self, result="NOT RUN"):
        self.calls, self.result = [], result

    def __call__(self, cfg, config_dir, locks_dir=None):
        self.calls.append(config_dir)
        self.locks = locks_dir
        return {k: (self.result, "偽物") for k in ("d-models", "e-research-tests", "f-reproduction", "g-permissions")}


class FakeAdmin:
    """記録するだけの管理者の段。ok を変えて失敗も作る。"""

    def __init__(self, ok=True, timer="disabled", active_after_enable="active", enabled_after_enable="enabled"):
        self.calls, self.ok, self.timer = [], ok, timer
        self.active_after_enable, self.enabled_after_enable = active_after_enable, enabled_after_enable

    def __call__(self, cfg, dry_run, system_root, **kw):
        self.calls.append({"dry_run": dry_run, "root": system_root, **kw})
        st = [{"stage": n, "status": "planned" if dry_run else "done", "actions": ["x"], "ok": 1, "problems": []}
              for n in ("os-users", "ownership", "trust", "units", "scheduling")]
        st[-1]["timer"] = self.enabled_after_enable if kw.get("enable_timer") else self.timer
        st[-1]["timer_active"] = self.active_after_enable if kw.get("enable_timer") else "inactive"
        if not self.ok:
            st = st[:2]
            st[-1].update(status="failed", problems=["所有の誤り"])
        return {"dry_run": dry_run, "stages": st, "ok": self.ok}

class SystemBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "root")                # 本物の / の代わり
        os.makedirs(os.path.join(self.root, "etc"))
        os.chmod(os.path.join(self.root, "etc"), 0o700)                # 既にある系のディレクトリ（扱わない）
        self.home = os.path.join(self.tmp.name, "claude-home")
        os.makedirs(os.path.join(self.home, "sessions"))

    def run_system(self, apply=False, homes=(), **kw):
        kw.setdefault("admin_fn", FakeAdmin())
        kw.setdefault("timer_stop_fn", FakeStop())
        kw.setdefault("verify_fn", FakeDef())
        kw.setdefault("repos_fn", FakeRepos())
        kw.setdefault("run_doctor", False)
        return dp.deploy(PROFILE, None, None, claude_home=self.home, system=True, apply=apply,
                         system_root=self.root, homes_fn=lambda: list(homes), **kw)

    def files(self):
        return sorted(os.path.relpath(os.path.join(d, n), self.root) for d, ds, fs in os.walk(self.root) for n in ds + fs)



class SystemDeployTests(SystemBase):
    def test_default_is_dry_run_and_writes_nothing(self):
        before = self.files()
        rep = self.run_system()
        self.assertTrue(rep["dry_run"])
        self.assertEqual(self.files(), before)
        self.assertEqual(rep["prefix"], "<SYSTEM>")

    def test_apply_writes_layout_without_role_homes(self):
        rep = self.run_system(apply=True)
        self.assertFalse(rep["dry_run"])
        fs = self.files()
        self.assertIn("var/lib/arh/basilisk-cupy/locks/gpu", fs)
        self.assertIn("etc/arh/basilisk-cupy/local.toml", fs)
        self.assertFalse([f for f in fs if f.startswith("home")])       # 役割のホームは os-users の段が作る
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.root, "etc")).st_mode), 0o700)   # 系の物は触らない
        rep = self.run_system(apply=True)                               # 2 回目は同じ
        self.assertTrue(all(s["ok"] for s in rep["steps"]))

    def test_plans_touching_homes_claude_home_or_live_work_are_refused(self):
        for homes in (["/var/lib/arh"], ["/etc"], ["/srv/arh/basilisk-cupy/a"],
                      ["/var/lib/arh/basilisk-cupy/a/out/deeper"]):        # 含む・その中・同じ・計画の物の中にある
            with self.subTest(homes=homes):
                with self.assertRaises(dp.DeployError) as cm:
                    self.run_system(apply=True, homes=homes)
                self.assertTrue(any("利用者のホーム" in p for p in cm.exception.problems))
        self.assertEqual(self.files(), ["etc"])                          # 何も書かない
        with self.assertRaises(dp.DeployError):                          # ~/.claude に触れる
            dp.deploy(PROFILE, None, None, claude_home="/etc/arh", run_doctor=False, system=True, apply=True,
                      system_root=self.root, homes_fn=lambda: [], admin_fn=FakeAdmin(), timer_stop_fn=FakeStop())
        with open(os.path.join(self.home, "sessions", "1.json"), "w") as f:   # 生きている作業の場所に触れる
            json.dump({"pid": os.getpid(), "sessionId": "x", "cwd": "/srv/arh", "status": "idle"}, f)
        with self.assertRaises(dp.DeployError) as cm:
            self.run_system(apply=True)
        self.assertTrue(any("生きているセッション" in p for p in cm.exception.problems))
        self.assertEqual(self.files(), ["etc"])

    def test_home_symlink_into_target_and_missing_claude_home(self):
        link = os.path.join(self.tmp.name, "home-link")                  # ホームが展開先へのリンク
        os.symlink("/var/lib/arh", link)
        with self.assertRaises(dp.DeployError) as cm:
            self.run_system(apply=True, homes=[link])
        self.assertTrue(any("リンクの先" in p for p in cm.exception.problems))
        with self.assertRaises(dp.DeployError) as cm:                    # ~/.claude が無い
            dp.deploy(PROFILE, None, None, claude_home=os.path.join(self.tmp.name, "no-claude"), run_doctor=False,
                      system=True, apply=True, system_root=self.root, homes_fn=lambda: [], admin_fn=FakeAdmin(), timer_stop_fn=FakeStop())
        self.assertTrue(any("~/.claude が無い" in p for p in cm.exception.problems))
        self.assertEqual(self.files(), ["etc"])

    def test_apply_to_real_root_requires_root(self):
        with mock.patch.object(dp.os, "geteuid", return_value=1000):
            with self.assertRaises(dp.DeployError):
                dp.deploy(PROFILE, None, None, run_doctor=False, system=True, apply=True)   # 本物の / でも書く前に止まる

    def test_cli_requires_one_mode_and_apply_only_with_system(self):
        from arh import __main__ as m
        self.assertEqual(m.main(["deploy", "--profile", PROFILE]), 2)
        self.assertEqual(m.main(["deploy", "--profile", PROFILE, "--prefix", self.root, "--system"]), 2)
        self.assertEqual(m.main(["deploy", "--profile", PROFILE, "--prefix", self.root, "--apply"]), 2)
        for extra in (["--enable-timer"], ["--disable-timer"], ["--no-lease"], ["--python", "/usr/bin/python3.13"],
                      ["--runtime-max", "2h"]):                          # 管理者の段への引数は --system だけ
            self.assertEqual(m.main(["deploy", "--profile", PROFILE, "--prefix", self.root, *extra]), 2, extra)
        self.assertEqual(m.main(["deploy", "--profile", PROFILE, "--system", "--enable-timer", "--disable-timer"]), 2)


class SingleEntryTests(SystemBase):
    """1 つの入口（R-DEP-10、F の判断 PR #55）：展開 → 管理者の段 → 動作の確認 → 開始の条件。"""

    def test_apply_runs_admin_once_after_layout_and_passes_arguments(self):
        fa = FakeAdmin()
        kw = {"python": "/usr/bin/python3", "runtime_max": "2h", "no_lease": True, "disable_timer": False}
        rep = self.run_system(apply=True, admin_fn=fa, admin_kw=kw)
        self.assertEqual([c["dry_run"] for c in fa.calls], [False, True])   # 当てる 1 回と、(c) の書かない確かめ（#128）
        c = fa.calls[0]
        self.assertEqual((c["dry_run"], c["root"], c["enable_timer"]), (False, self.root, False))
        self.assertEqual({k: c[k] for k in kw}, kw)
        self.assertIn("var/lib/arh/basilisk-cupy/locks/gpu", self.files())   # 展開は管理者の段より前に済んだ
        st = {x["stage"]: x for x in rep["stages"]}
        self.assertEqual((st["os-users"]["status"], st["scheduling"]["status"]), ("done", "done"))
        self.assertEqual(rep["admin"]["ok"], True)
        self.assertIn("verification", rep)                              # 動作の確認は管理者の段の後
        self.assertFalse(rep["ready_to_start"])

    def test_layout_failure_does_not_run_admin(self):
        fa = FakeAdmin()
        with self.assertRaises(dp.DeployError):
            self.run_system(apply=True, homes=["/etc"], admin_fn=fa)     # 展開の前の検査で止まる
        self.assertEqual(fa.calls, [])
        os.makedirs(os.path.join(self.root, "var", "lib", "arh", "basilisk-cupy"))
        with open(os.path.join(self.root, "var", "lib", "arh", "basilisk-cupy", "locks"), "w") as f:
            f.write("not a dir")                                         # 計画の物と衝突する
        with self.assertRaises(dp.DeployError):
            self.run_system(apply=True, admin_fn=fa)
        self.assertEqual(fa.calls, [])

    def test_admin_failure_stops_before_verification(self):
        fa = FakeAdmin(ok=False)
        with self.assertRaises(dp.DeployError) as cm:
            self.run_system(apply=True, admin_fn=fa)
        self.assertEqual(cm.exception.step, "admin")
        # 途中まで進んだ段（済んだ os-users の操作）が報告に残る（C の判定 PR #59 の軽微 1）
        part = cm.exception.report["admin"]["stages"]
        self.assertEqual([(x["stage"], x["status"]) for x in part], [("os-users", "done"), ("ownership", "failed")])
        self.assertTrue(any("ownership：所有の誤り" in p for p in cm.exception.problems))
        self.assertEqual(len(fa.calls), 1)

    def test_dry_run_on_fresh_host_skips_admin_and_writes_nothing(self):
        fa = FakeAdmin()
        before = self.files()
        rep = self.run_system(admin_fn=fa)
        self.assertEqual(fa.calls, [])                                   # 展開がまだ無い：管理者の段は計画しない
        self.assertEqual(self.files(), before)
        st = {x["stage"]: x for x in rep["stages"]}
        self.assertEqual(st["os-users"]["status"], "skipped")
        self.assertIn("展開の後に計画する", st["os-users"]["detail"])

    def test_dry_run_after_layout_plans_admin_in_dry_run(self):
        self.run_system(apply=True)
        fa = FakeAdmin()
        before = self.files()
        rep = self.run_system(admin_fn=fa)
        self.assertEqual([c["dry_run"] for c in fa.calls], [True])
        self.assertEqual(self.files(), before)
        self.assertEqual({x["stage"]: x for x in rep["stages"]}["os-users"]["status"], "skipped")

    def test_enable_timer_only_when_ready(self):
        fa = FakeAdmin()
        rep = self.run_system(apply=True, admin_fn=fa, enable_timer=True)
        self.assertEqual([(c["dry_run"], c["enable_timer"]) for c in fa.calls], [(False, False), (True, False)])  # 有効にしない
        self.assertFalse(rep["timer_enabled"])
        self.assertIn("R-DEP-6", rep["timer_refused"])
        real_finish = dp._finish

        def ready(*a, **k):
            r = real_finish(*a, **k)
            r["ready_to_start"] = True
            return r
        fa = FakeAdmin()
        with mock.patch.object(dp, "_finish", ready):
            rep = self.run_system(apply=True, admin_fn=fa, enable_timer=True)
        self.assertEqual([(c["dry_run"], c["enable_timer"]) for c in fa.calls],
                         [(False, False), (True, False), (False, True)])   # 確認の後に、明示のときだけ（中は (c) の dry-run）
        self.assertTrue(rep["timer_enabled"])
        fa = FakeAdmin()
        with mock.patch.object(dp, "_finish", ready):
            self.run_system(apply=True, admin_fn=fa)                          # 明示が無ければ有効にしない
        self.assertEqual([c["enable_timer"] for c in fa.calls], [False, False])

    def _ready(self):
        real_finish = dp._finish

        def ready(*a, **k):
            r = real_finish(*a, **k)
            r["ready_to_start"] = True
            return r
        return mock.patch.object(dp, "_finish", ready)

    def test_start_stage_done_only_after_enabled_and_active(self):
        # 開始の段（#128）：有効にした後に読み直した timer が enabled・active のときだけ DONE、研究を開始した
        fs = FakeStop()
        with self._ready():
            rep = self.run_system(apply=True, admin_fn=FakeAdmin(), enable_timer=True, timer_stop_fn=fs)
        start = {x["stage"]: x for x in rep["stages"]}["start"]
        self.assertEqual(start["status"], "done")
        self.assertTrue(rep["research_started"])
        self.assertEqual((rep["timer_state"], rep["timer_active"]), ("enabled", "active"))
        self.assertEqual(fs.calls, [self.root])                               # 始める前だけ止めた

    def test_start_stage_fails_and_timer_is_stopped_when_not_active(self):
        for kw in ({"active_after_enable": "inactive"}, {"active_after_enable": None},
                   {"enabled_after_enable": "disabled"}, {"enabled_after_enable": "unknown"},
                   {"enabled_after_enable": "masked"}, {"enabled_after_enable": "static"}):   # E の PR #131 の軽微 1
            with self.subTest(**kw):
                fs = FakeStop()
                with self._ready(), self.assertRaises(dp.DeployError) as cm:
                    self.run_system(apply=True, admin_fn=FakeAdmin(**kw), enable_timer=True, timer_stop_fn=fs)
                self.assertEqual(cm.exception.step, "start")
                self.assertEqual(fs.calls, [self.root, self.root])                # 失敗の道で止めた（包み）
                start = {x["stage"]: x for x in cm.exception.report["stages"]}["start"]
                self.assertEqual(start["status"], "failed")
                self.assertFalse(cm.exception.report.get("research_started"))

    def test_start_stage_skipped_without_flag_or_when_not_ready(self):
        with self._ready():
            rep = self.run_system(apply=True, admin_fn=FakeAdmin(), timer_stop_fn=FakeStop())
        start = {x["stage"]: x for x in rep["stages"]}["start"]
        self.assertEqual(start["status"], "skipped")                       # 明示が無い：開始しない（文言は _finish の試験）
        self.assertFalse(rep["research_started"])
        rep = self.run_system(apply=True, admin_fn=FakeAdmin(), enable_timer=True, timer_stop_fn=FakeStop())
        start = {x["stage"]: x for x in rep["stages"]}["start"]
        self.assertEqual(start["status"], "skipped")
        self.assertIn("R-DEP-6", start["detail"])
        self.assertFalse(rep["research_started"])
        self.assertNotIn("start", rep["not_implemented"])

    def test_finish_ready_when_all_pass_and_no_unimplemented_stage(self):
        # 開始の段より前の全ての段が済み、動作の確認が全て PASS なら、開始の条件を満たす（今まで常に偽だった：C の #128）
        stages = [{"stage": k, "title": t, "status": "done" if k != "start" else "not-implemented", "detail": ""}
                  for k, t in dp.STAGES]
        allpass = [{"item": k, "title": t, "result": "PASS", "detail": ""} for k, t in dp.VERIFY_ITEMS]
        with mock.patch.object(dp, "verify_items", lambda *a, **k: allpass):
            rep = dp._finish({"stages": stages}, {}, None)
        self.assertTrue(rep["ready_to_start"])
        self.assertEqual(rep["not_implemented"], [])
        self.assertEqual({x["stage"]: x for x in rep["stages"]}["start"]["status"], "skipped")
        self.assertIn("U-T", {x["stage"]: x for x in rep["stages"]}["start"]["detail"])   # 明示が無ければ開始しない
        for bad in ("not-implemented", "partial"):
            with self.subTest(bad=bad):
                st = [dict(x) for x in stages]
                st[1]["status"] = bad
                with mock.patch.object(dp, "verify_items", lambda *a, **k: allpass):
                    self.assertFalse(dp._finish({"stages": st}, {}, None)["ready_to_start"])
        one_fail = [dict(x) for x in allpass]
        one_fail[0]["result"] = "NOT RUN"
        with mock.patch.object(dp, "verify_items", lambda *a, **k: one_fail):
            self.assertFalse(dp._finish({"stages": [dict(x) for x in stages]}, {}, None)["ready_to_start"])
        with mock.patch.object(dp, "verify_items", lambda *a, **k: allpass):
            self.assertFalse(dp._finish({"stages": [dict(x) for x in stages]}, {}, None, dry_run=True)["ready_to_start"])

    def test_default_admin_is_the_real_one_and_the_net_stops_it(self):
        # 既定（admin_fn なし）は本物の管理者の段を呼ぶ：試験では網が止める（本物の命令に届かない）
        with self.assertRaises(AssertionError) as cm:
            dp.deploy(PROFILE, None, None, claude_home=self.home, run_doctor=False, system=True, apply=True,
                      system_root=self.root, homes_fn=lambda: [], timer_stop_fn=FakeStop(), verify_fn=FakeDef())
        self.assertIn("本物の管理者の段", str(cm.exception))
        with self.assertRaises(AssertionError) as cm:                     # (d)(e)(f) の既定も本物（網が止める）
            dp.deploy(PROFILE, None, None, claude_home=self.home, run_doctor=False, system=True, apply=True,
                      system_root=self.root, homes_fn=lambda: [], admin_fn=FakeAdmin(), timer_stop_fn=FakeStop(),
                      repos_fn=FakeRepos())
        self.assertIn("動作の確認の (d)(e)(f)", str(cm.exception))
        with self.assertRaises(AssertionError) as cm:                     # repositories・dependencies の既定も本物
            dp.deploy(PROFILE, None, None, claude_home=self.home, run_doctor=False, system=True, apply=True,
                      system_root=self.root, homes_fn=lambda: [], admin_fn=FakeAdmin(), verify_fn=FakeDef(),
                      timer_stop_fn=FakeStop())
        self.assertIn("repositories・dependencies", str(cm.exception))

    def test_repos_run_after_admin_before_def_and_failure_stops(self):
        fr = FakeRepos()
        self.run_system(repos_fn=fr)                                    # 新しいホストの dry-run は呼ばない
        self.assertEqual(fr.calls, [])
        order = []
        fa, fr, fd = FakeAdmin(), FakeRepos(), FakeDef()
        rep = self.run_system(apply=True, admin_fn=lambda *a, **k: (order.append("admin"), fa(*a, **k))[1],
                              repos_fn=lambda *a: (order.append("repos"), fr(*a))[1],
                              verify_fn=lambda *a: (order.append("def"), fd(*a))[1])
        self.assertEqual(order, ["admin", "repos", "def", "admin"])
        self.assertEqual(fr.calls, [(False, os.path.join(self.root, "var/lib/arh/basilisk-cupy/locks"))])
        st = {x["stage"]: x["status"] for x in rep["stages"]}
        self.assertEqual((st["repositories"], st["dependencies"]), ("done", "done"))
        for which in ("repositories", "dependencies"):
            fd = FakeDef()
            with self.assertRaises(dp.DeployError) as cm:
                self.run_system(apply=True, repos_fn=FakeRepos(fail=which), verify_fn=fd)
            self.assertEqual(cm.exception.step, which)
            self.assertEqual(fd.calls, [])                              # 失敗したら確認に進まない
        fr = FakeRepos()
        with self.assertRaises(dp.DeployError):                         # 管理者の段が失敗したら呼ばない
            self.run_system(apply=True, admin_fn=FakeAdmin(ok=False), repos_fn=fr)
        self.assertEqual(fr.calls, [])
        fr = FakeRepos()
        self.run_system(repos_fn=fr)                                    # 展開の後の dry-run は dry で呼ぶ
        self.assertEqual([c[0] for c in fr.calls], [True])

    def test_not_installed_runtime_blocks_ready_to_start(self):
        # 導入しなかった runtime があれば、確認が全て PASS でも開始の条件を満たさない（E の判定 PR #75 の Major 1）
        real_finish = dp._finish

        def all_pass(report, cfg, checks, dry_run=False, live=None, live_why=""):
            r = real_finish(report, cfg, checks, dry_run=dry_run, live=live, live_why=live_why)
            for st in r["stages"]:                                    # 開始の段なども実装済みとみなす
                if st["status"] == dp.NOT_IMPL:
                    st["status"] = dp.DONE
            r["not_implemented"] = []
            r["partial"] = [x["stage"] for x in r["stages"] if x["status"] == dp.PARTIAL]
            r["ready_to_start"] = not r["partial"]
            return r
        with mock.patch.object(dp, "_finish", all_pass):
            rep = self.run_system(apply=True, repos_fn=FakeRepos(partial=True))
        self.assertEqual(rep["partial"], ["dependencies"])
        self.assertFalse(rep["ready_to_start"])
        rep2 = self.run_system(apply=True, repos_fn=FakeRepos(partial=True))
        self.assertIn("dependencies", rep2["partial"])               # 本物の _finish でも数える
        self.assertEqual({x["stage"]: x["status"] for x in rep2["stages"]}["dependencies"], "partial")

    def test_finish_counts_partial_stages_against_ready(self):
        # _finish の規則そのもの：全ての段が済み・確認が全て PASS でも、partial の段があれば開始しない
        allpass = [{"item": k, "title": t, "result": dp.PASS_V, "detail": ""} for k, t in dp.VERIFY_ITEMS]
        for partial, want in ((True, False), (False, True)):
            report = {"stages": [{"stage": k, "title": t, "status": dp.DONE, "detail": ""} for k, t in dp.STAGES]}
            if partial:
                next(x for x in report["stages"] if x["stage"] == "dependencies")["status"] = dp.PARTIAL
            with mock.patch.object(dp, "verify_items", lambda *a, **k: allpass):
                out = dp._finish(report, {}, None)
            self.assertEqual(out["ready_to_start"], want, partial)

    def test_def_runs_once_after_admin_only_on_apply(self):
        order = []
        fa, fd = FakeAdmin(), FakeDef("PASS")
        rep = self.run_system(apply=True, admin_fn=lambda *a, **k: (order.append("admin"), fa(*a, **k))[1],
                              verify_fn=lambda *a: (order.append("def"), fd(*a))[1])
        self.assertEqual(fd.locks, os.path.join(self.root, "var/lib/arh/basilisk-cupy/locks"))   # 役割の鍵の場所
        self.assertEqual(order, ["admin", "def", "admin"])                 # 管理者の段の後に 1 回、(c) の書かない確かめ（#128）
        self.assertEqual(fd.calls, [os.path.join(self.root, "etc/arh/basilisk-cupy")])   # 展開した設定の場所
        v = {x["item"]: x["result"] for x in rep["verification"]}
        self.assertEqual([v[k] for k in ("d-models", "e-research-tests", "f-reproduction")], ["PASS"] * 3)
        self.assertFalse(rep["ready_to_start"])                            # 未実装の段がある間は開始しない
        fd = FakeDef()
        rep = self.run_system(verify_fn=fd)                                # dry-run は流さない
        self.assertEqual(fd.calls, [])
        self.assertIn("dry-run", {x["item"]: x["detail"] for x in rep["verification"]}["d-models"])
        fd = FakeDef()
        with self.assertRaises(dp.DeployError):                            # 管理者の段が失敗したら流さない
            self.run_system(apply=True, admin_fn=FakeAdmin(ok=False), verify_fn=fd)
        self.assertEqual(fd.calls, [])

    def test_prefix_deploy_does_not_run_def(self):
        fd = FakeDef()
        prefix = os.path.join(self.tmp.name, "pfx2")
        os.makedirs(prefix)
        rep = dp.deploy(PROFILE, None, prefix, run_doctor=False, claude_home=self.home, home=self.tmp.name,
                        verify_fn=fd)
        self.assertEqual(fd.calls, [])
        self.assertIn("--prefix", {x["item"]: x["detail"] for x in rep["verification"]}["e-research-tests"])

    def test_timer_is_stopped_when_not_ready(self):
        # 確認が全て PASS でなく開始の条件を満たさずに終わったら、前の状態によらず timer を止めて無効にする（F の判断 PR #63）
        for enable in (False, True):
            fs = FakeStop()
            rep = self.run_system(apply=True, timer_stop_fn=fs, enable_timer=enable)
            self.assertEqual(fs.calls, [self.root, self.root], enable)     # 始める前と、終わりに
            self.assertEqual(rep["timer_state"], "disabled")
            self.assertIn("R-DEP-6", rep["timer_disabled"])
        fs = FakeStop(ok=False)                                             # 止められたと確かめられない：失敗にする
        with self.assertRaises(dp.DeployError) as cm:
            self.run_system(apply=True, timer_stop_fn=fs)
        self.assertEqual(cm.exception.step, "timer")
        self.assertFalse(cm.exception.report["timer"]["ok"])

    def test_timer_is_stopped_on_every_failure_path(self):
        # preflight・展開の検査・管理者の段・想定外の誤り のどこで失敗しても止める（E の判定・C の判定 PR #63）
        from arh import doctor as doc

        def failing_doctor(*a, **k):
            return [doc.Check("claude:auth", doc.FAIL, "失効")]

        def broken_doctor(*a, **k):
            raise RuntimeError("doctor の内部の誤り")
        cases = [("preflight", dict(run_doctor=True, doctor_fn=failing_doctor), "preflight"),
                 ("exception", dict(run_doctor=True, doctor_fn=broken_doctor), "exception"),
                 ("admin", dict(admin_fn=FakeAdmin(ok=False)), "admin"),
                 ("prefix", dict(homes=["/etc"]), "prefix")]
        for name, kw, step in cases:
            with self.subTest(name=name):
                fs = FakeStop()
                with self.assertRaises(dp.DeployError) as cm:
                    self.run_system(apply=True, timer_stop_fn=fs, **kw)
                self.assertEqual(cm.exception.step, step)
                self.assertEqual(fs.calls, [self.root, self.root])             # 始める前と、失敗の後に
                self.assertEqual(cm.exception.report["timer"]["state"], "disabled")
        fresh = os.path.join(self.tmp.name, "root2")                         # 新しい根で、展開の検査の衝突を作る
        os.makedirs(os.path.join(fresh, "var", "lib", "arh", "basilisk-cupy"))
        with open(os.path.join(fresh, "var", "lib", "arh", "basilisk-cupy", "locks"), "w") as f:
            f.write("x")
        self.root = fresh
        fs = FakeStop(ok=False)
        with self.assertRaises(dp.DeployError) as cm:
            self.run_system(apply=True, timer_stop_fn=fs)
        self.assertEqual(fs.calls, [self.root])
        self.assertTrue(any("確かめられない" in p for p in cm.exception.problems))   # 止める操作の失敗も報告する

    def test_timer_is_not_touched_on_dry_run_prefix_or_ready(self):
        fs = FakeStop()
        self.run_system(timer_stop_fn=fs)                                    # dry-run
        with self.assertRaises(dp.DeployError):                              # dry-run の失敗でも止めない
            self.run_system(timer_stop_fn=fs, homes=["/etc"])
        with mock.patch.object(dp.os, "geteuid", return_value=1000):          # root でない拒否：何も始めていない
            with self.assertRaises(dp.DeployError):
                dp.deploy(PROFILE, None, None, run_doctor=False, system=True, apply=True, timer_stop_fn=fs)
        prefix = os.path.join(self.tmp.name, "pfx3")
        os.makedirs(prefix)
        dp.deploy(PROFILE, None, prefix, run_doctor=False, claude_home=self.home, home=self.tmp.name, timer_stop_fn=fs)
        self.assertEqual(fs.calls, [])
        real_finish = dp._finish

        def ready(*a, **k):
            r = real_finish(*a, **k)
            r["ready_to_start"] = True
            return r
        with mock.patch.object(dp, "_finish", ready):
            rep = self.run_system(apply=True, timer_stop_fn=fs, enable_timer=True)
        self.assertEqual(fs.calls, [self.root])                              # 始める前だけ。確認が通った：終わりには止めない
        self.assertEqual(rep["timer_state"], "enabled")                      # 有効にした後の状態（C の重要 2）

    def test_timer_is_stopped_before_anything_changes(self):
        # 流し直しの間に判定が役割を起こさないよう、展開を始める前に止める（#70 の 2）。止められなければ何も変えない
        order = []
        fs = FakeStop()
        fa = FakeAdmin()
        self.run_system(apply=True, timer_stop_fn=lambda r: (order.append("stop"), fs(r))[1],
                        admin_fn=lambda *a, **k: (order.append("admin"), fa(*a, **k))[1])
        self.assertEqual(order[:2], ["stop", "admin"])
        before = self.files()
        fa = FakeAdmin()
        with self.assertRaises(dp.DeployError) as cm:
            self.run_system(apply=True, timer_stop_fn=FakeStop(ok=False), admin_fn=fa)
        self.assertEqual(cm.exception.step, "timer")
        self.assertIn("何も変えていない", cm.exception.problems[0])
        self.assertEqual((fa.calls, self.files()), ([], before))

    def test_interrupts_stop_the_timer(self):
        # Ctrl-C（KeyboardInterrupt）・SIGTERM で上げる SystemExit でも止める（E の判定 PR #63 の Minor 1、#70 の 1）
        for exc in (KeyboardInterrupt(), SystemExit(143)):
            with self.subTest(exc=type(exc).__name__):
                fs = FakeStop()

                def doctor(*a, **k):
                    raise exc
                with self.assertRaises(type(exc)) as cm:
                    self.run_system(apply=True, timer_stop_fn=fs, run_doctor=True, doctor_fn=doctor)
                self.assertEqual(fs.calls, [self.root, self.root])
                self.assertEqual(cm.exception.arh_timer["state"], "disabled")

    def test_cli_turns_sigterm_into_an_interrupt_and_restores_the_handler(self):
        import signal as sg
        from arh import __main__ as m
        seen = {}

        def fake_deploy(*a, **k):
            seen["handler"] = sg.getsignal(sg.SIGTERM)
            os.kill(os.getpid(), sg.SIGTERM)                          # 包みに届く中断になる
            time.sleep(1)
            return {}
        original = sg.getsignal(sg.SIGTERM)

        def guard(signum, frame):                                     # CLI が受け手を替えていなければ、ここに来て失敗
            raise AssertionError("SIGTERM の受け手が設定されていない")
        sg.signal(sg.SIGTERM, guard)
        self.addCleanup(sg.signal, sg.SIGTERM, original)
        import contextlib
        import io
        with mock.patch.object(m.deploy, "deploy", fake_deploy), contextlib.redirect_stdout(io.StringIO()), \
                self.assertRaises(SystemExit) as cm:
            m.main(["deploy", "--profile", PROFILE, "--system", "--apply"])
        self.assertEqual(cm.exception.code, 128 + sg.SIGTERM)
        self.assertIsNot(seen["handler"], guard)
        self.assertIs(sg.getsignal(sg.SIGTERM), guard)                # 元に戻す

    def test_default_stop_is_wired_to_admin_stop_timer(self):
        # 既定の停止が「何もせず成功」にならないこと（E の判定 PR #63 の Minor 2）。網の前の本物の _stop_timer を呼ぶ
        seen = []

        def fake_stop(sysx):
            seen.append(sysx.root)
            return {"ok": True, "state": "disabled", "active": "inactive", "detail": "x"}
        with mock.patch.object(ad, "stop_timer", fake_stop):
            self.assertEqual(REAL_STOP_TIMER(self.root)["state"], "disabled")
        self.assertEqual(seen, [self.root])

    def test_config_and_io_errors_carry_the_timer(self):
        # ConfigError・OSError の経路でも停止の情報を付け、CLI が報告に入れる（E の判定 PR #63 の Minor 2）
        from arh import config as cfgm
        bad_local = os.path.join(self.tmp.name, "bad.toml")
        with open(bad_local, "w") as f:
            f.write("[deploy]\nroot = 1\n")
        fs = FakeStop()
        with self.assertRaises(cfgm.ConfigError) as cm:
            dp.deploy(PROFILE, bad_local, None, claude_home=self.home, run_doctor=False, system=True, apply=True,
                      system_root=self.root, homes_fn=lambda: [], admin_fn=FakeAdmin(), timer_stop_fn=fs,
                      verify_fn=FakeDef())
        self.assertEqual(cm.exception.arh_timer["state"], "disabled")

        def doctor(*a, **k):
            raise PermissionError(13, "x")
        with self.assertRaises(OSError) as cm2:
            self.run_system(apply=True, run_doctor=True, doctor_fn=doctor)
        self.assertEqual(cm2.exception.arh_timer["state"], "disabled")
        from arh import __main__ as m
        import contextlib
        import io
        err = PermissionError(13, "x")
        err.arh_timer = {"ok": True, "state": "disabled"}
        buf = io.StringIO()
        with mock.patch.object(m.deploy, "deploy", side_effect=err), contextlib.redirect_stdout(buf):
            self.assertEqual(m.main(["deploy", "--profile", PROFILE, "--system"]), 1)
        self.assertEqual(json.loads(buf.getvalue())["timer"]["state"], "disabled")

    def test_integration_of_def_and_timer(self):
        # #62（(d)(e)(f)）と #63（timer の停止）の統合の回帰（#70 の 5）
        fs = FakeStop()

        def boom(*a):
            raise RuntimeError("(d)(e)(f) の内部の誤り")
        with self.assertRaises(dp.DeployError) as cm:
            self.run_system(apply=True, timer_stop_fn=fs, verify_fn=boom)
        self.assertEqual(cm.exception.step, "exception")
        self.assertEqual(fs.calls, [self.root, self.root])
        fs = FakeStop()
        rep = self.run_system(apply=True, timer_stop_fn=fs, verify_fn=FakeDef("FAIL"), enable_timer=True)
        self.assertFalse(rep["ready_to_start"])
        self.assertIn("R-DEP-6", rep["timer_disabled"])
        self.assertEqual(fs.calls, [self.root, self.root])

    def test_cli_reports_interrupt_with_timer_and_sighup_is_an_interrupt(self):
        # 中断の経路でも停止の結果を 1 行出す（C の判定 PR #74 の軽微 1・E の Minor 1）。SIGHUP も中断（軽微 2）
        import contextlib
        import io
        import signal as sg
        from arh import __main__ as m
        err = KeyboardInterrupt()
        err.arh_timer = {"ok": True, "state": "disabled"}
        buf = io.StringIO()
        with mock.patch.object(m.deploy, "deploy", side_effect=err), contextlib.redirect_stdout(buf), \
                self.assertRaises(KeyboardInterrupt):
            m.main(["deploy", "--profile", PROFILE, "--system", "--apply"])
        out = json.loads(buf.getvalue())
        self.assertEqual((out["failed_step"], out["timer"]["state"]), ("interrupted", "disabled"))
        original = sg.getsignal(sg.SIGHUP)

        def guard(signum, frame):
            raise AssertionError("SIGHUP の受け手が設定されていない")
        sg.signal(sg.SIGHUP, guard)
        self.addCleanup(sg.signal, sg.SIGHUP, original)

        def fake_deploy(*a, **k):
            os.kill(os.getpid(), sg.SIGHUP)
            time.sleep(1)
            return {}
        with mock.patch.object(m.deploy, "deploy", fake_deploy), contextlib.redirect_stdout(io.StringIO()), \
                self.assertRaises(SystemExit) as cm:
            m.main(["deploy", "--profile", PROFILE, "--system", "--apply"])
        self.assertEqual(cm.exception.code, 128 + sg.SIGHUP)
        self.assertIs(sg.getsignal(sg.SIGHUP), guard)                # 元に戻す

    def test_progress_marks_the_single_entry_stages(self):
        # 段の開始の印（#54）：--apply のときだけ、preflight → admin → repositories → verification の順に書く
        pf = os.path.join(self.root, "..", "progress")
        with mock.patch.dict(os.environ, {"ARH_PROGRESS_FILE": pf}):
            self.run_system(apply=False)
            self.assertFalse(os.path.exists(pf))                       # dry-run は書かない
            self.run_system(apply=True)
        with open(pf) as f:
            ev = [l.split()[1:] for l in f]
        self.assertEqual(ev, [["preflight", "start"], ["admin", "start"], ["repositories", "start"],
                              ["verification", "start"]])

    def test_progress_mark_never_breaks_the_run(self):
        from arh import progress
        d = os.path.join(self.root, "..", "pdir")
        os.makedirs(d, exist_ok=True)
        with mock.patch.dict(os.environ, {"ARH_PROGRESS_FILE": d}):        # 書けない（ディレクトリ）
            progress.mark("x", "start")
        target = os.path.join(self.root, "..", "ptarget")
        link = os.path.join(self.root, "..", "plink")
        os.symlink(target, link)
        with mock.patch.dict(os.environ, {"ARH_PROGRESS_FILE": link}):     # リンクはたどらない
            progress.mark("x", "start")
        self.assertFalse(os.path.exists(target))
        fifo = os.path.join(self.root, "..", "pfifo")                      # 読み手のいない FIFO で止まらない（C の軽微 1）
        os.mkfifo(fifo)
        import threading
        t = threading.Thread(target=lambda: (os.environ.__setitem__("ARH_PROGRESS_FILE", fifo), progress.mark("x", "start")))
        with mock.patch.dict(os.environ, {}):
            t.start()
            t.join(5)
        self.assertFalse(t.is_alive())
        r = os.open(fifo, os.O_RDONLY | os.O_NONBLOCK)                     # 読み手がいても、通常のファイルでなければ書かない
        try:
            with mock.patch.dict(os.environ, {"ARH_PROGRESS_FILE": fifo}):
                progress.mark("x", "start")
            try:
                got = os.read(r, 100)
            except BlockingIOError:
                got = b""
            self.assertEqual(got, b"")
        finally:
            os.close(r)

    def test_cli_keeps_ignored_signals_ignored(self):
        # 元が無視（nohup の SIGHUP など）なら置き換えない：端末の切断で展開を止めない（C の軽微 1・E の Minor 2、PR #78）
        import signal as sg
        from arh import __main__ as m
        seen = {}
        original = sg.getsignal(sg.SIGHUP)
        sg.signal(sg.SIGHUP, sg.SIG_IGN)
        self.addCleanup(sg.signal, sg.SIGHUP, original)

        def fake_deploy(*a, **k):
            seen["hup"], seen["term"] = sg.getsignal(sg.SIGHUP), sg.getsignal(sg.SIGTERM)
            return {"ready_to_start": True}
        import contextlib
        import io
        with mock.patch.object(m.deploy, "deploy", fake_deploy), contextlib.redirect_stdout(io.StringIO()):
            m.main(["deploy", "--profile", PROFILE, "--system", "--apply"])
        self.assertIs(seen["hup"], sg.SIG_IGN)
        self.assertTrue(callable(seen["term"]))                         # 無視でない物は置き換える
        self.assertIs(sg.getsignal(sg.SIGHUP), sg.SIG_IGN)

    def test_stop_after_failure_is_shielded_from_another_signal(self):
        # 停止の最中のもう一度の中断で、停止そのものを止めない（E の判定 PR #74 の Minor 1）
        import signal as sg
        seen = []

        # SIGINT・SIGTERM・SIGHUP のどれでも（E の判定 PR #78 の Minor 3：SIGINT を外す変異が残った）
        for signum in (sg.SIGINT, sg.SIGTERM, sg.SIGHUP):
            with self.subTest(signal=signum):
                seen = []

                def stop(root):
                    if seen:                                           # 2 回目（失敗の後の停止）の最中に信号
                        os.kill(os.getpid(), signum)
                        time.sleep(0.2)
                    seen.append(root)
                    return {"ok": True, "state": "disabled", "active": "inactive", "detail": "x"}
                original = sg.getsignal(signum)
                sg.signal(signum, lambda *a: (_ for _ in ()).throw(SystemExit(128 + signum)))
                self.addCleanup(sg.signal, signum, original)

                def doctor(*a, **k):
                    raise RuntimeError("x")
                with self.assertRaises(dp.DeployError):
                    self.run_system(apply=True, timer_stop_fn=stop, run_doctor=True, doctor_fn=doctor)
                self.assertEqual(len(seen), 2)                         # 停止は最後まで済んだ
                sg.signal(signum, original)

    def test_deploy_waits_for_a_running_dispatch_and_holds_its_lock(self):
        # 動いている判定の 1 回の終わりを待ち、展開の間は判定の鍵を持つ（C・E の判定 PR #74）
        from arh import dispatch as dpm
        p = mock.patch.object(dp, "DISPATCH_WAIT", 0.3)                # 鍵を外さない誤りで、待たずに失敗する
        p.start()
        self.addCleanup(p.stop)
        self.run_system(apply=True)                                    # 鍵のファイルができる
        lock = os.path.join(self.root, "var/lib/arh/basilisk-cupy/locks/dispatch")
        self.assertTrue(os.path.exists(lock))
        fa = FakeAdmin()
        with dpm.try_lock(lock) as got:
            self.assertTrue(got)
            with self.assertRaises(dp.DeployError) as cm:
                self.run_system(apply=True, admin_fn=fa)
        self.assertEqual(cm.exception.step, "dispatch")
        self.assertEqual(fa.calls, [])                                  # timer のほかは何も変えない
        # timer は始める前に止めてある：その結果を報告に入れ、「何も変えていない」と言わない（C の重要・E の Minor 1、PR #78）
        self.assertEqual(cm.exception.report["timer_pre"]["state"], "disabled")
        self.assertEqual(cm.exception.report["timer"]["state"], "disabled")
        self.assertIn("止めて無効にした", cm.exception.problems[0])
        self.assertNotIn("何も変えていない", cm.exception.problems[0])
        from arh import __main__ as m
        import contextlib
        import io
        buf = io.StringIO()
        with mock.patch.object(m.deploy, "deploy", side_effect=cm.exception), contextlib.redirect_stdout(buf):
            m.main(["deploy", "--profile", PROFILE, "--system"])
        self.assertEqual(json.loads(buf.getvalue())["timer_pre"]["state"], "disabled")   # CLI の報告にも
        # 待ちの最中の中断：始める前の停止の結果を中断の報告に渡す
        with mock.patch.object(dp, "_hold_dispatch_lock", side_effect=KeyboardInterrupt()), \
                self.assertRaises(KeyboardInterrupt) as ci:
            self.run_system(apply=True)
        self.assertEqual(ci.exception.arh_timer["state"], "disabled")
        seen = []

        def admin(*a, **k):
            with dpm.try_lock(lock) as got:
                seen.append(got)                                       # 展開の間、判定は鍵を取れない
            return FakeAdmin()(*a, **k)
        self.run_system(apply=True, admin_fn=admin)
        self.assertEqual(seen, [False, False])                             # 当てる時と (c) の書かない確かめの時（#128）
        with dpm.try_lock(lock) as got:
            self.assertTrue(got)                                       # 終わったら離す
        with self.assertRaises(dp.DeployError):                         # 失敗の経路でも離す
            self.run_system(apply=True, admin_fn=FakeAdmin(ok=False))
        with dpm.try_lock(lock) as got:
            self.assertTrue(got)

    def test_cli_reports_timer_on_failure(self):
        from arh import __main__ as m
        import contextlib
        import io
        buf = io.StringIO()
        err = dp.DeployError("preflight", ["x"], {"timer": {"ok": True, "state": "disabled"}})
        with mock.patch.object(m.deploy, "deploy", side_effect=err), contextlib.redirect_stdout(buf):
            self.assertEqual(m.main(["deploy", "--profile", PROFILE, "--system"]), 1)
        self.assertEqual(json.loads(buf.getvalue())["timer"]["state"], "disabled")

    def test_deploy_admin_refuses_enable_timer(self):
        # 拒否が壊れても本物の管理者の段に届かないよう、run_admin を「呼ばれたら失敗」に差し替えて確かめる
        from arh import __main__ as m

        def refuse(*a, **k):
            raise AssertionError("deploy-admin --enable-timer が管理者の段に届いた")
        with mock.patch.object(m.admin, "run_admin", refuse):
            for extra in (["--dry-run"], []):
                self.assertEqual(m.main(["deploy-admin", "--profile", PROFILE, "--enable-timer", *extra]), 2, extra)

    def test_cli_prints_partial_report_on_admin_failure(self):
        from arh import __main__ as m
        import contextlib
        import io
        buf = io.StringIO()
        err = dp.DeployError("admin", ["ownership：x"], {"stages": [{"stage": "os-users"}], "admin": {"ok": False}})
        with mock.patch.object(m.deploy, "deploy", side_effect=err), contextlib.redirect_stdout(buf):
            code = m.main(["deploy", "--profile", PROFILE, "--system"])
        out = json.loads(buf.getvalue())
        self.assertEqual((code, out["failed_step"], out["admin"]["ok"]), (1, "admin", False))
        self.assertEqual(out["stages"], [{"stage": "os-users"}])

    def test_enable_timer_needs_system(self):
        with self.assertRaises(dp.DeployError):
            dp.deploy(PROFILE, None, self.root, run_doctor=False, enable_timer=True, claude_home=self.home)

    def test_prefix_deploy_never_runs_admin(self):
        fa = FakeAdmin()
        prefix = os.path.join(self.tmp.name, "pfx")
        os.makedirs(prefix)
        dp.deploy(PROFILE, None, prefix, run_doctor=False, claude_home=self.home, home=self.tmp.name, admin_fn=fa)
        self.assertEqual(fa.calls, [])


if __name__ == "__main__":
    unittest.main()
