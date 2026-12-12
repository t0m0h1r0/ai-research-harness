"""arh.config の単体の試験。"""

from __future__ import annotations

import copy
import json
import io
import os
import shutil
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

    def test_disable_slash_commands_is_bool(self):
        d = base(); d["dispatch"]["disable_slash_commands"] = True
        self.assertEqual(config.validate(d), [])
        d = base(); d["dispatch"]["disable_slash_commands"] = 1
        self.assertErr(d, "dispatch.disable_slash_commands")
        self.assertNotIn("disable_slash_commands", base()["dispatch"])     # 研究のプロファイルは既定（偽）のまま

    def test_resume_test_profile_disables_slash_commands(self):
        p = os.path.join(HERE, "..", "profiles", "resume-test", "project.toml")
        with open(p, "rb") as f:
            d = tomllib.load(f)
        self.assertEqual(config.validate(d), [])
        self.assertIs(d["dispatch"]["disable_slash_commands"], True)

    def test_role_allow_rule_shape(self):
        # #128 S3d：Bash の命令の頭の規則（2 語以上）だけ。シェルの記号・1 語・全体の許可は誤り
        for good in (["Bash(gh issue view:*)"], ["Bash(gh issue comment:*)", "Bash(gh issue edit:*)"], []):
            d = base(); d["roles"]["a"]["allow"] = good
            self.assertEqual(config.validate(d), [], good)
        for bad in ("Bash", "Bash(*)", "Bash(gh:*)", "Bash(gh issue view)", "Bash(gh issue view; rm:*)",
                    "Bash(gh issue view && x:*)", "Bash(gh issue $(x):*)", "Read", "Bash(GH issue:*)",
                    # E の #151 の重要 1（C3：末尾の固定、C2：頭の括弧と語）
                    "Bash(gh issue view:*) x", "Bash(gh issue view:*)Bash(gh issue edit:*)", "Bash(gh issue view:*)\n",
                    "Bashgh issue view:*)", "bash(gh issue view:*)", " Bash(gh issue view:*)", "xBash(gh issue view:*)"):
            d = base(); d["roles"]["a"]["allow"] = [bad]
            self.assertErr(d, "roles.a.allow")

    def test_permissions_check_controls_must_match_allow(self):
        # (g) の正の対照は役割の allow に当たり、負の対照は当たらない（逆なら確かめにならない）
        def with_pm(allowed, denied):
            d = base()
            d["roles"]["a"]["allow"] = ["Bash(gh issue view:*)"]
            d.setdefault("verification", {})["permissions"] = {"allowed": allowed, "denied": denied,
                                                              "timeout": "2min", "roles": ["a"]}
            return d
        self.assertEqual(config.validate(with_pm("gh issue view 1 --json number", "gh repo view x")), [])
        self.assertErr(with_pm("gh issue list", "gh repo view x"), "verification.permissions.allowed")
        self.assertErr(with_pm("gh issue view 1", "gh issue view 2"), "verification.permissions.denied")
        self.assertErr(with_pm("gh issue viewer", "gh repo view x"), "verification.permissions.allowed")   # 語の境
        self.assertErr(with_pm("gh issue view 1; rm x", "gh repo view x"), "verification.permissions.allowed")
        d = with_pm("gh issue view 1", "gh repo view x"); d["verification"]["permissions"]["roles"] = ["zz"]
        self.assertErr(d, "verification.permissions.roles")

    def test_prompt_note_shape(self):
        d = base(); d["roles"]["c"]["prompt_note"] = "影の段：GitHub に書かない。"
        self.assertEqual(config.validate(d), [])
        for bad in ("", "   ", "x" * 1001):
            d = base(); d["roles"]["c"]["prompt_note"] = bad
            self.assertErr(d, "roles.c.prompt_note")

    def _load_with_local(self, text):
        d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d)
        p = os.path.join(d, "local.toml")
        with open(p, "w") as f:
            f.write(text)
        return config.load(PROFILE, p)

    def test_deploy_roles_subset(self):
        # K4（harness #20）：deploy.roles で役割を絞る。絞った外の anomaly_role は外す
        cfg = self._load_with_local('[deploy]\nroles = ["c"]\n')
        self.assertEqual(list(cfg["roles"]), ["c"])
        self.assertNotIn("anomaly_role", cfg["dispatch"])
        self.assertEqual(cfg["audits"], {})                                              # 監査の担当 b は外の役割
        self.assertEqual(sorted(config.load(PROFILE)["roles"]), list("abcdefg"))      # 省略は全て
        self.assertIn("strategic", config.load(PROFILE)["audits"])
        cfg = self._load_with_local('[deploy]\nroles = ["c", "f"]\n')
        self.assertEqual(cfg["dispatch"]["anomaly_role"], "f")                            # 内なら残す

    def test_deploy_roles_subset_in_profile_only(self):
        # ローカルの上書きが無い時も、プロファイルの deploy.roles で絞る
        d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d)
        p = os.path.join(d, "project.toml")
        with open(PROFILE, encoding="utf-8") as f:
            text = f.read()
        text = text.replace("[deploy]\n", '[deploy]\nroles = ["e"]\n', 1)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        self.assertEqual(list(config.load(p)["roles"]), ["e"])

    def test_deploy_roles_subset_errors(self):
        for text, frag in (('[deploy]\nroles = ["zz"]\n', "deploy.roles: zz"),
                           ('[deploy]\nroles = ["c", "c"]\n', "2 度"),
                           ('[deploy]\nroles = []\n', "deploy.roles: 空"),          # 空は全てに倒さない（#153 の重要 1）
                           ('[deploy]\nroles = ["c"]\n[roles.a]\nallow = ["Bash(gh issue view:*)"]\n'
                            '[verification.permissions]\nallowed = "gh issue view 1"\n'
                            'denied = "gh repo view x"\ntimeout = "1min"\nroles = ["a"]\n',
                            "verification.permissions.roles: a が deploy.roles の外"),
                           ('[deploy]\nroles = ["c"]\n[verification.models]\nprompt = "x"\ntimeout = "1min"\nroles = ["a"]\n',
                            "verification.models.roles: a が deploy.roles の外")):
            with self.assertRaises(config.ConfigError) as cm:
                self._load_with_local(text)
            self.assertTrue(any(frag in e for e in cm.exception.errors), (frag, cm.exception.errors))

    def test_k4_1_stage_settings(self):
        # K4-1（harness #20）：研究のプロファイルに k4-1.toml を重ねる。c だけ・書かない・PR のコードを流さない
        local = os.path.join(HERE, "..", "profiles", "basilisk-cupy", "k4-1.toml")
        cfg = config.load(PROFILE, local)
        self.assertEqual(list(cfg["roles"]), ["c"])
        c = cfg["roles"]["c"]
        self.assertEqual((c["runtime"], c["gpu"]), ("design", False))
        self.assertEqual(cfg["resources"]["gpus"], 0)                     # 試験用のホスト（GPU が見えない。#20 段 0a）
        self.assertEqual(c["queue"], [{"repo": "harness", "labels_all": ["owner:c"]},
                                      {"repo": "harness", "labels_all": ["needs:c"]},
                                      {"repo": "research", "labels_all": ["needs:c"], "kind": ["pr"]}])   # B 7454097631 の (a)
        # 許可は完全一致で固定する（C の #156 7450229389 軽微 3：禁止の一覧では、列挙しない頭や引数の抜け穴を見ない）
        self.assertEqual(sorted(c["allow"]), sorted("Bash(%s:*)" % h for h in (
            "gh pr list", "gh pr view", "gh pr diff", "gh pr checks", "gh issue list", "gh issue view")))
        self.assertIn("GitHub に一切書かない", c["prompt_note"])
        self.assertIn("PR のコードは流さない", c["prompt_note"])
        self.assertNotIn("判定：", c["prompt_note"])
        v = cfg["verification"]
        self.assertEqual([v["models"]["roles"], v["permissions"]["roles"]], [["c"], ["c"]])
        self.assertIn("contents/README.md", v["permissions"]["denied"])            # E の誤りの型が負の対照
        self.assertEqual((v["research_tests"]["repo"], v["reproduction"]["repo"]), ("harness", "harness"))
        self.assertRegex(cfg["repositories"]["harness"]["rev"], r"^[0-9a-f]{40}$")  # (e)(f) の版を固定
        self.assertEqual(config.unpinned(cfg), ["dependencies.reference_solver"])
        self.assertIn("dependencies.reference_solver", cfg["dependencies"]["pin_exceptions"])
        self.assertNotIn("anomaly_role", cfg["dispatch"])
        # #20 7454446393：スキルを外す（K1 の #128 S2i と同じ）。研究のプロファイルの dispatch の値は残る
        self.assertIs(cfg["dispatch"]["disable_slash_commands"], True)
        self.assertEqual(cfg["dispatch"]["interval"], config.load(PROFILE)["dispatch"]["interval"])
        self.assertEqual(cfg["audits"], {})

    def test_role_subset_drops_only_outside_role_errors(self):
        """#20 段 0a：deploy.roles で絞る時、外の役割の検査の誤り（gpu = true と resources.gpus = 0 の食い違い）は除く。
        内の役割の誤りと、絞らない時の誤りは残す。"""
        local = os.path.join(HERE, "..", "profiles", "basilisk-cupy", "k4-1.toml")
        self.assertEqual(config.load(PROFILE, local)["resources"]["gpus"], 0)
        with tempfile.TemporaryDirectory() as d:
            def load(text):
                p = os.path.join(d, "l.toml")
                with open(p, "w", encoding="utf-8") as f:
                    f.write(text)
                return config.load(PROFILE, p)
            with self.assertRaises(config.ConfigError) as cm:       # 絞らない：外の役割は無いので誤りは残る
                load("[resources]\ngpus = 0\n")
            self.assertIn("roles.a.gpu", str(cm.exception))
            with self.assertRaises(config.ConfigError) as cm:       # 絞った内に gpu = true の役割 a：残る
                load('[deploy]\nroles = ["a"]\n[resources]\ngpus = 0\n')
            self.assertIn("roles.a.gpu", str(cm.exception))
            with self.assertRaises(config.ConfigError) as cm:       # 役割の外の欄の誤りは、絞っても残る
                load('[deploy]\nroles = ["c"]\n[resources]\ngpus = "x"\n[roles.c]\ngpu = false\n')
            self.assertIn("resources", str(cm.exception))
            self.assertEqual(config._outside_subset_dropped({"deploy": {"roles": "c"}}, ["roles.a.gpu: x"]),
                             ["roles.a.gpu: x"])                    # deploy.roles が list でなければ何も除かない
            # E 7452598563 の試験の穴 3 件
            drop = config._outside_subset_dropped
            self.assertEqual(drop({"deploy": {"roles": []}}, ["roles.a.gpu: x"]), ["roles.a.gpu: x"])        # 空の list
            self.assertEqual(drop({"deploy": {"roles": ["c", 1]}}, ["roles.a.gpu: x"]), ["roles.a.gpu: x"])  # 文字列でない要素
            self.assertEqual(drop({"deploy": {"roles": ["a"]}}, ["roles.b.gpu: x", "roles.bb: y", "roles: z"]),
                             ["roles.bb: y", "roles: z"])          # roles.<名> の後ろの「.」が無い誤りは除かない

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
            "someone" + "@" + "example.org": "メールアドレス",
            ".".join(["10", "0", "0", "12"]): "IP アドレス",
            "session_" + "x" * 24: "セッションの ID",
            "trig_" + "y" * 24: "定期の起動の ID",
        }
        for value, what in cases.items():
            d = base(); d["roles"]["a"]["title"] = value
            self.assertErr(d, what)

    def test_home_paths_public_vs_local(self):
        d = base(); d["deploy"]["root"] = "/" + "home" + "/alice/work"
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


