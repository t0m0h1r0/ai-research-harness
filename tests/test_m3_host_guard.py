"""tools/m3/host_guard.sh（要求仕様 R-SAFE-2、#107）の試験。一時の場所を本物の / の代わりにし（M3_GUARD_ROOT）、
PATH は決まった本物の道具と、要る時だけ偽の nvidia-smi。それぞれの条件を 1 つずつ満たす形で止まり、試験用のホストの形
（GPU なし・クローンなし・印あり）でだけ通ることを確かめる。"""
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
        for d in ("dev", "sys/module", "etc", "root", "home", "srv", "opt"):
            os.makedirs(os.path.join(self.root, d))
        os.makedirs(self.bin)
        for t in REAL:
            os.symlink(shutil.which(t), os.path.join(self.bin, t))
        self.touch("etc/arh-test-host")

    def touch(self, rel):
        p = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").close()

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

    def test_each_gpu_signal_stops(self):
        for kind in ("command", "device"):
            with self.subTest(kind=kind):
                self.setUp()
                if kind == "command":
                    with open(os.path.join(self.bin, "nvidia-smi"), "w") as f:
                        f.write("#!/bin/bash\nexit 0\n")
                    os.chmod(os.path.join(self.bin, "nvidia-smi"), 0o755)
                else:
                    self.touch("dev/nvidia0")
                self.assertStops("host-gpu")

    def test_shared_kernel_module_alone_does_not_stop(self):
        # LXC で GPU のある別の入れ物とカーネルを共有すると、モジュールだけが見えうる：それだけでは止めない（E の注意）
        os.makedirs(os.path.join(self.root, "sys/module/nvidia"))
        self.assertEqual(self.run_guard().returncode, 0)

    def test_research_clone_outside_deploy_area_stops(self):
        os.makedirs(os.path.join(self.root, "root/work/x/basilisk-cupy"))
        self.assertStops("host-research-clone")

    def test_clone_in_deploy_area_is_not_counted(self):
        os.makedirs(os.path.join(self.root, "srv/arh/basilisk-cupy/a/basilisk-cupy"))   # 展開の場所（M5 の試験の形）
        self.assertEqual(self.run_guard().returncode, 0)

    def test_missing_or_linked_mark_stops(self):
        os.unlink(os.path.join(self.root, "etc/arh-test-host"))
        self.assertStops("host-no-mark")
        other = os.path.join(self.tmp, "elsewhere")
        open(other, "w").close()
        os.symlink(other, os.path.join(self.root, "etc/arh-test-host"))
        self.assertStops("host-no-mark")

    def test_mark_optional_for_one_time_placement(self):
        # 用意の時に印を 1 回だけ置く命令の最初で使う形：印が無くても、GPU とクローンの検査は残る
        os.unlink(os.path.join(self.root, "etc/arh-test-host"))
        self.assertEqual(self.run_guard("--mark-optional").returncode, 0)
        self.touch("dev/nvidia0")
        p = self.run_guard("--mark-optional")
        self.assertIn("ABORT step=host-gpu", p.stdout)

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
        os.makedirs(os.path.join(self.root, "root/work/x/basilisk-cupy"))
        os.unlink(os.path.join(self.bin, "find"))
        self.assertStops("host-no-find")

    def test_gpu_device_is_seen_without_external_commands(self):
        # 装置の検査は外の命令に頼らない（PATH に bash と find しか無くても、装置があれば止まる）
        self.touch("dev/nvidia0")
        self.assertStops("host-gpu")

    def test_guard_is_read_only(self):
        before = sorted(os.walk(self.root))
        self.run_guard()
        self.assertEqual(sorted(os.walk(self.root)), before)


if __name__ == "__main__":
    unittest.main()
