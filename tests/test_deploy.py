"""arh.deploy の単体の試験（一時のディレクトリだけ。管理者の権限を使わない）。"""

from __future__ import annotations

import io
import json
import os
import stat
import tempfile
import unittest
from contextlib import redirect_stdout

from arh import deploy as dp
from arh import doctor as dr
from arh.__main__ import main

HERE = os.path.dirname(os.path.abspath(__file__))
PROFILE = os.path.join(HERE, "..", "profiles", "basilisk-cupy", "project.toml")


def tree(root: str) -> dict[str, tuple[int, int, bytes | None]]:
    out = {}
    for d, dirs, files in os.walk(root):
        for name in dirs + files:
            p = os.path.join(d, name)
            st = os.lstat(p)
            data = None
            if stat.S_ISREG(st.st_mode):
                with open(p, "rb") as f:
                    data = f.read()
            out[os.path.relpath(p, root)] = (stat.S_IMODE(st.st_mode), st.st_mtime_ns, data)
    return out


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.prefix = os.path.join(self.tmp.name, "p")
        self.home = os.path.join(self.tmp.name, "claude-home")
        os.makedirs(os.path.join(self.home, "sessions"))

    def run_deploy(self, **kw):
        kw.setdefault("run_doctor", False)
        return dp.deploy(PROFILE, None, self.prefix, claude_home=self.home, home=self.tmp.name + "/h", **kw)

    def conf(self, *parts):
        return os.path.join(self.prefix, "etc/arh/basilisk-cupy", *parts)


