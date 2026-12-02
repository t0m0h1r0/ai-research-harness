"""M3 の確かめ（#107）の準備（rc_setup.sh）を、**前の回の物が残る試験用のホスト**の形で流す試験（F の指示、2026-12-02）。

前の回の物があって止まる形が 3 回続いた（host-research-clone、tool-exists）。1 段ずつ見つけないために、準備の
「既にある・前の状態があると止まる」検査を全て、記録から分かる・ありうる残りの物の形で、次の回の名（r3）で流す。
全て偽物（tests/test_m3_rc_auto.py の SetupBase：偽の systemctl・pgrep、一時の場所）。本物の systemctl に届かない。

残りの物の形（記録から）：
- 0.5 の回（#107 の 7319117304）：unit `arh-rc-test.service`（後片付けで止まって無効、観測あり）・`arh-m3-auto.service`
  （無効の命令は流れたが未観測）。
- r2 の回（0.6・0.7 の文の名）：試験用のホストに道具の場所 `/opt/arh-m3-tool-r2` がある（0.7 の更新 3 の準備 1-2 が
  tool-exists で止まった）。rc_setup.sh r2 まで進んだかは分からないので、進まなかった・途中で止まった・終わった・動作中の
  どれでも、r3 が「通る」か「何も作らずに止まる」かのどちらかであることを確かめる。
"""
import importlib.util
import os
import unittest

_spec = importlib.util.spec_from_file_location("m3rc", os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                                   "test_m3_rc_auto.py"))
m3rc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m3rc)

OLD = ("arh-rc-test.service", "arh-m3-auto.service")              # 0.5 の回の名
R2 = ("arh-rc-test-r2.service", "arh-m3-auto-r2.service")
R3 = ("arh-rc-test-r3.service", "arh-m3-auto-r3.service")


@unittest.skipUnless(os.geteuid() == 0, "root だけ（rc_setup.sh は root でなければ何もしない）")
class LeftoversTest(m3rc.SetupBase):
    def setUp(self):
        super().setUp()
        self.args = ["r3"]
        self.w3 = self.w2                                            # この回の作業の場所（偽）
        self.fk("rc-count", "1")                                     # 指示を受ける会話のサーバ 1 つ
        self.unit(OLD[0], "disabled", "inactive")                    # 0.5 の回：記録のとおり
        self.unit(OLD[1], "disabled", "inactive")

    def unit(self, name, en, act):
        self._write(os.path.join(self.units, name), "[Unit]\nDescription=earlier\n")
        self.fk(f"en-{name}", en)
        self.fk(f"act-{name}", act)

    def snapshot(self):
        return sorted(os.listdir(self.units)), os.path.exists(self.w3)

    def assertPasses(self):
        p = self.run_setup()
        self.assertIn("=== M3-SETUP END ===", p.stdout, p.stdout + p.stderr)
        self.assertTrue(set(R3) <= set(os.listdir(self.units)))

    def assertStopsUnchanged(self, step):
        before = self.snapshot()
        p = self.run_setup()
        self.assertIn(f"ABORT step={step}", p.stdout, p.stdout + p.stderr)
        self.assertEqual(self.snapshot(), before)                    # unit も作業の場所も作っていない
        self.assertFalse([c for c in self.calls() if c.split()[:2] in (["systemctl", "enable"], ["systemctl", "start"],
                                                                       ["systemctl", "disable"], ["systemctl", "daemon-reload"])])

    # --- 通る形 ---
    def test_only_r2_tool_left(self):
        # r2 の道具の場所だけ（rc_setup.sh r2 まで進まなかった、または 0.6 の準備 2 の途中）。rc_setup.sh は道具の場所を見ない
        self.assertPasses()

    def test_r2_finished_and_cleaned_up(self):
        # r2 が後片付けまで終わった：両方の unit が無効・停止
        self.unit(R2[0], "disabled", "inactive")
        self.unit(R2[1], "disabled", "inactive")
        os.makedirs(os.path.join(self.tmp, "arh-m3-r2"))
        self.assertPasses()

    def test_r2_stopped_before_enable(self):
        # r2 の rc_setup.sh が unit を書いた後、有効にする前に止まった（unit は無効・停止）
        self.unit(R2[0], "disabled", "inactive")
        self.unit(R2[1], "disabled", "inactive")
        self.assertPasses()

    # --- 何も作らずに止まる形 ---
    def test_r2_in_progress_with_rc_running(self):
        # r2 の自動の段が動作中で、r2 の Remote Control のサーバも動いている（会話のサーバと合わせて 2 つ）
        self.unit(R2[0], "enabled", "active")
        self.unit(R2[1], "enabled", "active")
        self.fk("rc-count", "2")
        self.assertStopsUnchanged("rc-servers-many")

    def test_r2_in_progress_between_restarts(self):
        # r2 の Remote Control が起動し直しの間（サーバは会話の 1 つだけ）でも、有効な unit で止まる
        self.unit(R2[0], "enabled", "activating")
        self.unit(R2[1], "enabled", "active")
        self.assertStopsUnchanged("prev-unit-enabled")

    def test_r2_enabled_but_start_failed(self):
        # r2 の rc_setup.sh が有効にした後の auto-start で止まった（戻しの命令が流れていない）
        self.unit(R2[0], "enabled", "inactive")
        self.unit(R2[1], "enabled", "inactive")
        self.assertStopsUnchanged("prev-unit-enabled")

    def test_r2_disabled_but_still_running(self):
        self.unit(R2[0], "disabled", "active")
        self.unit(R2[1], "disabled", "inactive")
        self.assertStopsUnchanged("prev-unit-active")

    def test_old_auto_unit_still_enabled(self):
        # 0.5 の自動の試験の unit の無効は未観測：もし有効のまま残っていれば止まる
        self.unit(OLD[1], "enabled", "inactive")
        self.assertStopsUnchanged("prev-unit-enabled")

    def test_unknown_unit_state_stops(self):
        # 状態が読めない（is-enabled が空）は止める
        self.unit(R2[0], "", "inactive")
        self.assertStopsUnchanged("prev-unit-enabled")

    def test_interactive_rc_from_step_1_left_running(self):
        # 準備 1 の対話の Remote Control を Ctrl+C で止めずに準備 2 を流した（会話のサーバと合わせて 2 つ）
        self.fk("rc-count", "2")
        self.assertStopsUnchanged("rc-servers-many")

    def test_this_run_already_started(self):
        # r3 の作業の場所か unit が既にある（同じ回の準備 2 を 2 回流した）
        os.makedirs(self.w3)
        self.assertIn("ABORT step=earlier-run", self.run_setup().stdout)
        os.rmdir(self.w3)
        self._write(os.path.join(self.units, R3[0]), "x")
        self.assertStopsUnchanged("units-exist")

    def test_missing_rc_dir_stops(self):
        # 準備 1 を流さずに準備 2 を流した（専用の作業の場所が無い）
        os.rmdir(self.rcdir)
        self.assertStopsUnchanged("no-rc-dir")


if __name__ == "__main__":
    unittest.main()
