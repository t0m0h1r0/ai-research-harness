"""arh.doctor の単体の試験（合成の環境：一時のディレクトリと、偽の PATH の道具）。"""

from __future__ import annotations

import io
import json
import os
import stat
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

from arh import doctor as dr
from arh.__main__ import main

HERE = os.path.dirname(os.path.abspath(__file__))
PROFILE = os.path.join(HERE, "..", "profiles", "basilisk-cupy", "project.toml")
SECRET_EMAIL = "someone" + "@" + "example.org"   # 合成の値は実行時に組み立てる
SECRET_ACCOUNT = "secret-account-name"
SECRET_TOKEN = "gh" + "o_" + "Z" * 36

GOOD = {
    "claude": f"""case "$1 $2" in
  "--version "*) echo "9.9.9 (Claude Code)";;
  "auth status") echo '{{"loggedIn": true, "authMethod": "claude.ai", "loginExpiresAt": "2030-01-01T00:00:00Z", "email": "{SECRET_EMAIL}", "orgId": "org-1"}}';;
esac""",
    "gh": f"""case "$1 $2" in
  "--version "*) echo "gh version 2.46.0";;
  "auth status") echo "Logged in to github.com account {SECRET_ACCOUNT}"; echo "  - Token: gho_****"; echo "  - Token scopes: 'gist', 'read:org', 'repo'";;
  api*) echo true;;
esac""",
    "git": 'echo "git version 2.47.3"',
    "systemctl": 'echo "systemd 257 (257.13)"',
    "flock": 'echo "flock from util-linux 2.41"',
    "nvidia-smi": 'echo "GPU 0: Example GPU (UUID: GPU-x)"',
    "systemd-detect-virt": "echo lxc",
}


class Env:
    def __init__(self, tools=None, gpus=1, claude_pin="9.9.9", cpu=1):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.bin = os.path.join(self.root, "bin")
        os.makedirs(self.bin)
        for name, body in {**GOOD, **(tools or {})}.items():
            if body is None:
                continue
            p = os.path.join(self.bin, name)
            with open(p, "w") as f:
                f.write("#!/bin/sh\n" + body + "\n")
            os.chmod(p, 0o755)
        self.deploy = os.path.join(self.root, "srv")
        self.home = os.path.join(self.root, "claude-home")
        os.makedirs(os.path.join(self.home, "sessions"))
        self.local = os.path.join(self.root, "local.toml")
        with open(self.local, "w") as f:
            f.write(f'[deploy]\nroot = "{self.deploy}"\n[resources]\ncpu_cores_max = {cpu}\ngpus = {gpus}\n'
                    f'[dependencies]\nclaude_code = "{claude_pin}"\n')
        if gpus == 0:
            with open(self.local, "a") as f:
                f.write('[roles.a]\ngpu = false\n[roles.c]\ngpu = false\n[roles.e]\ngpu = false\n')
        self.patch = mock.patch.dict(os.environ, {"PATH": self.bin})

    def __enter__(self):
        self.patch.start()
        return self

    def __exit__(self, *a):
        self.patch.stop()
        self.tmp.cleanup()

    def run(self, procs=(), profile=PROFILE, local="default", read=None):
        local = self.local if local == "default" else local
        kw = {"read": read} if read else {}
        return {c.name: c for c in dr.run_all(profile, local, claude_home=self.home, procs=list(procs), **kw)}


def res(checks, name):
    return checks[name].result


