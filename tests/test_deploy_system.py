"""arh deploy --system（本物の計算機への展開、#37・R-DEP-10）の試験。**既定が偽物**：試験の全体で、展開の書き込み
（ディレクトリ・ファイル・印）が一時の場所の外に向かえば失敗にする。本物の / には書かない。
1 つの入口（展開 → 管理者の段 → 動作の確認）の管理者の段も、試験の全体で「呼ばれたら失敗」に差し替え、
試験は記録するだけの偽物の管理者の段を渡す（本物の useradd・systemctl に届かない）。"""

from __future__ import annotations

import json
import os
import stat
import tempfile
import unittest
from unittest import mock

from arh import admin as ad
from arh import deploy as dp

HERE = os.path.dirname(os.path.abspath(__file__))
PROFILE = os.path.join(HERE, "..", "profiles", "basilisk-cupy", "project.toml")
TMP = os.path.realpath(tempfile.gettempdir())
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
    def no_def(*a, **k):
        raise AssertionError("本物の動作の確認の (d)(e)(f) に届いた（試験は偽物を渡す）")
    no_def.net = True
    def no_repos(*a, **k):
        raise AssertionError("本物の repositories・dependencies の段（git・pip）に届いた")
    no_repos.net = True
    for target, attr, fn in ((dp, "_run_admin", no_admin), (ad.subprocess, "run", no_run), (dp, "_run_def", no_def),
                             (dp, "_run_repos", no_repos)):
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


class FakeRepos:
    """記録するだけの repositories・dependencies の段。"""

    def __init__(self, fail=None):
        self.calls, self.fail = [], fail

    def __call__(self, cfg, root, dry, locks):
        self.calls.append((dry, locks))
        out = []
        for st in ("repositories", "dependencies"):
            failed = self.fail == st
            out.append({"stage": st, "status": "failed" if failed else ("planned" if dry else "done"),
                        "actions": ["x"], "same": 0, "not_installed": [], "problems": ["偽の失敗"] if failed else []})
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
        return {k: (self.result, "偽物") for k in ("d-models", "e-research-tests", "f-reproduction")}


class FakeAdmin:
    """記録するだけの管理者の段。ok を変えて失敗も作る。"""

    def __init__(self, ok=True, timer="disabled"):
        self.calls, self.ok, self.timer = [], ok, timer

    def __call__(self, cfg, dry_run, system_root, **kw):
        self.calls.append({"dry_run": dry_run, "root": system_root, **kw})
        st = [{"stage": n, "status": "planned" if dry_run else "done", "actions": ["x"], "ok": 1, "problems": []}
              for n in ("os-users", "ownership", "trust", "units", "scheduling")]
        st[-1]["timer"] = "enabled" if kw.get("enable_timer") else self.timer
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
        kw.setdefault("verify_fn", FakeDef())
        kw.setdefault("repos_fn", FakeRepos())
        return dp.deploy(PROFILE, None, None, claude_home=self.home, run_doctor=False, system=True, apply=apply,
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
                      system_root=self.root, homes_fn=lambda: [], admin_fn=FakeAdmin())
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
                      system=True, apply=True, system_root=self.root, homes_fn=lambda: [], admin_fn=FakeAdmin())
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
        self.assertEqual(len(fa.calls), 1)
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
        self.assertEqual([c["enable_timer"] for c in fa.calls], [False])    # 確認が PASS でない：有効にしない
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
        self.assertEqual([c["enable_timer"] for c in fa.calls], [False, True])   # 確認の後に、明示のときだけ
        self.assertTrue(rep["timer_enabled"])
        fa = FakeAdmin()
        with mock.patch.object(dp, "_finish", ready):
            self.run_system(apply=True, admin_fn=fa)                          # 明示が無ければ有効にしない
        self.assertEqual([c["enable_timer"] for c in fa.calls], [False])

    def test_default_admin_is_the_real_one_and_the_net_stops_it(self):
        # 既定（admin_fn なし）は本物の管理者の段を呼ぶ：試験では網が止める（本物の命令に届かない）
        with self.assertRaises(AssertionError) as cm:
            dp.deploy(PROFILE, None, None, claude_home=self.home, run_doctor=False, system=True, apply=True,
                      system_root=self.root, homes_fn=lambda: [], verify_fn=FakeDef())
        self.assertIn("本物の管理者の段", str(cm.exception))
        with self.assertRaises(AssertionError) as cm:                     # (d)(e)(f) の既定も本物（網が止める）
            dp.deploy(PROFILE, None, None, claude_home=self.home, run_doctor=False, system=True, apply=True,
                      system_root=self.root, homes_fn=lambda: [], admin_fn=FakeAdmin(), repos_fn=FakeRepos())
        self.assertIn("動作の確認の (d)(e)(f)", str(cm.exception))
        with self.assertRaises(AssertionError) as cm:                     # repositories・dependencies の既定も本物
            dp.deploy(PROFILE, None, None, claude_home=self.home, run_doctor=False, system=True, apply=True,
                      system_root=self.root, homes_fn=lambda: [], admin_fn=FakeAdmin(), verify_fn=FakeDef())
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
        self.assertEqual(order, ["admin", "repos", "def"])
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

    def test_def_runs_once_after_admin_only_on_apply(self):
        order = []
        fa, fd = FakeAdmin(), FakeDef("PASS")
        rep = self.run_system(apply=True, admin_fn=lambda *a, **k: (order.append("admin"), fa(*a, **k))[1],
                              verify_fn=lambda *a: (order.append("def"), fd(*a))[1])
        self.assertEqual(fd.locks, os.path.join(self.root, "var/lib/arh/basilisk-cupy/locks"))   # 役割の鍵の場所
        self.assertEqual(order, ["admin", "def"])                          # 管理者の段の後に 1 回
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
