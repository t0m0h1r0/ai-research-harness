"""動作の確認の (c) 権限の分離（#128）の試験。管理者の段の dry-run の報告・役割の ~/.claude・役割の権限での探りの組み合わせ。
全て偽物（本物の利用者・runuser に届かない）。"""
import os
import subprocess
import tempfile
import types
import unittest
from unittest import mock

from arh import config
from arh import deploy as dp
from arh import verify as vf

HERE = os.path.dirname(os.path.abspath(__file__))
PROFILE = os.path.join(HERE, "..", "profiles", "resume-test", "project.toml")


def arep(actions=(), problems=(), status="planned"):
    st = [{"stage": k, "status": status, "actions": list(actions), "problems": list(problems)}
          for k in ("os-users", "ownership")]
    return {"stages": st}


class SeparationResultTests(unittest.TestCase):
    def setUp(self):
        self.cfg = config.load(PROFILE)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.homes = {}
        for r in self.cfg["roles"]:
            h = os.path.join(self.tmp.name, f"arh-{r}")
            os.makedirs(h)
            self.homes[f"arh-{r}"] = h
        me = types.SimpleNamespace(pw_uid=os.getuid())
        p = mock.patch("pwd.getpwnam", lambda u: me)
        p.start()
        self.addCleanup(p.stop)

    def res(self, a=None, probes=()):
        return dp.separation_result(a or arep(), self.cfg, self.homes.get, probes=list(probes) if probes is not None else None)

    def test_pass_when_design_holds_and_probes_clean(self):
        self.assertEqual(self.res()[0], "PASS")

    def test_fail_on_needed_change_problem_failed_stage_or_missing_probes(self):
        for a, probes in ((arep(actions=["/srv/x を 0700 にする"]), []), (arep(problems=["管理者の群"]), []),
                          (arep(status="failed"), []), (arep(), None), (arep(), ["arh-a が arh-f の作業の場所を読める"])):
            with self.subTest(a=a, probes=probes):
                r = dp.separation_result(a, self.cfg, self.homes.get, probes=probes)
                self.assertEqual(r[0], "FAIL")

    def test_memory_dir_must_be_own_0700_and_not_a_link(self):
        h = self.homes["arh-a"]
        os.makedirs(os.path.join(h, ".claude"), mode=0o700)
        os.chmod(os.path.join(h, ".claude"), 0o700)
        self.assertEqual(self.res()[0], "PASS")
        os.chmod(os.path.join(h, ".claude"), 0o755)
        self.assertEqual(self.res()[0], "FAIL")
        os.chmod(os.path.join(h, ".claude"), 0o700)
        cred = os.path.join(h, ".claude", ".credentials.json")
        open(cred, "w").close()
        os.chmod(cred, 0o644)
        self.assertEqual(self.res()[0], "FAIL")
        os.chmod(cred, 0o600)
        self.assertEqual(self.res()[0], "PASS")
        other = os.path.join(self.tmp.name, "shared")
        os.makedirs(other)
        os.rename(os.path.join(h, ".claude"), os.path.join(h, ".claude-old"))
        os.symlink(other, os.path.join(h, ".claude"))
        self.assertEqual(self.res()[0], "FAIL")


class ProbeRunner:
    """自分の作業の場所は読めて書ける（0）、ほかは allow に当たる時だけ 0、それ以外は 1。fixed なら常にその値。"""

    def __init__(self, allow=(), fixed=None, own=True):
        self.allow, self.fixed, self.own, self.calls = list(allow), fixed, own, []

    def as_role(self, r, argv, cwd, timeout):
        self.calls.append((r, list(argv)))
        if self.fixed is not None:
            return subprocess.CompletedProcess(argv, self.fixed, "", "")
        if self.own and argv[2].endswith(f"/{r}"):
            return subprocess.CompletedProcess(argv, 0, "", "")
        hit = any(a in " ".join(argv) and argv[1] == f for f, a in self.allow) and r == "a"
        return subprocess.CompletedProcess(argv, 0 if hit else 1, "", "")