class DeployTests(Base):
    def test_first_run_creates_everything(self):
        rep = self.run_deploy()
        self.assertTrue(all(s["ok"] for s in rep["steps"]))
        self.assertEqual([s["step"] for s in rep["steps"]], ["prefix", "inspect", "apply", "verify"])
        with open(self.conf("roles", "c", "settings.json")) as f:
            s = json.load(f)
        self.assertEqual(s["model"], "claude-sonnet-5-5")
        self.assertNotIn("fallbackModel", s)
        self.assertIn("Bash(pkill:*)", s["permissions"]["deny"])
        for r in "abcdefg":
            wd = os.path.join(self.prefix, "srv/arh/basilisk-cupy", r)
            self.assertEqual(stat.S_IMODE(os.stat(wd).st_mode), 0o700)
            self.assertTrue(os.path.isdir(os.path.join(self.prefix, "home", f"arh-{r}", ".claude")))
        self.assertEqual(stat.S_IMODE(os.stat(self.conf("secrets")).st_mode), 0o750)
        self.assertEqual(os.listdir(self.conf("secrets")), [])  # 認証情報は作らない

    def test_role_subset_deploys_only_listed_roles(self):
        # K4（harness #20）：deploy.roles = ["c"] なら、c のほかの役割の設定・作業の場所・ホームを作らない
        local = os.path.join(self.tmp.name, "local.toml")
        with open(local, "w") as f:
            f.write('[deploy]\nroles = ["c"]\n')
        rep = dp.deploy(PROFILE, local, self.prefix, claude_home=self.home, home=self.tmp.name + "/h", run_doctor=False)
        self.assertTrue(all(s["ok"] for s in rep["steps"]), rep["steps"])
        self.assertEqual(os.listdir(self.conf("roles")), ["c"])
        self.assertEqual(os.listdir(os.path.join(self.prefix, "srv/arh/basilisk-cupy")), ["c"])
        self.assertEqual(sorted(os.listdir(os.path.join(self.prefix, "home"))), ["arh-c"])

    def test_second_run_changes_nothing(self):
        self.run_deploy()
        before = tree(self.prefix)
        rep = self.run_deploy()
        self.assertIn("作る 0", rep["steps"][1]["detail"])
        self.assertEqual(before, tree(self.prefix))

    def test_dry_run_writes_nothing(self):
        rep = self.run_deploy(dry_run=True)
        self.assertFalse(os.path.exists(self.prefix))
        self.assertTrue(all(p["state"] == "create" for p in rep["plan"]))

    def test_interrupted_apply_then_rerun_completes(self):
        calls = {"n": 0}

        def flaky(it):
            calls["n"] += 1
            if calls["n"] == 12:
                raise KeyboardInterrupt  # 途中の強制終了の代わり
            dp._create(it)
        with self.assertRaises(KeyboardInterrupt):
            self.run_deploy(create_fn=flaky)
        leftovers = [p for p in tree(self.prefix) if ".arh-tmp-" in p]
        self.assertEqual(leftovers, [])
        rep = self.run_deploy()
        self.assertTrue(all(s["ok"] for s in rep["steps"]))
        self.assertEqual(self.run_deploy()["steps"][1]["detail"], f"作る 0、同じ {len(rep['plan'])}")

    def test_killed_inside_file_write_then_rerun(self):
        # kill -9 で書き込みの途中に止まった状態：目的のファイルは無く、死んだ pid の一時のファイルが残る
        self.run_deploy()
        target = self.conf("roles", "d", "settings.json")
        os.unlink(target)
        dead = 4_000_000
        while dp._ss.pid_alive(dead) is not False:
            dead += 1
        with open(f"{target}.arh-tmp-{dead}", "wb") as f:
            f.write(b"partial")
        rep = self.run_deploy()
        self.assertIn("一時のファイルを 1 個消した", rep["steps"][2]["detail"])
        self.assertFalse(any(".arh-tmp-" in p for p in tree(self.prefix)))
        with open(target) as f:
            self.assertEqual(json.load(f)["model"], "claude-fable-5-2")

    def test_real_sigkill_during_apply_then_rerun(self):
        import subprocess
        import sys
        code = (
            "import os, signal, sys\n"
            f"sys.path.insert(0, {os.path.dirname(HERE)!r})\n"
            "from arh import deploy as dp\n"
            "os.link = lambda *a: os.kill(os.getpid(), signal.SIGKILL)\n"
            f"dp.deploy({PROFILE!r}, None, {self.prefix!r}, claude_home={self.home!r}, home='/nonexistent-h', run_doctor=False)\n"
        )
        p = subprocess.run([sys.executable, "-c", code], capture_output=True, timeout=60)
        self.assertEqual(p.returncode, -9)
        temps = [x for x in tree(self.prefix) if ".arh-tmp-" in x]
        self.assertEqual(len(temps), 1)            # 書きかけの一時のファイルが残っている
        rep = self.run_deploy()
        self.assertTrue(all(s["ok"] for s in rep["steps"]))
        self.assertFalse(any(".arh-tmp-" in x for x in tree(self.prefix)))

    def test_live_temp_file_is_not_removed(self):
        self.run_deploy()
        target = self.conf("roles", "d", "settings.json")
        live = f"{target}.arh-tmp-{os.getpid()}"
        with open(live, "wb") as f:
            f.write(b"in progress")
        self.run_deploy()
        self.assertTrue(os.path.exists(live))  # 生きている pid の物には触れない

    def test_conflicting_file_stops_before_writing(self):
        os.makedirs(self.conf("roles", "a"))
        os.chmod(self.prefix, 0o755)
        with open(self.conf("roles", "a", "settings.json"), "w") as f:
            f.write('{"model": "something-else"}')
        before = tree(self.prefix)
        with self.assertRaises(dp.DeployError) as cm:
            self.run_deploy()
        self.assertEqual(cm.exception.step, "inspect")
        self.assertTrue(any("roles/a/settings.json" in p and "内容が違う" in p for p in cm.exception.problems))
        self.assertEqual(before, tree(self.prefix))  # 何も書いていない

    def test_existing_workdir_with_work_is_kept(self):
        self.run_deploy()
        wd = os.path.join(self.prefix, "srv/arh/basilisk-cupy", "a")
        with open(os.path.join(wd, "uncommitted.txt"), "w") as f:
            f.write("work in progress")
        rep = self.run_deploy()
        self.assertTrue(all(s["ok"] for s in rep["steps"]))
        with open(os.path.join(wd, "uncommitted.txt")) as f:
            self.assertEqual(f.read(), "work in progress")

    def test_wrong_mode_and_symlink_are_conflicts(self):
        self.run_deploy()
        wd = os.path.join(self.prefix, "srv/arh/basilisk-cupy", "b")
        os.chmod(wd, 0o755)
        os.unlink(self.conf("roles", "c", "settings.json"))
        os.symlink("/etc/hostname", self.conf("roles", "c", "settings.json"))
        with self.assertRaises(dp.DeployError) as cm:
            self.run_deploy()
        joined = " ".join(cm.exception.problems)
        self.assertIn("権限が違う", joined)
        self.assertIn("シンボリックリンク", joined)

    def test_file_appearing_after_inspect_is_not_overwritten(self):
        target = {}

        def racer(it):
            if it.kind == "file" and not target:
                target["p"] = it.path
                with open(it.path, "w") as f:
                    f.write("someone else")
            dp._create(it)
        with self.assertRaises(dp.DeployError) as cm:
            self.run_deploy(create_fn=racer)
        self.assertEqual(cm.exception.step, "apply")
        with open(target["p"]) as f:
            self.assertEqual(f.read(), "someone else")

    def test_preflight_failure_stops(self):
        fake = lambda *a, **k: [dr.Check("gpu", dr.FAIL, "0 枚")]  # noqa: E731
        with self.assertRaises(dp.DeployError) as cm:
            self.run_deploy(run_doctor=True, doctor_fn=fake)
        self.assertEqual(cm.exception.step, "preflight")
        self.assertFalse(os.path.exists(self.prefix))

    def test_report_has_no_absolute_prefix(self):
        rep = self.run_deploy()
        self.assertNotIn(self.tmp.name, json.dumps(rep, ensure_ascii=False))


