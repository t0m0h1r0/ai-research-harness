"""arh.config の単体の試験。"""

from __future__ import annotations

import copy
import io
import os
import tempfile
import tomllib
import unittest
from contextlib import redirect_stderr, redirect_stdout

from arh import config
from arh.__main__ import main

HERE = os.path.dirname(os.path.abspath(__file__))
PROFILE = os.path.join(HERE, "..", "profiles", "basilisk-cupy", "project.toml")


def base() -> dict:
    with open(PROFILE, "rb") as f:
        return tomllib.load(f)


class ValidateTests(unittest.TestCase):
    def assertErr(self, d, fragment, public=True):
        errs = config.validate(d, public=public)
        self.assertTrue(any(fragment in e for e in errs), f"{fragment!r} not in {errs}")

    def test_profile_is_valid(self):
        self.assertEqual(config.validate(base()), [])

    def test_profile_covers_roles_a_to_g(self):
        self.assertEqual(sorted(base()["roles"]), list("abcdefg"))

    def test_unknown_keys(self):
        d = base(); d["extra"] = 1
        self.assertErr(d, "extra: 未知の項目")
        d = base(); d["roles"]["a"]["colour"] = "red"
        self.assertErr(d, "roles.a.colour: 未知の項目")

    def test_missing_required(self):
        d = base(); del d["roles"]["c"]["model"]
        self.assertErr(d, "roles.c.model: 必須の項目が無い")
        d = base(); del d["deploy"]
        self.assertErr(d, "deploy: 必須の表が無い")

    def test_model_alias_and_suffix_rejected(self):
        for bad in ("opus", "Sonnet", "claude-opus-5-5[1m]", "gpt-4"):
            d = base(); d["roles"]["a"]["model"] = bad
            self.assertErr(d, "roles.a.model")

    def test_dated_full_id_accepted(self):
        d = base(); d["roles"]["a"]["model"] = "claude-sonnet-5-5-20261001"
        self.assertEqual(config.validate(d), [])

    def test_fallback_model_rejected(self):
        d = base(); d["roles"]["a"]["fallback"] = "claude-sonnet-5-5"
        self.assertErr(d, "roles.a.fallback")

    def test_effort_enum(self):
        d = base(); d["roles"]["a"]["effort"] = "ultra"
        self.assertErr(d, "roles.a.effort")

    def test_bool_is_not_int(self):
        d = base(); d["roles"]["a"]["priority"] = True
        self.assertErr(d, "roles.a.priority: 型が int でない")

    def test_cross_references(self):
        d = base(); d["roles"]["a"]["runtime"] = "nope"
        self.assertErr(d, "roles.a.runtime: runtimes に無い")
        d = base(); d["roles"]["a"]["queue"][0]["repo"] = "nope"
        self.assertErr(d, "roles.a.queue[0].repo: repositories に無い")
        d = base(); d["project"]["rules_repo"] = "nope"
        self.assertErr(d, "project.rules_repo")
        d = base(); d["audits"]["strategic"]["role"] = "z"
        self.assertErr(d, "audits.strategic.role")

    def test_heartbeat_consistency(self):
        d = base(); del d["roles"]["f"]["heartbeat"]
        self.assertErr(d, "roles.f: wake に heartbeat")
        d = base(); d["roles"]["b"]["heartbeat"] = "1h"
        self.assertErr(d, "roles.b.heartbeat: wake に heartbeat が無い")

    def test_empty_queue_and_bad_queue_rule(self):
        d = base(); d["roles"]["d"]["queue"] = []
        self.assertErr(d, "roles.d.queue: 空")
        d = base(); d["roles"]["d"]["queue"] = [{"repo": "research", "labels_all": ["owner d"]}]
        self.assertErr(d, "roles.d.queue[0].labels_all")
        d = base(); d["roles"]["d"]["queue"] = [{"repo": "research", "labels_all": ["owner:d"], "x": 1}]
        self.assertErr(d, "roles.d.queue[0].x: 未知の項目")

    def test_wake_event_enum_and_duration(self):
        d = base(); d["roles"]["a"]["wake"] = ["always"]
        self.assertErr(d, "roles.a.wake")
        d = base(); d["dispatch"]["interval"] = "five minutes"
        self.assertErr(d, "dispatch.interval")

    def test_role_key_shape(self):
        d = base(); d["roles"]["aa"] = copy.deepcopy(d["roles"]["a"])
        self.assertErr(d, "roles.aa: 役割のキー")

    def test_gpu_role_needs_gpu(self):
        d = base(); d["resources"]["gpus"] = 0
        self.assertErr(d, "roles.a.gpu")

    def test_leak_patterns(self):
        cases = {
            "ghp_" + "A" * 36: "GitHub のトークン",
            "github_pat_" + "B" * 30: "GitHub のトークン",
            "sk-ant-" + "c" * 20: "Anthropic の鍵",
            "someone@example.com": "メールアドレス",
            "10.0.0.12": "IP アドレス",
            "session_" + "x" * 24: "セッションの ID",
            "trig_" + "y" * 24: "定期の起動の ID",
        }
        for value, what in cases.items():
            d = base(); d["roles"]["a"]["title"] = value
            self.assertErr(d, what)

    def test_home_paths_public_vs_local(self):
        d = base(); d["deploy"]["root"] = "/home/alice/work"
        self.assertErr(d, "利用者のホーム", public=True)
        self.assertEqual(config.validate(d, public=False), [])

    def test_unpinned(self):
        u = config.unpinned(base())
        self.assertIn("dependencies.claude_code", u)
        self.assertIn("dependencies.reference_solver", u)
        d = base(); d["dependencies"]["claude_code"] = "2.1.332"
        d["dependencies"]["reference_solver"] = {"source": "x", "rev": "abc123"}
        for rt in d["runtimes"].values():
            if rt["kind"] == "venv":
                rt["requirements"] = "requirements.lock"
        self.assertEqual(config.unpinned(d), [])


class LoadTests(unittest.TestCase):
    def write(self, text):
        f = tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False)
        f.write(text); f.close()
        self.addCleanup(os.unlink, f.name)
        return f.name

    def test_local_overlay_merges(self):
        local = self.write('[resources]\ncpu_cores_max = 8\n[deploy]\nroot = "/home/op/arh"\n')
        d = config.load(PROFILE, local)
        self.assertEqual(d["resources"]["cpu_cores_max"], 8)
        self.assertEqual(d["deploy"]["root"], "/home/op/arh")
        self.assertEqual(d["resources"]["gpus"], 1)  # 重ねていない値は残る

    def test_local_overlay_still_validated(self):
        local = self.write('[roles.a]\nmodel = "opus"\n')
        with self.assertRaises(config.ConfigError) as cm:
            config.load(PROFILE, local)
        self.assertTrue(any("roles.a.model" in e for e in cm.exception.errors))

    def test_local_secret_value_rejected(self):
        local = self.write('[secrets.github]\nvalue = "x"\n')
        with self.assertRaises(config.ConfigError):
            config.load(PROFILE, local)

    def test_cli(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(main(["config-check", PROFILE]), 0)
        self.assertIn("未固定: dependencies.claude_code", out.getvalue())
        bad = self.write('schema_version = 1\n')
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            self.assertEqual(main(["config-check", bad]), 1)


if __name__ == "__main__":
    unittest.main()