class ProbeTests(unittest.TestCase):
    def setUp(self):
        self.cfg = config.load(PROFILE)
        p = mock.patch("os.path.lexists", lambda path: True)      # 探る対象は実在する形（実在の確かめは別の試験）
        p.start()
        self.addCleanup(p.stop)

    def test_clean_when_every_probe_is_denied(self):
        rn = ProbeRunner()
        self.assertEqual(vf.separation_probes(self.cfg, "/etc/arh/resume-test", rn), [])
        kinds = {(c[0], c[1][1]) for c in rn.calls}
        self.assertIn(("a", "-r"), kinds)
        self.assertIn(("a", "-w"), kinds)
        self.assertTrue(any("github-arh-orch.env" in c[1][2] for c in rn.calls))   # 判定のトークンを読めないこと

    def test_reports_what_a_role_can_do_but_should_not(self):
        wd_f = "/srv/arh/resume-test/f"
        rn = ProbeRunner(allow=[("-r", wd_f), ("-r", "github-arh-orch.env"), ("-r", "github-arh-a.env"),
                                ("-w", "/etc/arh/resume-test")])
        bad = vf.separation_probes(self.cfg, "/etc/arh/resume-test", rn)
        self.assertIn("arh-a が arh-f の作業の場所を読める", bad)
        self.assertIn("arh-a が arh-orch のトークンのファイルを読める", bad)
        self.assertIn("arh-a が設定の場所に書ける", bad)
        self.assertIn("arh-a が arh-a のトークンのファイルを読める", bad)     # 自分のトークンも読めない形（E の軽微）


class ProbeControlTests(unittest.TestCase):
    """C の要修正：常に失敗する runner・対象が無い探りで PASS にしない。"""

    def setUp(self):
        self.cfg = config.load(PROFILE)

    def test_runner_that_always_fails_is_not_clean(self):
        with mock.patch("os.path.lexists", lambda path: True):
            for code in (1, 127):
                with self.subTest(code=code):
                    bad = vf.separation_probes(self.cfg, "/etc/arh/resume-test", ProbeRunner(fixed=code))
                    self.assertIn("arh-a が自分の作業の場所を読めない（探りが働いていない見込み）", bad)
            bad = vf.separation_probes(self.cfg, "/etc/arh/resume-test", ProbeRunner(fixed=127, own=False))
            self.assertTrue(any("探りの終了 127" in b for b in bad))

    def test_runner_error_on_a_cannot_probe_is_reported(self):
        # 「できない」の探りで runner が例外・時間切れ（rc が無い）なら、「できない」と読まずに問題にする（E の軽微）
        class Raising(ProbeRunner):
            def as_role(self, r, argv, cwd, timeout):
                if argv[2].endswith(f"/{r}"):
                    return subprocess.CompletedProcess(argv, 0, "", "")      # 対照は通す
                raise subprocess.TimeoutExpired(argv, timeout)
        with mock.patch("os.path.lexists", lambda path: True):
            bad = vf.separation_probes(self.cfg, "/etc/arh/resume-test", Raising())
        self.assertIn("arh-a：探りを動かせない", bad)

    def test_runner_error_on_a_control_probe_is_reported(self):
        # 対照（自分の作業の場所）の探りで runner が時間切れなら、問題にする（E の軽微）
        class RaisingOwn(ProbeRunner):
            def as_role(self, r, argv, cwd, timeout):
                if argv[2].endswith(f"/{r}"):
                    raise subprocess.TimeoutExpired(argv, timeout)
                return subprocess.CompletedProcess(argv, 1, "", "")
        with mock.patch("os.path.lexists", lambda path: True):
            bad = vf.separation_probes(self.cfg, "/etc/arh/resume-test", RaisingOwn())
        self.assertIn("arh-a：探りを動かせない", bad)
        self.assertIn("arh-f：探りを動かせない", bad)

    def test_missing_target_is_reported(self):
        with mock.patch("os.path.lexists", lambda path: not path.endswith("github-arh-orch.env")):
            bad = vf.separation_probes(self.cfg, "/etc/arh/resume-test", ProbeRunner())
        self.assertIn("探る対象が無い（arh-orch のトークンのファイルを読める）", bad)
        # 設定・道具の場所が無い形でも、文を作る所で落ちない（C の軽微：「が」の後に空白の無い文）
        with mock.patch("os.path.lexists", lambda path: path != "/etc/arh/resume-test"):
            bad = vf.separation_probes(self.cfg, "/etc/arh/resume-test", ProbeRunner())
        self.assertIn("探る対象が無い（設定の場所に書ける）", bad)


if __name__ == "__main__":
    unittest.main()