class ReviewCasesTests(unittest.TestCase):
    """C の判定（PR #15、bb0ec52）。"""

    def fake(self, code=0, out="", timeout=False):
        import subprocess

        def run(argv, **k):
            if timeout:
                raise subprocess.TimeoutExpired(argv, 1)
            return subprocess.CompletedProcess(argv, code, out, "")
        return run

    def test_tool_that_cannot_run_is_not_pass(self):
        with mock.patch.object(dr.shutil, "which", return_value="/x/git"):
            self.assertEqual(dr.check_command("git", self.fake(timeout=True), ["--version"]).result, dr.UNKNOWN)
            c = dr.check_command("git", self.fake(code=127, out="libfoo.so.2.34: cannot open"), ["--version"])
            self.assertEqual(c.result, dr.FAIL)
            self.assertNotIn("2.34", c.detail)
            self.assertEqual(dr.check_claude_version(self.fake(code=1, out="1.2.3"), "1.2.3").result, dr.FAIL)
            self.assertEqual(dr.check_claude_version(self.fake(timeout=True), "1.2.3").result, dr.UNKNOWN)
            self.assertEqual(dr.check_gpu(self.fake(code=9, out="GPU 0: x"), 1).result, dr.FAIL)
            self.assertEqual(dr.check_gpu(self.fake(timeout=True), 1).result, dr.UNKNOWN)

    def test_unreadable_registry_is_unknown(self):
        with tempfile.TemporaryDirectory() as home:
            os.makedirs(os.path.join(home, "sessions"))
            with open(os.path.join(home, "sessions", "1.json"), "w") as f:
                f.write("{")
            self.assertEqual(dr.check_existing_env([], home).result, dr.UNKNOWN)
            with open(os.path.join(home, "sessions", "1.json"), "w") as f:
                json.dump({"sessionId": "x", "status": "idle"}, f)       # pid が無い
            self.assertEqual(dr.check_existing_env([], home).result, dr.UNKNOWN)

    def test_missing_home_new_host_vs_wrong_argument(self):
        missing = "/nonexistent/claude-home"
        self.assertEqual(dr.check_existing_env([], missing, explicit_home=False).result, dr.PASS)
        self.assertEqual(dr.check_existing_env([], missing, explicit_home=True).result, dr.UNKNOWN)
        with tempfile.TemporaryDirectory() as home:
            self.assertEqual(dr.check_existing_env([], home).result, dr.PASS)   # sessions が無い


class QaCases298610bTests(unittest.TestCase):
    """E の判定（PR #15、298610b）。"""

    def test_config_error_output_has_no_path_or_values(self):
        with Env() as e:
            secret_key = "someone" + "@" + "example.org"
            with open(e.local, "a") as f:
                f.write(f'[unknown_table]\nx = 1\n[project]\n"{secret_key}" = "v"\n')
            c = e.run()["config"]
            self.assertEqual(c.result, dr.FAIL)
            text = json.dumps(c.to_dict(), ensure_ascii=False)
            self.assertNotIn(e.root, text)
            self.assertNotIn(secret_key, text)
            self.assertIn("ローカルの上書き", text)

    def test_broken_toml_local_reports_and_continues(self):
        with Env() as e:
            with open(e.local, "w") as f:
                f.write("[[[broken")
            cs = e.run()
            self.assertEqual(cs["config"].result, dr.FAIL)
            self.assertIn("python", cs)                          # 残りの検査も報告される

    def test_unreadable_sessions_dir_is_unknown(self):
        with Env() as e:
            real_listdir = os.listdir

            def deny(path):
                if str(path).endswith("sessions"):
                    raise PermissionError
                return real_listdir(path)
            with mock.patch.object(dr.os, "listdir", deny):
                self.assertEqual(dr.check_existing_env([], e.home).result, dr.UNKNOWN)
            real_stat = os.stat

            def deny_stat(path, *a, **k):
                if str(path).endswith("sessions"):
                    raise PermissionError
                return real_stat(path, *a, **k)
            with mock.patch.object(dr.os, "stat", deny_stat):
                self.assertEqual(dr.check_existing_env([], e.home).result, dr.UNKNOWN)

    def test_huge_pid_in_registry_is_unknown_not_crash(self):
        with Env() as e:
            with open(os.path.join(e.home, "sessions", "1.json"), "w") as f:
                json.dump({"pid": 10 ** 30, "sessionId": "x", "status": "idle"}, f)
            self.assertEqual(e.run()["existing-environment"].result, dr.UNKNOWN)

    def test_non_utf8_gh_output_does_not_crash(self):
        with Env(tools={"gh": GOOD["gh"].replace('echo "  - Token scopes', "printf '\\377\\376\\n'; echo \"  - Token scopes")}) as e:
            self.assertEqual(e.run()["github:auth"].result, dr.PASS)

    def test_claude_auth_nonzero_exit_is_fail_even_with_logged_in_json(self):
        script = GOOD["claude"].replace('"org-1"}\'', '"org-1"}\'; exit 1')
        self.assertIn("exit 1", script)
        with Env(tools={"claude": script}) as e:
            self.assertEqual(e.run()["claude:auth"].result, dr.FAIL)

    def test_auth_field_missing_is_unknown(self):
        with Env(tools={"claude": GOOD["claude"].replace('"loggedIn": true, ', "")}) as e:
            self.assertEqual(e.run()["claude:auth"].result, dr.UNKNOWN)

    def test_gh_scope_names_are_filtered(self):
        weird = "repo', 'x y', '" + "someone" + "@" + "example.org"
        with Env(tools={"gh": GOOD["gh"].replace("'gist', 'read:org', 'repo'", "'" + weird + "'")}) as e:
            d = e.run()["github:auth"].detail
        self.assertIn("repo", d)
        self.assertNotIn("x y", d)
        self.assertNotIn("example.org", d)

    def test_unknown_alone_makes_exit_1(self):
        cs = [dr.Check("a", dr.PASS, "x"), dr.Check("b", dr.UNKNOWN, "x")]
        self.assertFalse(dr.summary(cs)["ok"])
        self.assertTrue(dr.summary([dr.Check("a", dr.WARN, "x")])["ok"])

    def test_auth_method_and_expiry_values_are_shape_checked(self):
        bad = GOOD["claude"].replace('"authMethod": "claude.ai"', '"authMethod": "x y ' + "someone" + "@" + 'example.org"')
        with Env(tools={"claude": bad}) as e:
            d = e.run()["claude:auth"].detail
        self.assertNotIn("example.org", d)
        self.assertIn("未知の値", d)


