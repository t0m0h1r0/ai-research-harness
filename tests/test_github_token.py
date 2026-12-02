"""GitHub のトークンを判定・役割の unit に渡す形（#128 の案 A）の試験。全て一時の場所と偽物だけ（本物の systemd・gh に届かない）。

- unit：判定の unit と役割の drop-in が、root の所有の <config>/secrets/github-<利用者>.env を EnvironmentFile で読む。
- 判定（--require-github-token）：GH_TOKEN が無い・空なら、キューを読まずに全ての役割を不明にし、理由を知らせに書く。
- 役割の開始の段（role-record start）：トークンのファイルの形を lstat だけで見て、違えば起動を拒み、理由を知らせに書く。
- トークンの値（目印）は、道具の出力・記録・知らせ・unit の文に出ない。
"""
import io
import json
import os
import stat
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from arh import admin as ad  # noqa: E402
from arh import config  # noqa: E402
from arh import dispatch as dp  # noqa: E402
from tests_helpers_token import MARK, fake_token_file  # noqa: E402

PROFILE = os.path.join(HERE, "..", "profiles", "basilisk-cupy", "project.toml")
ROOT = os.geteuid() == 0


class UnitTextTests(unittest.TestCase):
    def setUp(self):
        self.cfg = config.load(PROFILE)
        self.conf = self.cfg["deploy"]["config"]

    def test_dispatch_unit_reads_orch_token_and_requires_it(self):
        texts = ad.scheduling_texts(self.cfg, python="/usr/bin/python3", tool="/opt/t")
        svc = texts[f"{ad.UNIT_DIR}/arh-dispatch.service"]
        self.assertIn(f"EnvironmentFile=-{self.conf}/secrets/github-arh-orch.env\n", svc)
        exec_line = next(l for l in svc.splitlines() if l.startswith("ExecStart="))
        self.assertIn("--require-github-token", exec_line)
        self.assertNotIn("GH_TOKEN=", svc)                                   # 値を unit に書かない

    def test_role_dropin_reads_only_its_own_token(self):
        for r in self.cfg["roles"]:
            with self.subTest(role=r):
                t = ad.dropin_text(self.cfg, r)
                envs = [l for l in t.splitlines() if l.startswith("EnvironmentFile=")]
                self.assertEqual(envs, [f"EnvironmentFile=-{self.conf}/secrets/github-arh-{r}.env"])
                self.assertNotIn("github-arh-orch", t)                       # 判定のトークンを役割に渡さない

    def test_token_file_is_under_root_owned_config(self):
        self.assertEqual(ad.token_file(self.cfg, "arh-a"), f"{self.conf}/secrets/github-arh-a.env")


@unittest.skipUnless(ROOT, "root だけ（所有の root と、ほかの利用者の所有を作るため）")
class TokenFileShapeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.p = fake_token_file(self.tmp.name)

    def test_correct_shape_passes(self):
        self.assertIsNone(dp.token_file_problem(self.p))

    def test_each_wrong_shape_is_refused(self):
        def missing(p): os.unlink(p)
        def link(p):
            other = p + ".other"
            os.rename(p, other)
            os.symlink(other, p)
        def directory(p): os.unlink(p); os.mkdir(p)
        def fifo(p): os.unlink(p); os.mkfifo(p, 0o600)
        def owner(p): os.chown(p, 65534, -1)
        def mode(m): return lambda p: os.chmod(p, m)
        def empty(p): open(p, "w").close(); os.chmod(p, 0o600)
        def parent_owner(p): os.chown(os.path.dirname(p), 65534, -1)
        def parent_writable(p): os.chmod(os.path.dirname(p), 0o770)
        def grand_writable(p): os.chmod(os.path.dirname(os.path.dirname(p)), 0o777)
        for name, f in (("missing", missing), ("link", link), ("dir", directory), ("fifo", fifo), ("owner", owner),
                        ("0640", mode(0o640)), ("0644", mode(0o644)), ("0700", mode(0o700)), ("0400", mode(0o400)),
                        ("empty", empty), ("parent-owner", parent_owner), ("parent-writable", parent_writable),
                        ("grandparent-writable", grand_writable)):
            with self.subTest(shape=name):
                tmp = tempfile.TemporaryDirectory()
                self.addCleanup(tmp.cleanup)
                p = fake_token_file(tmp.name)
                f(p)
                why = dp.token_file_problem(p)
                self.assertIsNotNone(why)
                if name == "link":
                    self.assertIn("リンク", why)                               # 理由も正しく（リンクと分かる）
                self.assertNotIn(MARK, why)
                self.assertNotIn(tmp.name, why)                              # パスも出さない

    def test_check_does_not_read_contents(self):
        real_open = open
        with mock.patch("builtins.open", side_effect=AssertionError("中身を開いた")), \
                mock.patch.object(dp.os, "open", side_effect=AssertionError("中身を開いた")):
            self.assertIsNone(dp.token_file_problem(self.p))
        del real_open