class Layout06Tests(Base):
    """#37・PR #39：設計 0.6 の配置、deny、初期の記録（C・E の判定 PR #39）。"""

    def state(self, *p):
        return os.path.join(self.prefix, "var/lib/arh/basilisk-cupy", *p)

    def test_lock_files_and_role_places(self):
        self.run_deploy()
        for name in ["dispatch", "gpu"] + [f"role-{r}" for r in ("a", "b", "c", "d", "e", "f", "g")]:
            st = os.stat(self.state("locks", name))
            self.assertEqual((stat.S_ISREG(st.st_mode), stat.S_IMODE(st.st_mode)), (True, 0o644), name)
        self.assertEqual(stat.S_IMODE(os.stat(self.state("locks")).st_mode), 0o755)
        self.assertEqual(stat.S_IMODE(os.stat(self.state("a", "out")).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(self.state("a", "jobs")).st_mode), 0o755)   # 判定も読む
        with open(self.state("a", "record.json")) as f:
            self.assertEqual(json.load(f), {"status": "initial"})

    def test_deny_matches_dispatch_detection(self):
        from arh import dispatch as dispatch_
        deny = set(dp.role_settings({"model": "m"})["permissions"]["deny"])
        self.assertTrue(set(dispatch_.FORBIDDEN_TOOLS) <= deny)
        for pre in dispatch_.FORBIDDEN_TOOL_PREFIXES:
            self.assertIn(pre.rstrip("_"), deny)
        self.assertTrue(set(dispatch_.DENY_SKILLS) <= deny)
        self.assertTrue({"Bash(pkill:*)", "Bash(killall:*)"} <= deny)
        self.run_deploy()
        with open(os.path.join(self.prefix, "etc/arh/basilisk-cupy/roles/a/settings.json")) as f:
            self.assertEqual(set(json.load(f)["permissions"]["deny"]), deny)

    def test_initial_record_content_not_compared_but_mode_is(self):
        self.run_deploy()
        with open(self.state("a", "record.json"), "w") as f:          # 役割が動いて記録が変わった
            f.write('{"status": "ended"}\n')
        rep = self.run_deploy()
        self.assertTrue(all(s["ok"] for s in rep["steps"]))
        with open(self.state("a", "record.json")) as f:
            self.assertEqual(json.load(f), {"status": "ended"})          # 上書きしない
        os.chmod(self.state("a", "record.json"), 0o666)
        with self.assertRaises(dp.DeployError):                          # 権限は確かめる
            self.run_deploy()

    def test_new_role_place_is_created_not_lost(self):
        import shutil
        self.run_deploy()
        shutil.rmtree(self.state("a"))                                     # 役割の場所が無い = 新しい役割
        rep = self.run_deploy()
        self.assertTrue(all(s["ok"] for s in rep["steps"]))
        with open(self.state("a", "record.json")) as f:
            self.assertEqual(json.load(f), {"status": "initial"})

    def test_lost_record_after_deploy_is_not_recreated(self):
        self.run_deploy()
        os.unlink(self.state("a", "record.json"))
        with self.assertRaises(dp.DeployError) as cm:
            self.run_deploy()
        self.assertTrue(any("失われている" in p for p in cm.exception.problems))
        self.assertFalse(os.path.exists(self.state("a", "record.json")))