class PartialOverrideTests(unittest.TestCase):
    """C の判定（PR #10、492a9d4）の重要：一部の役割だけ session_name を上書きしても、残りは名前の型で対応づける。"""

    def test_partial_session_name(self):
        from tests.test_sessionstate import Home, ok
        h = Home()
        self.addCleanup(h.tmp.cleanup)
        for r in "ABCDEFG":
            h.add(f"[{r}]" if r != "A" else "custom-a", [ok("2026-01-10T08:00:00Z")])
        local = os.path.join(h.root, "local.toml")
        with open(local, "w") as f:
            f.write('[roles.a]\nsession_name = "custom-a"\n')
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["sessions", "--claude-home", h.root, "--profile", PROFILE, "--local", local,
                         "--now", "2026-01-10T12:00:00Z"])
        doc = json.loads(out.getvalue())
        self.assertEqual({r["role"]: r["state"] for r in doc["roles"]}, {r: "idle" for r in "abcdefg"})
        self.assertEqual(code, 0)

    def test_override_claims_entry_from_pattern(self):
        from arh import sessionstate as ss
        e1 = ss.RegistryEntry(1, "s1", "[C]", "/w", "idle", 1.0, None, "x")
        e2 = ss.RegistryEntry(2, "s2", "[C2]", "/w", "idle", 1.0, None, "x")
        got = ss.assign_roles([e1, e2], overrides={"e": {"session_name": "[C]"}})
        self.assertEqual([x.session_id for x in got["e"]], ["s1"])
        self.assertEqual([x.session_id for x in got["c"]], ["s2"])   # 上書きに取られた登録は c に数えない