@unittest.skipUnless(ROOT, "root だけ")
class RecordStartTokenTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.paths = dp.Paths(os.path.join(self.tmp.name, "state"))
        os.makedirs(os.path.join(self.paths.state, "dispatch"))
        dp.record_init(self.paths, "a", 1000.0)
        self.tok = fake_token_file(self.tmp.name)

    def files_text(self):
        out = []
        for d, _, fs in os.walk(self.paths.state):
            for f in fs:
                with open(os.path.join(d, f), errors="replace") as fh:
                    out.append(fh.read())
        return "\n".join(out)

    def test_good_token_file_starts_and_no_value_is_written(self):
        rec = dp.record_start(self.paths, "a", "inv1", 2000.0, token_path=self.tok, anomaly_role="f",
                              env={"GH_TOKEN": MARK})
        self.assertEqual(rec["status"], "running")
        self.assertNotIn(MARK, self.files_text())

    def test_token_not_in_environment_refuses(self):
        # ファイルの形は正しいが、systemd が GH_TOKEN を環境に入れなかった（中身の行の形が違う）：止めて記録（C の要修正）
        for env in ({}, {"GH_TOKEN": ""}, {"GH_TOKEN": " \t "}, {"OTHER": "x"}):   # 空白だけも（E の軽微）
            with self.subTest(env=env):
                with self.assertRaises(dp.RecordError) as cm:
                    dp.record_start(self.paths, "a", "inv1", 2000.0, token_path=self.tok, anomaly_role="f", env=env)
                self.assertIn("環境に入らなかった", str(cm.exception))
        rec = dp.record_start(self.paths, "a", "inv2", 2000.0, token_path=self.tok, env={"GH_TOKEN": MARK})
        self.assertEqual(rec["status"], "running")
        self.assertNotIn(MARK, self.files_text())

    def test_default_env_is_the_real_one(self):
        # env を渡さない呼び出しでも、本物の環境で確かめる（黙って飛ばさない：E の重要）
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(dp.RecordError):
                dp.record_start(self.paths, "a", "inv1", 2000.0, token_path=self.tok)

    def test_cli_role_record_start_refuses_without_token_in_environment(self):
        # 本番の呼び出し点（role-record start の CLI）が環境を渡していることを守る（E の重要）
        from arh import __main__ as m
        args = ["role-record", "start", "a", "--profile", PROFILE, "--state", self.paths.state]
        env = {k: v for k, v in os.environ.items() if k != "GH_TOKEN"}
        env["INVOCATION_ID"] = "0123abcd"
        with mock.patch.dict(os.environ, env, clear=True), mock.patch("arh.admin.token_file", lambda c, u: self.tok), \
                mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            self.assertEqual(m.main(args), 1)
        self.assertIn("環境に入らなかった", err.getvalue())
        with mock.patch.dict(os.environ, {**env, "GH_TOKEN": MARK}, clear=True), \
                mock.patch("arh.admin.token_file", lambda c, u: self.tok):
            self.assertEqual(m.main(args), 0)
        self.assertNotIn(MARK, self.files_text())

    def test_bad_token_file_refuses_and_records_reason(self):
        os.chmod(self.tok, 0o644)
        with self.assertRaises(dp.RecordError) as cm:
            dp.record_start(self.paths, "a", "inv1", 2000.0, token_path=self.tok, anomaly_role="f")
        self.assertIn("0600", str(cm.exception))
        with open(self.paths.role_record("a")) as f:
            self.assertEqual(json.load(f)["status"], "initial")              # 記録は変えない（起動しない）
        with open(self.paths.notifications()) as f:
            note = json.loads(f.read().splitlines()[-1])
        self.assertEqual((note["kind"], note["role"], note["notify"]), ("github-token-file", "a", "f"))
        self.assertNotIn(MARK, self.files_text())


class DispatchRequireTokenTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.paths = dp.Paths(self.tmp.name)

    def test_missing_or_empty_token_refuses_and_notifies(self):
        for env in ({}, {"GH_TOKEN": ""}, {"GH_TOKEN": "  "}):
            with self.subTest(env=env):
                rep = dp.github_token_refusal(self.paths, env, 3000.0, "f")
                self.assertIn("トークンが無い", rep["refused"])
                self.assertEqual(rep["launched"], [])
        with open(self.paths.notifications()) as f:
            kinds = [json.loads(l)["kind"] for l in f]
        self.assertEqual(kinds, ["github-token-missing"] * 3)

    def test_present_token_passes_and_is_not_echoed(self):
        self.assertIsNone(dp.github_token_refusal(self.paths, {"GH_TOKEN": MARK}, 3000.0))
        self.assertFalse(os.path.exists(self.paths.notifications()))

    def test_cli_refuses_before_reading_the_queue(self):
        from arh import __main__ as m
        from arh import queue as q
        state = os.path.join(self.tmp.name, "st")
        os.makedirs(state)
        env = {k: v for k, v in os.environ.items() if k != "GH_TOKEN"}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(q, "fetch_gh", side_effect=AssertionError("キューを読んだ")), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            rc = m.main(["dispatch", "--profile", PROFILE, "--state", state, "--no-lease", "--require-github-token"])
        self.assertEqual(rc, 3)
        self.assertIn("github-token-missing", out.getvalue())

    def test_cli_with_token_goes_on_to_read_the_queue(self):
        # トークンがあれば、止めずにキューの読み取りへ進む（読み取りは偽物で止める）。値は出力に出さない
        from arh import __main__ as m
        from arh import queue as q
        state = os.path.join(self.tmp.name, "st2")
        os.makedirs(state)

        class Reached(Exception):
            pass
        with mock.patch.dict(os.environ, {"GH_TOKEN": MARK}), \
                mock.patch.object(q, "read_all", side_effect=Reached()), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            with self.assertRaises(Reached):
                m.main(["dispatch", "--profile", PROFILE, "--state", state, "--no-lease", "--require-github-token"])
        self.assertNotIn(MARK, out.getvalue())
        self.assertFalse(os.path.exists(os.path.join(state, "dispatch", "notifications.jsonl")))

if __name__ == "__main__":
    unittest.main()