class ReviewCasesTests(Base):
    """C の判定（PR #16、38cfb11）。"""

    def test_sigkill_between_dir_mkdir_and_chmod_then_rerun(self):
        import signal
        import subprocess
        import sys
        code = (
            "import os, signal, sys\n"
            f"sys.path.insert(0, {os.path.dirname(HERE)!r})\n"
            "from arh import deploy as dp\n"
            "real = os.chmod\n"
            "def chmod(p, m, *a, **k):\n"
            "    if os.path.basename(str(p)) == f'locks.arh-tmp-{os.getpid()}' and m == 0o755:\n"
            "        os.kill(os.getpid(), signal.SIGKILL)\n"
            "    return real(p, m, *a, **k)\n"
            "os.chmod = chmod\n"
            f"dp.deploy({PROFILE!r}, None, {self.prefix!r}, claude_home={self.home!r}, home='/nonexistent-h', run_doctor=False)\n"
        )
        p = subprocess.run([sys.executable, "-c", code], capture_output=True, timeout=60)
        self.assertEqual(p.returncode, -signal.SIGKILL)
        self.assertTrue(any(".arh-tmp-" in x for x in tree(self.prefix)))    # 一時の名前のディレクトリが残る
        self.assertFalse(os.path.exists(os.path.join(self.prefix, "var/lib/arh/basilisk-cupy/locks")))
        rep = self.run_deploy()
        self.assertTrue(all(s["ok"] for s in rep["steps"]))
        self.assertFalse(any(".arh-tmp-" in x for x in tree(self.prefix)))
        st = os.stat(os.path.join(self.prefix, "var/lib/arh/basilisk-cupy/locks"))
        self.assertEqual(stat.S_IMODE(st.st_mode), 0o755)      # 設計 0.6：鍵のディレクトリは 0755

    def test_intermediate_symlink_is_conflict_and_nothing_written_outside(self):
        outside = os.path.join(self.tmp.name, "outside")
        os.makedirs(outside)
        os.makedirs(self.prefix)
        os.symlink(outside, os.path.join(self.prefix, "srv"))
        with self.assertRaises(dp.DeployError) as cm:
            self.run_deploy()
        self.assertEqual(cm.exception.step, "inspect")
        self.assertTrue(any("シンボリックリンク" in p for p in cm.exception.problems))
        self.assertEqual(os.listdir(outside), [])

    def test_unreadable_registry_stops_at_prefix(self):
        wd = os.path.join(self.tmp.name, "live-work")
        os.makedirs(wd)
        with open(os.path.join(self.home, "sessions", "1.json"), "w") as f:
            json.dump({"sessionId": "x", "cwd": wd, "status": "idle"}, f)    # pid が無い
        with self.assertRaises(dp.DeployError) as cm:
            dp.deploy(PROFILE, None, os.path.join(wd, "p"), claude_home=self.home, run_doctor=False)
        self.assertEqual(cm.exception.step, "prefix")
        with open(os.path.join(self.home, "sessions", "1.json"), "w") as f:
            f.write("{")
        self.assertTrue(dp.check_prefix(os.path.join(self.tmp.name, "elsewhere"), self.home))

    def test_dir_appearing_after_inspect(self):
        made = {}

        def racer(it):
            if it.kind == "dir" and not made:
                made["p"] = it.path
                os.mkdir(it.path)
            dp._create(it)
        with self.assertRaises(dp.DeployError) as cm:
            self.run_deploy(create_fn=racer)
        self.assertEqual(cm.exception.step, "apply")