class DoctorTests(unittest.TestCase):
    def test_all_good(self):
        with Env() as e:
            cs = e.run()
            fails = {n: c.detail for n, c in cs.items() if c.result in (dr.FAIL, dr.UNKNOWN)}
            self.assertEqual(fails, {})
            self.assertEqual(res(cs, "claude:version"), dr.PASS)
            self.assertEqual(res(cs, "claude:auth"), dr.PASS)
            self.assertEqual(res(cs, "existing-environment"), dr.PASS)

    def test_no_identifiers_in_output(self):
        with Env() as e:
            text = json.dumps([c.to_dict() for c in e.run().values()], ensure_ascii=False)
        for secret in (SECRET_EMAIL, SECRET_ACCOUNT, "org-1", SECRET_TOKEN, "gho_"):
            self.assertNotIn(secret, text)

    def test_claude_missing_or_unauthenticated(self):
        with Env(tools={"claude": None}) as e:
            self.assertEqual(res(e.run(), "claude:version"), dr.FAIL)
        with Env(tools={"claude": GOOD["claude"].replace('"loggedIn": true', '"loggedIn": false')}) as e:
            self.assertEqual(res(e.run(), "claude:auth"), dr.FAIL)
        with Env(tools={"claude": GOOD["claude"].replace("echo '{", "echo 'x{")}) as e:
            self.assertEqual(res(e.run(), "claude:auth"), dr.UNKNOWN)

    def test_version_pin(self):
        with Env(claude_pin="1.0.0") as e:
            c = e.run()["claude:version"]
            self.assertEqual(c.result, dr.FAIL)
            self.assertIn("claude install 1.0.0", c.detail)
        with Env(claude_pin="unpinned") as e:
            self.assertEqual(res(e.run(), "claude:version"), dr.WARN)

    def test_gh_auth_variants(self):
        with Env(tools={"gh": 'case "$1 $2" in "auth status") exit 1;; *) echo x;; esac'}) as e:
            self.assertEqual(res(e.run(), "github:auth"), dr.FAIL)
        with Env(tools={"gh": GOOD["gh"].replace("'repo'", "'repo', 'admin:org'")}) as e:
            c = e.run()["github:auth"]
            self.assertEqual(c.result, dr.WARN)
            self.assertIn("admin:org", c.detail)
        with Env(tools={"gh": GOOD["gh"].replace("Token scopes: 'gist', 'read:org', 'repo'", "")}) as e:
            self.assertIn("範囲は読めない", e.run()["github:auth"].detail)

    def test_repo_access(self):
        with Env(tools={"gh": GOOD["gh"].replace("api*) echo true", "api*) echo false")}) as e:
            self.assertEqual(res(e.run(), "github:repo:research"), dr.WARN)
        with Env(tools={"gh": GOOD["gh"].replace("api*) echo true", "api*) exit 1")}) as e:
            self.assertEqual(res(e.run(), "github:repo:research"), dr.FAIL)

    def test_offline_skips_github(self):
        with Env() as e:
            names = {c.name for c in dr.run_all(PROFILE, e.local, claude_home=e.home, procs=[], network=False)}
        self.assertFalse(any(n.startswith("github:") for n in names))

    def test_gpu(self):
        with Env(tools={"nvidia-smi": None}) as e:
            self.assertEqual(res(e.run(), "gpu"), dr.FAIL)
        with Env(gpus=2) as e:
            self.assertEqual(res(e.run(), "gpu"), dr.FAIL)
        with Env(gpus=0, tools={"nvidia-smi": None}) as e:
            self.assertEqual(res(e.run(), "gpu"), dr.PASS)

    def test_cpu_over_config(self):
        with Env(cpu=100000) as e:
            self.assertEqual(res(e.run(), "cpu"), dr.WARN)

    def test_systemd_absent(self):
        def read(path):
            return "init\n" if path == "/proc/1/comm" else dr._read(path)
        with Env() as e:
            self.assertEqual(res(e.run(read=read), "systemd"), dr.FAIL)

    def test_existing_environment_detected(self):
        with Env() as e:
            cs = e.run(procs=[["claude", "rc"]])
            self.assertEqual(res(cs, "existing-environment"), dr.WARN)
            with open(os.path.join(e.home, "sessions", "1.json"), "w") as f:
                json.dump({"pid": os.getpid(), "sessionId": "x", "status": "idle"}, f)
            self.assertIn("生きているセッション 1", e.run()["existing-environment"].detail)

    def test_rc_server_detection(self):
        self.assertTrue(dr.is_rc_server(["claude", "remote-control", "--spawn", "worktree"]))
        self.assertTrue(dr.is_rc_server(["/usr/bin/node", "/opt/x/claude", "rc"]))
        self.assertFalse(dr.is_rc_server(["claude", "-p", "rc"]))
        self.assertFalse(dr.is_rc_server(["vim", "rc"]))
        self.assertFalse(dr.is_rc_server([]))

    def test_existing_workdirs(self):
        with Env() as e:
            os.makedirs(os.path.join(e.deploy, "a"))
            with open(os.path.join(e.deploy, "a", "keep.txt"), "w") as f:
                f.write("x")
            c = e.run()["workdirs"]
            self.assertEqual(c.result, dr.WARN)
            self.assertIn("a", c.detail)

    def test_disk_thresholds(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(dr.check_disk(d, "x", warn_gb=1e9, fail_gb=0).result, dr.WARN)
            self.assertEqual(dr.check_disk(d, "x", warn_gb=1e9, fail_gb=1e9).result, dr.FAIL)
            self.assertEqual(dr.check_disk(os.path.join(d, "no", "such"), "x", 0, 0).result, dr.PASS)

    def test_config_missing_or_invalid(self):
        with Env() as e:
            self.assertEqual(res(e.run(profile=None, local=None), "config"), dr.UNKNOWN)
            bad = os.path.join(e.root, "bad.toml")
            with open(bad, "w") as f:
                f.write("schema_version = 1\n")
            self.assertEqual(res(e.run(profile=bad, local=None), "config"), dr.FAIL)

    def test_read_only(self):
        with Env() as e:
            snap = lambda: sorted((p, os.stat(p).st_mtime_ns) for d, _, fs in os.walk(e.root)  # noqa: E731
                                  for p in (os.path.join(d, x) for x in fs))
            before = snap()
            e.run(procs=[["claude", "rc"]])
            self.assertEqual(before, snap())

    def test_cli_exit_codes(self):
        with Env() as e:
            out = io.StringIO()
            with redirect_stdout(out):
                code = main(["doctor", "--profile", PROFILE, "--local", e.local, "--claude-home", e.home, "--json"])
            doc = json.loads(out.getvalue())
            # この試験の環境では、本物の /proc に Remote Control のサーバがありうる（WARN）。FAIL は無い
            self.assertEqual(code, 0 if doc["ok"] else 1)
            self.assertEqual(doc["counts"]["FAIL"], 0)
        with Env(tools={"git": None}) as e:
            with redirect_stdout(io.StringIO()):
                code = main(["doctor", "--profile", PROFILE, "--local", e.local, "--claude-home", e.home])
            self.assertEqual(code, 1)



class PolkitCheckTests(unittest.TestCase):
    def test_states(self):
        # polkit の本体と D-Bus：あれば PASS、無くて apt があれば WARN（デプロイが入れる）、apt も無ければ FAIL
        def ex(*have):
            return lambda p: p in have
        self.assertEqual(dr.check_polkit(ex("/usr/bin/pkaction", "/usr/bin/dbus-daemon")).result, dr.PASS)
        self.assertEqual(dr.check_polkit(ex("/usr/bin/pkaction", "/usr/bin/dbus-broker")).result, dr.PASS)
        w = dr.check_polkit(ex("/usr/bin/dbus-daemon", "/usr/bin/apt-get"))
        self.assertEqual((w.result, "polkitd" in w.detail, "dbus" in w.detail), (dr.WARN, True, False))
        f = dr.check_polkit(ex())
        self.assertEqual((f.result, "polkitd・dbus" in f.detail), (dr.FAIL, True))


if __name__ == "__main__":
    unittest.main()