class QaMinors2e7f69bTests(unittest.TestCase):
    """E の判定（PR #10、2e7f69b）の Minor 1〜4。"""

    def errs(self, d, public=True):
        return config.validate(d, public=public)

    def test_queue_repo_wrong_type_is_error_not_exception(self):
        for bad in ({"x": 1}, ["research"]):
            d = base(); d["roles"]["a"]["queue"][0]["repo"] = bad
            self.assertTrue(any("roles.a.queue[0].repo" in e for e in self.errs(d)))

    def test_values_that_change_behaviour(self):
        for mutate, frag in ((lambda d: d["resources"].__setitem__("cpu_cores_max", 0), "cpu_cores_max"),
                             (lambda d: d["resources"].__setitem__("cpu_cores_max", -1), "cpu_cores_max"),
                             (lambda d: d["roles"]["a"]["queue"][0].__setitem__("labels_all", []), "labels_all: 空"),
                             (lambda d: d["roles"]["a"].__setitem__("wake", []), "wake: 空"),
                             (lambda d: d["dependencies"].__setitem__("reference_solver", {"source": "x", "rev": 3}),
                              "reference_solver")):
            d = base(); mutate(d)
            self.assertTrue(any(frag in e for e in self.errs(d)), frag)

    def test_missing_reference_solver_is_unpinned(self):
        d = base(); del d["dependencies"]["reference_solver"]
        self.assertEqual(self.errs(d), [])
        self.assertIn("dependencies.reference_solver", config.unpinned(d))

    def test_leak_patterns_anywhere_and_after_underscore(self):
        cases = {"see " + "/" + "root" + "/x": "利用者のホーム", "--dir=" + "/" + "home" + "/someone/w": "利用者のホーム",
                 "x_" + "session" + "_" + "A" * 20: "セッションの ID",
                 "-----BEGIN " + "OPENSSH PRIVATE" + " KEY-----": "秘密鍵",
                 "env" + "_" + "B" * 20: "環境の ID"}
        for value, what in cases.items():
            d = base(); d["roles"]["a"]["title"] = value
            self.assertTrue(any(what in e for e in self.errs(d)), value.replace("/", "|"))
        d = base(); d["roles"]["a"]["title"] = "a/home/like-segment"
        self.assertEqual(self.errs(d), [])

    def test_leak_in_key_names(self):
        d = base(); d["secrets"]["x" + "@" + "example.org"] = {"kind": "github-token", "file": "f.env"}
        self.assertTrue(any("メールアドレス" in e for e in self.errs(d)))

    def test_empty_tables_and_schema_version(self):
        d = base(); d["runtimes"] = {}
        self.assertTrue(any("runtimes: 1 つ以上" in e for e in self.errs(d)))
        d = base(); d["schema_version"] = 2
        self.assertTrue(any("schema_version" in e for e in self.errs(d)))

    def test_profile_is_checked_as_public(self):
        home_root = "/" + "home" + "/op/arh"
        p = os.path.join(tempfile.mkdtemp(), "prof.toml")
        self.addCleanup(lambda: os.path.exists(p) and os.unlink(p))
        with open(PROFILE) as f:
            text = f.read().replace('root = "/srv/arh/basilisk-cupy"', f'root = "{home_root}"')
        with open(p, "w") as f:
            f.write(text)
        with self.assertRaises(config.ConfigError):
            config.load(p)


class LoadTests(unittest.TestCase):
    def write(self, text):
        f = tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False)
        f.write(text); f.close()
        self.addCleanup(os.unlink, f.name)
        return f.name

    def test_local_overlay_merges(self):
        home_root = "/" + "home" + "/op/arh"   # 合成の値はファイルにそのまま書かない（漏えいの検査）
        local = self.write(f'[resources]\ncpu_cores_max = 8\n[deploy]\nroot = "{home_root}"\n')
        d = config.load(PROFILE, local)
        self.assertEqual(d["resources"]["cpu_cores_max"], 8)
        self.assertEqual(d["deploy"]["root"], home_root)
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