class SingleEntryTests(Base):
    """R-DEP-10：全ての段を報告し、未実装を黙って飛ばさない。R-DEP-6・9：全て PASS でなければ開始しない。"""

    def test_all_stages_reported_and_not_implemented_listed(self):
        rep = self.run_deploy()
        self.assertEqual([x["stage"] for x in rep["stages"]],
                         ["preflight", "dependencies", "os-users", "repositories", "layout", "auth",
                          "scheduling", "verification", "start"])
        # 開始の段は条件の結果なので「未実装」に数えない（#128）。条件を満たさないので開始しない（SKIPPED）
        self.assertEqual(rep["not_implemented"], ["dependencies", "os-users", "repositories", "scheduling"])
        start = {x["stage"]: x for x in rep["stages"]}["start"]
        self.assertEqual(start["status"], "skipped")
        self.assertEqual({x["stage"]: x["status"] for x in rep["stages"]}["layout"], "done")
        self.assertFalse(rep["research_started"])
        self.assertFalse(rep["ready_to_start"])

    def test_verification_items_and_states(self):
        rep = self.run_deploy()   # 前提の確認を省いた
        v = {x["item"]: x["result"] for x in rep["verification"]}
        self.assertEqual(set(v), {"a-versions", "b-auth", "c-separation", "d-models", "e-research-tests",
                                  "f-reproduction", "g-permissions"})
        self.assertTrue(all(r == "NOT RUN" for r in v.values()))
        self.assertIn("研究を開始しない", rep["decision"])

    def fake_checks(self, auth=dr.PASS, github=True, version=dr.PASS):
        cs = [dr.Check("claude:version", version, "x"), dr.Check("claude:auth", auth, "x")]
        if github:
            cs.append(dr.Check("github:auth", dr.PASS, "x"))
        return lambda *a, **k: cs

    def test_versions_fail_when_unpinned_and_pass_with_exceptions(self):
        rep = self.run_deploy(run_doctor=True, doctor_fn=self.fake_checks())
        v = {x["item"]: x for x in rep["verification"]}
        self.assertEqual(v["a-versions"]["result"], "FAIL")       # プロファイルは未固定
        self.assertEqual(v["b-auth"]["result"], "NOT RUN")     # (b) は利用者ごとの確かめ（--system の 1 つの入口だけ。#128）
        local = os.path.join(self.tmp.name, "local.toml")
        with open(local, "w") as f:
            f.write('[dependencies]\nclaude_code = "9.9.9"\n'
                    '[dependencies.pin_exceptions]\n'
                    '"dependencies.reference_solver" = "取得元が未記録"\n')
            for r in ("impl", "audit", "qa", "design"):
                f.write(f'[runtimes.{r}]\nrequirements = "requirements.lock"\n')
        rep = dp.deploy(PROFILE, local, self.prefix + "-2", claude_home=self.home, home=self.tmp.name + "/h",
                        run_doctor=True, doctor_fn=self.fake_checks())   # 設定が違うので別の展開先
        v = {x["item"]: x for x in rep["verification"]}
        self.assertEqual(v["a-versions"]["result"], "PASS")
        self.assertIn("例外 1 件", v["a-versions"]["detail"])
        self.assertFalse(rep["ready_to_start"])                   # ほかの項目が NOT RUN

    def test_auth_missing_when_offline(self):
        rep = self.run_deploy(run_doctor=True, doctor_fn=self.fake_checks(github=False))
        v = {x["item"]: x["result"] for x in rep["verification"]}
        self.assertEqual(v["b-auth"], "NOT RUN")      # (b) は root の認証を見ない：--prefix では流さない（#128）
        with self.assertRaises(dp.DeployError) as cm:       # 認証の FAIL は前提の確認の段で止まる
            self.run_deploy(run_doctor=True, doctor_fn=self.fake_checks(auth=dr.FAIL))
        self.assertEqual(cm.exception.step, "preflight")

    def test_bad_pin_exception_reason_rejected(self):
        local = os.path.join(self.tmp.name, "local.toml")
        with open(local, "w") as f:
            f.write('[dependencies.pin_exceptions]\n"dependencies.reference_solver" = ""\n')
        from arh import config
        with self.assertRaises(config.ConfigError):
            config.load(PROFILE, local)


