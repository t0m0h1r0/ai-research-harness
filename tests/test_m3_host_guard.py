"""tools/m3/host_guard.sh（要求仕様 R-SAFE-2、#107）の試験。一時の場所を本物の / の代わりにし（M3_GUARD_ROOT）、
PATH は決まった本物の道具と、要る時だけ偽の命令。それぞれの条件を 1 つずつ満たす形で止まり、試験用のホストの形
（研究の運用の道具の置き場なし・クローンなし・印あり・入れ物の中）でだけ通ることを確かめる。GPU・NVIDIA のドライバの
有無は条件に使わない（ユーザーの指示その 35）：試験用のホストに GPU があっても通る。"""
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUARD = os.path.join(ROOT, "tools", "m3", "host_guard.sh")
REAL = ["bash", "find"]


class HostGuardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = os.path.join(self.tmp, "root")
        self.bin = os.path.join(self.tmp, "bin")
        for d in ("dev", "sys/module", "etc", "root", "home", "srv", "opt", "run/systemd", "proc/1"):
            os.makedirs(os.path.join(self.root, d))
        os.makedirs(self.bin)
        for t in REAL:
            os.symlink(shutil.which(t), os.path.join(self.bin, t))
        self.touch("etc/arh-test-host")
        with open(os.path.join(self.root, "run/systemd/container"), "w") as f:    # 試験用の LXC の形（入れ物の中）
            f.write("lxc\n")

    def touch(self, rel):
        p = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").close()

    def clone(self, rel, kind):
        p = os.path.join(self.root, rel)
        os.makedirs(p)
        if kind == "dir":
            os.makedirs(os.path.join(p, ".git"))
        else:
            with open(os.path.join(p, ".git"), "w") as f:
                f.write("gitdir: /elsewhere\n")

    def run_guard(self, *args):
        env = {"PATH": self.bin, "M3_GUARD_ROOT": self.root, "LANG": "C.UTF-8"}
        return subprocess.run([os.path.join(self.bin, "bash"), GUARD, *args], env=env, capture_output=True, text=True,
                              timeout=60)

    def assertStops(self, step):
        p = self.run_guard()
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn(f"ABORT step={step}", p.stdout)
        self.assertNotIn("HOST OK", p.stdout)

    def test_test_host_shape_passes(self):
        p = self.run_guard()
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "=== M3 HOST OK ==="))

    def gpu(self):
        """試験用のホストにもドライバが入った形（ユーザーの指示その 35）：命令・装置・カーネルのモジュール。"""
        with open(os.path.join(self.bin, "nvidia-smi"), "w") as f:
            f.write("#!/bin/bash\nexit 0\n")
        os.chmod(os.path.join(self.bin, "nvidia-smi"), 0o755)
        self.touch("dev/nvidia0")
        os.makedirs(os.path.join(self.root, "sys/module/nvidia"), exist_ok=True)

    def test_test_host_with_gpu_passes(self):
        # GPU が見えることは、どちらのホストかを示さない（本番と試験は同じ物理の GPU を共有する）
        self.gpu()
        p = self.run_guard()
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "=== M3 HOST OK ==="))
        self.assertEqual(self.run_guard("--mark-optional").returncode, 0)

    def test_research_tooling_place_stops(self):
        # 研究のホストの運用の道具（漏えいの検査の禁止の値の置き場）。ディレクトリ・ファイル・リンク（先が無くても）のどれでも
        for kind in ("dir", "file", "dangling-link"):
            with self.subTest(kind=kind):
                self.setUp()
                p = os.path.join(self.root, "opt/arh-tool-local")
                if kind == "dir":
                    os.makedirs(p)
                elif kind == "file":
                    open(p, "w").close()
                else:
                    os.symlink(os.path.join(self.tmp, "nowhere"), p)
                self.assertStops("host-research-tooling")
                self.assertIn("ABORT step=host-research-tooling", self.run_guard("--mark-optional").stdout)

    def test_research_host_shape_stops_even_if_one_side_is_faked(self):
        # 研究のホストの形（入れ物の中・GPU あり・運用の道具の置き場・研究のクローン）に、印を偽って置いても止まる。
        # 研究のホストの側の 2 つの条件は独立：どちらか 1 つを外しても、残る 1 つで止まる（E の有効性の確かめの形）
        self.gpu()
        os.makedirs(os.path.join(self.root, "opt/arh-tool-local"))
        self.clone("root/work/session-a/basilisk-cupy", "dir")
        self.assertStops("host-research-tooling")
        os.rmdir(os.path.join(self.root, "opt/arh-tool-local"))
        self.assertStops("host-research-clone")
        os.makedirs(os.path.join(self.root, "opt/arh-tool-local"))
        shutil.rmtree(os.path.join(self.root, "root/work/session-a/basilisk-cupy"))
        self.assertStops("host-research-tooling")

    def test_research_clone_outside_deploy_area_stops(self):
        # git のクローン（.git がディレクトリ）と、worktree（.git がファイル）のどちらでも止まる。深さ 5 の根まで見る
        for rel, kind in (("root/work/x/basilisk-cupy", "dir"), ("home/u/w/basilisk-cupy", "file"),
                          ("var/a/b/c/basilisk-cupy", "dir")):
            with self.subTest(rel=rel, kind=kind):
                self.setUp()
                self.clone(rel, kind)
                self.assertStops("host-research-clone")

    def test_research_clone_under_the_new_name_stops(self):
        # その 131 の段 0：研究のリポジトリの新しい名のクローンでも、研究のホストの見込みとして止まる
        self.clone("root/work/session-a/ccd-two-phase", "dir")
        self.assertStops("host-research-clone")

    def test_same_name_without_git_is_not_counted(self):
        # 試験用のホストにある、名だけが同じ物（基盤の道具のクローンの profiles、展開の設定・状態の場所）は数えない
        # （0.7 の用意が試験用のホストで host-research-clone で止まった。#107、2026-12-02）
        for rel in ("opt/arh-tool/profiles/basilisk-cupy", "opt/arh-m3-tool/profiles/basilisk-cupy",
                    "etc/arh/basilisk-cupy", "var/lib/arh/basilisk-cupy"):
            os.makedirs(os.path.join(self.root, rel))
        os.makedirs(os.path.join(self.root, "opt/arh-tool/.git"))       # 道具のクローン自身の .git は、名が違う
        p = self.run_guard()
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "=== M3 HOST OK ==="))

    def test_clone_deeper_than_depth_5_is_not_seen(self):
        # 範囲は前の版と同じ（クローンの根が深さ 5 まで）。広げも狭めもしていないことの確かめ
        self.clone("a/b/c/d/e/basilisk-cupy", "dir")
        self.assertEqual(self.run_guard().returncode, 0)

    def test_clone_in_deploy_area_is_not_counted(self):
        self.clone("srv/arh/basilisk-cupy/a/basilisk-cupy", "dir")      # 展開の場所（M5 の試験の形）
        self.assertEqual(self.run_guard().returncode, 0)

    def test_missing_or_linked_mark_stops(self):
        os.unlink(os.path.join(self.root, "etc/arh-test-host"))
        self.assertStops("host-no-mark")
        other = os.path.join(self.tmp, "elsewhere")
        open(other, "w").close()
        os.symlink(other, os.path.join(self.root, "etc/arh-test-host"))
        self.assertStops("host-no-mark")

    def test_mark_optional_for_one_time_placement(self):
        # 用意の時に印を 1 回だけ置く命令の最初で使う形：印が無くても、運用の道具の置き場とクローンの検査は残る
        os.unlink(os.path.join(self.root, "etc/arh-test-host"))
        self.assertEqual(self.run_guard("--mark-optional").returncode, 0)
        self.clone("root/work/x/basilisk-cupy", "dir")
        p = self.run_guard("--mark-optional")
        self.assertIn("ABORT step=host-research-clone", p.stdout)

    def test_missing_search_dirs_do_not_stop_silently_under_set_e(self):
        # 探す場所（/home など）が無くても、set -e の下で黙って止まらない（貼る文の準備 2 は set -e で流す）
        shutil.rmtree(os.path.join(self.root, "home"))
        env = {"PATH": self.bin, "M3_GUARD_ROOT": self.root, "LANG": "C.UTF-8"}
        p = subprocess.run([os.path.join(self.bin, "bash"), "-euo", "pipefail", GUARD], env=env, capture_output=True,
                           text=True, timeout=60)
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "=== M3 HOST OK ==="))

    def test_paste_texts_match_the_script(self):
        # 確かめの文に貼る本文は、host_guard.sh の本文と同じ行（R= だけが違う）。用意の文は、印の検査の 3 行を除いた物。
        # 1 か所だけ直して食い違わないように（C の PR #119 の軽微 1）
        def body(path):
            return [l for l in open(path).read().splitlines() if l and not l.startswith("#")]
        script = body(GUARD)
        paste = body(os.path.join(ROOT, "tools", "m3", "host_guard_paste.txt"))
        self.assertEqual(paste, ["R=" if l.startswith("R=${M3_GUARD_ROOT") else l for l in script])
        i = next(k for k, l in enumerate(paste) if l.startswith('if [ "${1:-}" != --mark-optional ]'))
        self.assertEqual(body(os.path.join(ROOT, "tools", "m3", "host_guard_paste_onetime.txt")), paste[:i] + paste[i + 3:])
        self.assertEqual(paste[i + 1].split()[1:3], ["-f", '"$R/etc/arh-test-host"'])      # 除くのは印の検査そのもの

    def test_missing_find_stops_instead_of_passing(self):
        # find が無いと、クローンの検査が黙って通る形だった（偽物の環境の確かめで見つけた）。止める
        self.clone("root/work/x/basilisk-cupy", "dir")
        os.unlink(os.path.join(self.bin, "find"))
        self.assertStops("host-no-find")

    def test_research_tooling_is_seen_without_external_commands(self):
        # 運用の道具の置き場の検査は外の命令に頼らない（PATH に bash と find しか無くても止まる）
        os.makedirs(os.path.join(self.root, "opt/arh-tool-local"))
        self.assertStops("host-research-tooling")

    def test_no_gpu_condition_left_in_the_guard(self):
        text = open(GUARD).read() + open(os.path.join(ROOT, "tools", "m3", "host_guard_paste.txt")).read()
        code = [l for l in text.splitlines() if not l.lstrip().startswith("#")]
        self.assertFalse([l for l in code if "nvidia" in l.lower() or "gpu" in l.lower()])

    def test_outside_a_container_stops(self):
        # 正の条件（E の PR #123 の重大 1）：入れ物の中でなければ、運用の道具・クローンが無く印があっても止まる（印を外した形でも）
        os.unlink(os.path.join(self.root, "run/systemd/container"))
        self.assertStops("host-not-container")
        p = self.run_guard("--mark-optional")
        self.assertIn("ABORT step=host-not-container", p.stdout)
        open(os.path.join(self.root, "run/systemd/container"), "w").close()     # 空は入れ物の印と読まない
        self.assertStops("host-not-container")

    def test_container_seen_from_pid1_environment(self):
        os.unlink(os.path.join(self.root, "run/systemd/container"))
        with open(os.path.join(self.root, "proc/1/environ"), "wb") as f:
            f.write(b"PATH=/sbin\0container=lxc\0TERM=linux\0")
        self.assertEqual(self.run_guard().returncode, 0)
        with open(os.path.join(self.root, "proc/1/environ"), "wb") as f:
            f.write(b"PATH=/sbin\0container=\0")                          # 値の無い container= は数えない
        self.assertStops("host-not-container")

    def test_hypervisor_marks_stop(self):
        # Proxmox のホストの形：/etc/pve か pveversion の命令（印を外した形でも止まる）
        os.makedirs(os.path.join(self.root, "etc/pve"))
        self.assertStops("host-hypervisor")
        self.assertIn("ABORT step=host-hypervisor", self.run_guard("--mark-optional").stdout)
        os.rmdir(os.path.join(self.root, "etc/pve"))
        with open(os.path.join(self.bin, "pveversion"), "w") as f:
            f.write("#!/bin/bash\nexit 0\n")
        os.chmod(os.path.join(self.bin, "pveversion"), 0o755)
        self.assertStops("host-hypervisor")

    def test_guard_is_read_only(self):
        before = sorted(os.walk(self.root))
        self.run_guard()
        self.assertEqual(sorted(os.walk(self.root)), before)


if __name__ == "__main__":
    unittest.main()
