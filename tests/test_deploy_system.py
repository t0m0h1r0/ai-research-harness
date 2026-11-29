"""arh deploy --system（本物の計算機への展開、#37・R-DEP-10）の試験。**既定が偽物**：試験の全体で、展開の書き込み
（ディレクトリ・ファイル・印）が一時の場所の外に向かえば失敗にする。本物の / には書かない。"""

from __future__ import annotations

import json
import os
import stat
import tempfile
import unittest
from unittest import mock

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


class SystemDeployTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "root")                # 本物の / の代わり
        os.makedirs(os.path.join(self.root, "etc"))
        os.chmod(os.path.join(self.root, "etc"), 0o700)                # 既にある系のディレクトリ（扱わない）
        self.home = os.path.join(self.tmp.name, "claude-home")
        os.makedirs(os.path.join(self.home, "sessions"))

    def run_system(self, apply=False, homes=(), **kw):
        return dp.deploy(PROFILE, None, None, claude_home=self.home, run_doctor=False, system=True, apply=apply,
                         system_root=self.root, homes_fn=lambda: list(homes), **kw)

    def files(self):
        return sorted(os.path.relpath(os.path.join(d, n), self.root) for d, ds, fs in os.walk(self.root) for n in ds + fs)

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
                      system_root=self.root, homes_fn=lambda: [])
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
                      system=True, apply=True, system_root=self.root, homes_fn=lambda: [])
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


if __name__ == "__main__":
    unittest.main()