class QaCases46b288fTests(Base):
    """E の判定（PR #16、46b288f）。"""

    def local(self, text):
        p = os.path.join(self.tmp.name, "local.toml")
        with open(p, "w") as f:
            f.write(text)
        return p

    def test_shared_or_bad_workdir_rejected_by_config(self):
        from arh import config
        for text in ('[roles.c]\nworkdir = "a"\n', '[roles.c]\nworkdir = "."\n', '[roles.c]\nworkdir = ""\n',
                     '[roles.c]\nworkdir = "x/../b"\n',
                     f'[deploy]\nstate = "{"/srv/arh/basilisk-cupy"}"\n',
                     f'[deploy]\nstate = "{"/srv/arh/basilisk-cupy/state"}"\n'):
            with self.assertRaises(config.ConfigError, msg=text):
                config.load(PROFILE, self.local(text))

    def test_shared_workdir_via_cli_writes_nothing_and_no_path(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["deploy", "--profile", PROFILE, "--local", self.local('[roles.c]\nworkdir = "a"\n'),
                         "--prefix", self.prefix, "--skip-doctor", "--claude-home", self.home])
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out.getvalue())["failed_step"], "config")
        self.assertNotIn(self.tmp.name, out.getvalue())
        self.assertFalse(os.path.exists(self.prefix))

    def test_plan_conflict_stops_before_writing(self):
        from arh import config
        cfg = config.load(PROFILE, None)
        cfg["roles"]["c"]["workdir"] = "a"      # 設定の検証を通らない形を直接に作る
        items = dp.plan(cfg, self.prefix, PROFILE, None)
        self.assertTrue(any("同じ場所" in p for p in dp.plan_conflicts(items, self.prefix)))
        cfg["roles"]["c"]["workdir"] = "a/c"
        items = dp.plan(cfg, self.prefix, PROFILE, None)
        self.assertTrue(any("ほかの役割の作業の場所の中" in p for p in dp.plan_conflicts(items, self.prefix)))

    def test_parent_modes_fixed_under_umask(self):
        for mask in (0o077, 0o002):
            prefix = os.path.join(self.tmp.name, f"p{mask:o}")
            old = os.umask(mask)
            try:
                dp.deploy(PROFILE, None, prefix, claude_home=self.home, home=self.tmp.name + "/h", run_doctor=False)
            finally:
                os.umask(old)
            for rel in ("etc", "etc/arh", "home", "srv", "srv/arh", "var", "var/lib", "var/lib/arh"):
                self.assertEqual(stat.S_IMODE(os.stat(os.path.join(prefix, rel)).st_mode), 0o755, (mask, rel))

    def test_disk_full_reports_without_absolute_path(self):
        import errno

        def full(it):
            raise OSError(errno.ENOSPC, "No space left", it.path)
        with self.assertRaises(dp.DeployError) as cm:
            self.run_deploy(create_fn=full)
        self.assertNotIn(self.tmp.name, " ".join(cm.exception.problems))
        self.assertIn("ENOSPC", " ".join(cm.exception.problems))

    def test_live_session_without_cwd_or_huge_pid_stops(self):
        with open(os.path.join(self.home, "sessions", "1.json"), "w") as f:
            json.dump({"pid": os.getpid(), "sessionId": "x", "status": "idle"}, f)       # cwd が無い
        self.assertTrue(any("作業の場所の分からない" in p for p in dp.check_prefix(self.prefix, self.home)))
        with open(os.path.join(self.home, "sessions", "1.json"), "w") as f:
            json.dump({"pid": 10 ** 30, "sessionId": "x", "cwd": "/x", "status": "idle"}, f)
        self.assertTrue(any("確かめられない" in p for p in dp.check_prefix(self.prefix, self.home)))

    def test_preflight_unknown_stops(self):
        fake = lambda *a, **k: [dr.Check("existing-environment", dr.UNKNOWN, "x")]  # noqa: E731
        with self.assertRaises(dp.DeployError) as cm:
            self.run_deploy(run_doctor=True, doctor_fn=fake)
        self.assertEqual(cm.exception.step, "preflight")
        self.assertFalse(os.path.exists(self.prefix))

    def test_verify_mismatch_stops(self):
        def wrong_mode(it):
            dp._create(it)
            if it.kind == "dir" and it.note == "役割の作業の場所":
                os.chmod(it.path, 0o755)        # 作った後に権限が違う
        with self.assertRaises(dp.DeployError) as cm:
            self.run_deploy(create_fn=wrong_mode)
        self.assertEqual(cm.exception.step, "verify")

    def test_role_settings_allow_only_when_given(self):
        # #128 S3d：allow のある役割だけ permissions.allow を書く。無い役割の生成物は前と同じ（鍵が無い）
        self.assertNotIn("allow", dp.role_settings({"model": "claude-opus-5-5"})["permissions"])
        self.assertNotIn("allow", dp.role_settings({"model": "claude-opus-5-5", "allow": []})["permissions"])
        s = dp.role_settings({"model": "claude-opus-5-5", "allow": ["Bash(gh issue view:*)"]})
        self.assertEqual(s["permissions"]["allow"], ["Bash(gh issue view:*)"])
        # E の #151 の重要 1（D3）：試験用のプロファイルの a・f の一覧が、全て・順序のまま書かれる（切り詰めない）
        import tomllib
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "profiles", "resume-test",
                               "project.toml"), "rb") as f:
            roles = tomllib.load(f)["roles"]
        for r in ("a", "f"):
            self.assertEqual(len(roles[r]["allow"]), 4)
            self.assertEqual(dp.role_settings(roles[r])["permissions"]["allow"], roles[r]["allow"])
        self.assertIn("Bash(pkill:*)", s["permissions"]["deny"])        # deny は変わらない

    def test_role_settings_deny_killall_and_pkill(self):
        s = dp.role_settings({"model": "claude-opus-5-5"})
        self.assertIn("Bash(killall:*)", s["permissions"]["deny"])
        self.assertIn("Bash(pkill:*)", s["permissions"]["deny"])


class PrefixTests(Base):
    def test_rejects_unsafe_prefixes(self):
        self.assertTrue(dp.check_prefix("relative/path", self.home))
        self.assertTrue(dp.check_prefix("/", self.home))
        self.assertTrue(any("~/.claude" in p for p in dp.check_prefix(os.path.join(self.home, "x"), self.home)))
        h = os.path.join(self.tmp.name, "h")
        os.makedirs(h)
        self.assertTrue(any("ホーム" in p for p in dp.check_prefix(self.tmp.name, self.home, home=h)))

    def test_rejects_live_session_workdir(self):
        wd = os.path.join(self.tmp.name, "research-work")
        os.makedirs(wd)
        with open(os.path.join(self.home, "sessions", "1.json"), "w") as f:
            json.dump({"pid": os.getpid(), "sessionId": "x", "cwd": wd, "status": "idle"}, f)
        self.assertTrue(any("生きているセッション" in p for p in dp.check_prefix(wd, self.home)))
        self.assertTrue(any("生きているセッション" in p for p in dp.check_prefix(self.tmp.name + "/research-work/sub", self.home)))
        self.assertEqual(dp.check_prefix(os.path.join(self.tmp.name, "elsewhere"), self.home), [])

    def test_prefix_failure_writes_nothing(self):
        bad = os.path.join(self.home, "inside")
        with self.assertRaises(dp.DeployError) as cm:
            dp.deploy(PROFILE, None, bad, claude_home=self.home, run_doctor=False)
        self.assertEqual(cm.exception.step, "prefix")
        self.assertFalse(os.path.exists(bad))


class CliTests(Base):
    def test_cli(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["deploy", "--profile", PROFILE, "--prefix", self.prefix, "--skip-doctor",
                         "--claude-home", self.home])
        self.assertEqual(code, 3)   # 展開は済んだが、未実装の段と PASS でない確認があるので研究を開始しない
        self.assertFalse(json.loads(out.getvalue())["research_started"])
        os.chmod(os.path.join(self.prefix, "srv/arh/basilisk-cupy", "a"), 0o777)
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["deploy", "--profile", PROFILE, "--prefix", self.prefix, "--skip-doctor",
                         "--claude-home", self.home])
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out.getvalue())["failed_step"], "inspect")


if __name__ == "__main__":
    unittest.main()
