"""新しい体制の親の場所（team.py）と、その照らしの hook（team_gate.py）の試験。GitHub・Claude を呼ばない。"""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import old_team  # noqa: E402,F401

OPS = os.path.join(HERE, "..", "tools", "ops")
FIVE = os.path.join(HERE, "fixtures", "project_five.toml")
OPUS, SONNET = "claude-opus-5-6", "claude-sonnet-5-6"


class Base(unittest.TestCase):
    """道具の木を一時の場所に写し、そこの profiles に 5 役の体制の文書を置く（hook は別の処理で流す：本物の入口）。"""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = os.path.realpath(t.name)
        self.tool = os.path.join(self.d, "tool")
        shutil.copytree(OPS, os.path.join(self.tool, "tools", "ops"), ignore=shutil.ignore_patterns("__pycache__"))
        self.prof = os.path.join(self.tool, "profiles", "basilisk-cupy")
        os.makedirs(self.prof)
        shutil.copy(FIVE, os.path.join(self.prof, "project.toml"))
        self.write(os.path.join(self.prof, "CLAUDE.md"), "# 決まり\n")
        self.host = self.write(os.path.join(self.d, "host.md"), "ホストの注意\n")
        self.home = os.path.join(self.d, "home")
        self.place = os.path.join(self.home, "team")
        os.mkdir(self.home)

    def write(self, p, text):
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return p

    def team(self, *args):
        p = subprocess.run([sys.executable, "-I", os.path.join(self.tool, "tools", "ops", "team.py"), *args], capture_output=True, text=True,
                           env={"PATH": getattr(self, "path", "/usr/bin:/bin"), "HOME": self.home, "ARH_PROFILE": getattr(self, "profile", old_team.OLD)})
        self.assertEqual(p.stderr, "")
        return p.returncode, p.stdout

    def build(self, *more):
        code, out = self.team("build", self.place, "--host-file", self.host, *more)
        self.assertEqual(code, 0, out)
        return out

    def hook(self, cwd=None, raw=None, **p):
        h = json.load(open(os.path.join(self.place, ".claude", "settings.json")))["hooks"]["PreToolUse"][0]["hooks"][0]
        r = subprocess.run(h["command"].replace("python3", sys.executable, 1).split(), input=json.dumps({"cwd": cwd or self.place, "tool_name": "Bash", **p}) if raw is None else raw,
                           capture_output=True, text=True, env={"PATH": "/usr/bin:/bin", "HOME": self.home, "ARH_PROFILE": old_team.OLD})
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        if not r.stdout:
            return ""
        d = json.loads(r.stdout)["hookSpecificOutput"]
        self.assertEqual((d["hookEventName"], d["permissionDecision"]), ("PreToolUse", "deny"))
        return d["permissionDecisionReason"]


class PlaceTests(Base):
    def test_build_check_and_fix(self):
        self.assertIn("作る：", self.build("--dry-run"))
        self.assertFalse(os.path.exists(self.place))
        self.build()
        s = json.load(open(os.path.join(self.place, ".claude", "settings.json")))
        self.assertIs(s["autoMemoryEnabled"], False)
        h = s["hooks"]["PreToolUse"][0]
        self.assertEqual((h["matcher"], h["hooks"][0]["onFailure"]), ("*", "block"))
        stop = s["hooks"]["Stop"][0]["hooks"][0]              # 回の終わりの促し（#315）：道具の写しの中の、在るファイルを指す
        script = stop["command"].split()[-1]
        self.assertEqual((stop["command"].split()[:2], script), (["python3", "-I"], os.path.join(self.tool, "tools", "ops", "hooks", "nudge_check.py")))
        self.assertTrue(os.path.isfile(script))
        self.assertEqual(stop["timeout"], 25)
        self.assertIn(f"\nmodel: {OPUS}\n", open(os.path.join(self.place, ".claude", "agents", "opus.md")).read())
        for m in ("sonnet", "opus", "fable"):                  # 副に接続の道具とスキルを渡さない（#402）
            head = open(os.path.join(self.place, ".claude", "agents", f"{m}.md")).read().split("\n---\n")[0]
            self.assertIn("\ndisallowedTools: mcp__*, Skill\n", head + "\n")
        self.assertEqual(sorted(n for n in os.listdir(self.place) if n.startswith("session-")), [f"session-{r}" for r in "knptv"])
        self.assertEqual(self.team("check", self.place)[0], 0)
        self.write(os.path.join(self.place, "CLAUDE.md"), "別の字\n")
        self.write(os.path.join(self.place, ".claude", "settings.local.json"), "{}")
        os.remove(os.path.join(self.place, ".claude", "agents", "fable.md"))
        code, out = self.team("check", self.place)
        self.assertEqual(code, 1)
        for w in ("違う\tCLAUDE.md", "無い\t.claude/agents/fable.md", "余り（版に無い）\t.claude/settings.local.json"):
            self.assertIn(w, out)
        code, out = self.team("fix", self.place)
        self.assertEqual(code, 1)                                                         # 余りは人が見る
        self.assertEqual(open(os.path.join(self.place, "CLAUDE.md.before-1")).read(), "別の字\n")
        os.remove(os.path.join(self.place, ".claude", "settings.local.json"))
        self.assertEqual(self.team("check", self.place)[0], 0)

    def test_fix_keeps_the_old_helper_outside_agents(self):
        """控えが在っても、fix の後の check は版と同じ（#330）。前の控えは上書きしない。"""
        self.build()
        dot = os.path.join(self.place, ".claude")
        agent = os.path.join(dot, "agents", "opus.md")
        for n, text in ((1, "手の字 1\n"), (2, "手の字 2\n")):
            self.write(agent, text)
            code, out = self.team("fix", self.place)
            self.assertEqual(code, 0, out)
            with open(os.path.join(dot, f"opus.md.before-{n}"), encoding="utf-8") as f:
                self.assertEqual(f.read(), text)
        self.assertEqual(sorted(os.listdir(os.path.join(dot, "agents"))), ["fable.md", "opus.md", "sonnet.md"])
        self.assertEqual(self.team("check", self.place)[0], 0)
        self.write(agent, "手の字 3\n")                                          # 前の回の書きかけが外に在れば、上書きせずに止まる
        left = self.write(os.path.join(dot, "opus.md.arh-new"), "書きかけ\n")
        self.assertEqual(self.team("fix", self.place)[0], 1)
        for path, text in ((left, "書きかけ\n"), (agent, "手の字 3\n")):       # 定義も、退けて無くしたままにしない
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read(), text)

    def test_a_failed_clone_is_not_a_place(self):
        """E（#296）：クローンの途中で落ちた物を、もう 1 度貼った時に「できた」と読まない。"""
        bin_ = os.path.join(self.d, "bin")
        git = self.write(os.path.join(bin_, "git"), "#!/bin/sh\n"
                         f'case " $* " in *" clone "*) echo x >> {self.d}/n; [ "$(wc -l < {self.d}/n)" -eq 3 ] && exit 1; '
                         'for x; do :; done; mkdir -p "$x/.git/hooks"; exit 0;; *core.hooksPath*) exit 1;; esac\nexit 0\n')
        os.chmod(git, 0o755)
        self.write(os.path.join(self.d, "opt", "arh-tool", "arh", "hooks", "pre-push"),
                   'ARH_TOOL="${ARH_TOOL:-/opt/arh-tool}"\nARH_TOOL_LOCAL="${ARH_TOOL_LOCAL:-/opt/arh-tool-local}"\n')
        args = ("build", self.place, "--host-file", self.host, "--clones", "--opt", os.path.join(self.d, "opt"))
        self.path, self.profile = bin_ + ":/usr/bin:/bin", FIVE
        code, out = self.team(*args)
        self.assertEqual((code, os.path.exists(self.place)), (1, False), out)
        code, out = self.team(*args)
        self.assertEqual(code, 0, out)
        self.assertIn(".half-1", out)
        self.assertTrue(os.path.isfile(os.path.join(self.place, "session-v", "ai-research-harness", ".git", "hooks", "pre-push")))
        self.assertEqual((os.path.exists(self.place + ".half"), self.team("check", self.place)[0]), (False, 0))

    def test_build_refuses(self):
        self.build()
        self.assertIn("既に在る", self.team("build", self.place, "--host-file", self.host)[1])
        self.assertIn("一緒に読み込まれる", self.team("build", os.path.join(self.place, "x"), "--host-file", self.host)[1])
        self.write(os.path.join(self.d, "old", "CLAUDE.md"), "古い\n")
        self.assertIn("一緒に読み込まれる", self.team("build", os.path.join(self.d, "old", "y"), "--host-file", self.host)[1])
        other = os.path.join(self.home, "z")
        self.assertIn("--host-file", self.team("build", other, "--host-file", self.write(os.path.join(self.d, "e"), " \n"))[1])
        os.remove(os.path.join(self.prof, "CLAUDE.md"))
        self.assertIn("版に CLAUDE.md が無い", self.team("build", other, "--host-file", self.host)[1])
        self.assertFalse(os.path.exists(other))
        self.assertEqual(self.team("fix", self.home)[0], 1)
        self.assertFalse(os.path.exists(os.path.join(self.home, "CLAUDE.md")))

    def test_default_work_place_of_the_tools(self):
        self.build()
        env = {"PATH": "/usr/bin:/bin", "HOME": self.home, "PYTHONPATH": os.path.join(self.tool, "tools", "ops")}
        for cwd, want in ((os.path.join(self.place, "session-v"), self.place), (self.home, os.path.join(self.home, "work"))):
            p = subprocess.run([sys.executable, "-c", "import roles; print(roles.work_home())"], cwd=cwd, env=env, capture_output=True, text=True)
            self.assertEqual(p.stdout.strip(), want)


class HookAndOffTests(Base):
    def setUp(self):
        super().setUp()
        self.opt = os.path.join(self.d, "opt")
        self.dst = self.write(os.path.join(self.opt, "arh-hooks", "session_start.py"), "# 前の物\n")
        self.new = open(os.path.join(self.tool, "tools", "ops", "hooks", "session_start.py"), encoding="utf-8").read()

    def text(self):
        return open(self.dst, encoding="utf-8").read()

    def test_hook_once_then_nothing(self):
        self.assertEqual(self.team("hook", "--opt", self.opt)[0], 0)
        self.assertEqual((self.text(), open(self.dst + ".before-team").read()), (self.new, "# 前の物\n"))
        self.assertIn("何も替えていない", self.team("hook", "--opt", self.opt)[1])
        self.write(self.dst, "# 誰かの手\n")
        code, out = self.team("hook", "--opt", self.opt)
        self.assertEqual((code, self.text()), (1, "# 誰かの手\n"), out)
        os.remove(self.dst)
        self.assertEqual(self.team("hook", "--opt", self.opt)[0], 1)

    def test_off_puts_everything_back_and_deletes_nothing(self):
        self.build()
        self.team("hook", "--opt", self.opt)
        live = subprocess.Popen(["sleep", "60"], cwd=os.path.join(self.place, "session-v"))
        code, out = self.team("off", self.place, "--opt", self.opt)
        live.kill()
        live.wait()
        self.assertEqual(code, 1)
        self.assertIn(str(live.pid), out)
        self.assertTrue(os.path.isdir(self.place))
        self.assertEqual(self.text(), self.new)
        self.assertEqual(self.team("off", self.place, "--opt", self.opt)[0], 0)
        self.assertEqual((self.text(), os.path.exists(self.dst + ".before-team")), ("# 前の物\n", False))
        self.assertTrue(os.path.isfile(os.path.join(self.place + ".off-1", "HOST.md")))
        self.assertEqual(self.team("off", self.home, "--opt", self.opt)[0], 1)
        self.team("hook", "--opt", self.opt)                                             # 場所を作る前に止まった時も、hook は戻る
        self.assertEqual((self.team("off", self.place, "--opt", self.opt)[0], self.text()), (0, "# 前の物\n"))


class GateTests(Base):
    def setUp(self):
        super().setUp()
        self.build()
        self.sid = os.path.join(self.home, ".claude", "projects", re.sub(r"[^A-Za-z0-9]", "-", self.place), "s1")   # team.py models と同じ作り（点も - になる）

    def talk(self, *models, agent=None):
        path = os.path.join(self.sid, "subagents", f"agent-{agent}.jsonl") if agent else self.sid + ".jsonl"
        rows = [{"type": "user", "timestamp": "2026-12-27T01:00:00Z", "message": {"content": "x"}}]
        rows += [{"type": "assistant", "effort": "high", "message": {"model": m}} for m in models] + [{"type": "assistant", "message": {"model": "<synthetic>"}}]
        self.write(path, "".join(json.dumps(r) + "\n" for r in rows))
        return self.sid + ".jsonl"

    def test_rules_text(self):
        self.assertEqual(self.hook(), "")
        self.write(os.path.join(self.place, "CLAUDE.md"), "別\n")
        self.assertIn("CLAUDE.md が、体制の正本の版と違う", self.hook())
        self.assertIn("team.py fix " + self.place, self.hook(os.path.join(self.place, "session-v")))
        self.assertIn("CLAUDE.md が", self.hook(self.home))                              # 会話が外へ cd しても外れない
        os.remove(os.path.join(self.place, "CLAUDE.md"))
        self.assertIn("CLAUDE.md が", self.hook())
        os.remove(os.path.join(self.prof, "CLAUDE.md"))                                  # 両方無い時も、同じと読まない
        self.assertIn("CLAUDE.md が", self.hook())

    def test_unreadable_input_is_still_checked(self):
        self.assertEqual(self.hook(raw="x"), "")
        self.write(os.path.join(self.place, "CLAUDE.md"), "別\n")
        self.assertIn("CLAUDE.md が", self.hook(raw="x"))

    def test_unreadable_profile_stops(self):
        self.write(os.path.join(self.prof, "project.toml"), "x")
        self.assertIn("照らせない", self.hook())
        self.assertIn("照らせない", self.hook(self.home))

    def test_models_of_the_main_talk(self):
        self.assertEqual(self.hook(transcript_path=self.sid + ".jsonl"), "")             # まだ応答の記録が無い
        for m, word in ((OPUS, ""), (SONNET, ""), ("claude-opus-5-5", "固定は claude-opus-5-6"), ("claude-haiku-5-5", "")):
            t = self.talk("claude-opus-5-5", m)
            got = self.hook(transcript_path=t)
            self.assertTrue(word in got if word else got == "", (m, got))
        self.assertIn("固定は", self.hook(self.home, transcript_path=self.talk("claude-opus-5-5")))
        v = os.path.join(self.place, "session-v", "x")
        os.makedirs(v)
        self.assertIn("【V 検証】の主のモデルが claude-opus-5-6", self.hook(v, transcript_path=self.talk(OPUS)))
        self.assertEqual(self.hook(v, transcript_path=self.talk(SONNET + "[1m]")), "")
        self.assertIn("固定は", self.hook(model="claude-sonnet-5-5", transcript_path=self.talk(SONNET)))    # 入力に在ればそれを読む

    def test_models_of_a_helper(self):
        t = self.talk(SONNET)
        self.talk("claude-opus-5-5", agent="q1")
        v = os.path.join(self.place, "session-v")
        self.assertIn("claude-opus-5-5、固定は claude-opus-5-6", self.hook(v, transcript_path=t, agent_id="q1"))
        self.talk(OPUS, agent="q1")
        self.assertEqual(self.hook(v, transcript_path=t, agent_id="q1"), "")             # 副は、主の役のモデルに縛られない

    def test_effort_of_the_main_talk(self):
        """project.toml の深さ：Opus の役は high、Sonnet の役は medium（B 8095689098）。"""
        e = lambda x: {"level": x}
        opus, sonnet = self.talk(OPUS), None
        self.assertEqual(self.hook(effort=e("high"), transcript_path=opus), "")
        self.assertIn("主の深さが medium、固定は high", self.hook(effort=e("medium"), transcript_path=opus))
        self.talk(OPUS, agent="q9")
        self.assertEqual(self.hook(effort=e("high"), transcript_path=opus, agent_id="q9"), "")
        self.assertIn("副の深さが medium、固定は high", self.hook(effort=e("medium"), transcript_path=opus, agent_id="q9"))
        self.assertIn("副の深さが medium", self.hook(os.path.join(self.place, "session-v"), effort=e("medium"), transcript_path=opus, agent_id="q9"))
        self.assertEqual(self.hook(transcript_path=opus), "")                                               # 入力に無ければ何もしない
        sonnet = self.talk(SONNET)
        self.assertEqual(self.hook(effort=e("medium"), transcript_path=sonnet), "")
        self.assertIn("固定は medium", self.hook(effort=e("high"), transcript_path=sonnet))
        v = os.path.join(self.place, "session-v")
        self.assertIn("【V 検証】の主の深さが xhigh、固定は medium", self.hook(v, effort=e("xhigh"), transcript_path=sonnet))
        toml = os.path.join(self.prof, "project.toml")                                                      # V だけ上げた時：役の場所の中では V の値だけ
        a, b = open(toml).read().split("[roles.v]")
        self.write(toml, a + "[roles.v]" + b.replace('effort = "medium"', 'effort = "high"', 1))
        self.assertEqual(self.hook(v, effort=e("high"), transcript_path=sonnet), "")
        self.assertIn("【V 検証】の主の深さが medium、固定は high", self.hook(v, effort=e("medium"), transcript_path=sonnet))
        self.assertEqual(self.hook(effort=e("medium"), transcript_path=sonnet), "")

    def test_the_first_record_is_waited_for(self):
        t = self.sid + ".jsonl"
        late = subprocess.Popen([sys.executable, "-c", "import sys, time, os; time.sleep(.7); os.makedirs(os.path.dirname(sys.argv[1]), exist_ok=True); "
                                 "open(sys.argv[1] + '.t', 'w').write(sys.argv[2] + chr(10)); os.rename(sys.argv[1] + '.t', sys.argv[1])", t,
                                 json.dumps({"type": "assistant", "message": {"model": "claude-opus-5-5"}})])
        got = self.hook(transcript_path=t)
        late.wait()
        self.assertIn("固定は claude-opus-5-6", got)

    def test_starting_effort_is_written_only_when_every_helper_is_decided(self):
        """場所の設定の深さは、深さの無い副にも効く：副の深さが 1 つでも決まっていなければ書かない。"""
        agent = os.path.join(self.place, ".claude", "agents", "opus.md")
        got = lambda: json.load(open(os.path.join(self.place, ".claude", "settings.json"))).get("modelSettings")
        self.assertEqual(got(), {OPUS: {"effortLevel": "high"}, SONNET: {"effortLevel": "medium"}})
        self.assertIn("\neffort: high\n---\n", open(agent).read())
        toml = os.path.join(self.prof, "project.toml")
        full = open(toml).read()
        self.write(toml, full.replace(', fable = "high" }', " }"))
        self.assertIn("違う\t.claude/settings.json", self.team("check", self.place)[1])
        self.team("fix", self.place)
        self.assertIsNone(got())
        a, b = full.split("[roles.v]")                                                   # 同じモデルの役で深さが違えば、その版は書かない
        self.write(toml, a + "[roles.v]" + b.replace('effort = "medium"', 'effort = "high"', 1))
        self.team("fix", self.place)
        self.assertEqual(got(), {OPUS: {"effortLevel": "high"}})

    def test_how_helpers_are_started(self):
        ok = {"subagent_type": "opus", "prompt": "x"}
        self.assertEqual(self.hook(tool_name="Agent", tool_input=ok), "")
        self.assertIn("副は副を起こさない", self.hook(tool_name="Agent", tool_input=ok, agent_id="q"))
        self.assertIn("版が決まらず", self.hook(tool_name="Agent", tool_input=dict(ok, model="opus")))
        self.assertIn("深さの引数", self.hook(tool_name="Agent", tool_input=dict(ok, effort="low")))

    def test_models_finds_a_place_whose_name_has_a_dot(self):
        """会話の記録の置き場の名は、点も - になる（#312）。"""
        self.place = os.path.join(self.home, "te.am_x")
        self.build()
        self.sid = os.path.join(self.home, ".claude", "projects", re.sub(r"[^A-Za-z0-9]", "-", self.home) + "-te-am-x", "s1")
        self.talk(OPUS)
        code, out = self.team("models", self.place)
        self.assertEqual(code, 0, out)
        self.assertIn("会話と副 1、", out)

    def test_table_of_models(self):
        self.assertEqual(self.team("models", self.place)[0], 1)                          # 記録が無ければ「同じ」と読まない
        self.talk(OPUS)
        self.talk(SONNET, agent="q1")
        self.write(os.path.join(self.sid, "subagents", "agent-q1.meta.json"), json.dumps({"agentType": "sonnet"}))
        code, out = self.team("models", self.place)
        self.assertEqual(code, 0, out)
        self.assertIn(f"| 2026-12-27T01:00:00 | 副 sonnet | {SONNET}（1） | high（1） | 同じ |", out)
        self.assertNotIn("s1", out)
        self.talk(OPUS, "claude-fable-5-1")
        self.assertEqual(self.team("models", self.place)[0], 1)


class VersionTests(Base):
    """#328：始めの表示の 1 行（team.py line）と、models が読む版。写し・pin・hook の写し・場所の写しのずれを作り、どれも見つかる事。
    main が先なだけでは外れない事は、line が main と網を読まない事で。"""
    def setUp(self):
        super().setUp()
        self.build()
        self.opt = os.path.join(self.d, "opt")
        os.makedirs(self.opt)
        os.rename(self.tool, os.path.join(self.opt, "arh-tool"))
        self.tool = os.path.join(self.opt, "arh-tool")
        self.prof = os.path.join(self.tool, "profiles", "basilisk-cupy")
        self.write(os.path.join(self.tool, "arh", "__init__.py"), '__version__ = "9.9.9"\n')
        self.git("init", "-q", "-b", "main")
        self.write(os.path.join(self.tool, ".gitignore"), "__pycache__/\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "a")
        self.head = self.git("rev-parse", "HEAD")
        self.pin = self.write(os.path.join(self.opt, "arh-tool-local", "pin"), self.head + "\n")
        for n in ("session_start.py", "no_wait.py"):
            os.makedirs(os.path.join(self.opt, "arh-hooks"), exist_ok=True)
            shutil.copy(os.path.join(self.tool, "tools", "ops", "hooks", n), os.path.join(self.opt, "arh-hooks", n))
        shutil.rmtree(self.place)                                    # 道具を移した後の道で、場所の写しを作り直す
        self.build()

    def git(self, *args):
        return subprocess.run(["git", "-C", self.tool, "-c", "user.name=t", "-c", "user.email=t-at-example", "-c", "commit.gpgsign=false", *args],
                              check=True, capture_output=True, text=True,
                              env={"PATH": "/usr/bin:/bin", "HOME": self.home, "GIT_CONFIG_NOSYSTEM": "1"}).stdout.strip()

    def line(self):
        code, out = self.team("line", os.path.join(self.place, "session-v"))
        self.assertEqual(code, 0, out)
        return out.strip()

    def test_each_drift_is_named(self):
        self.assertEqual(self.line(), f"【版】規則と道具 v9.9.9（{self.head[:7]}）。ずれ：無い。")
        for path, word in ((self.pin, "pin（"), (os.path.join(self.opt, "arh-hooks", "no_wait.py"), "hook の写し（no_wait.py）"),
                           (os.path.join(self.opt, "arh-hooks", "session_start.py"), "hook の写し（session_start.py）"),
                           (os.path.join(self.place, "CLAUDE.md"), "場所の写し（CLAUDE.md）"),
                           (os.path.join(self.tool, "arh", "__init__.py"), "写しに手の変更")):
            with self.subTest(word):
                with open(path, "rb") as f:
                    before = f.read()
                self.write(path, "0" * 40 + "\n")
                t = self.line()
                self.assertIn(word, t)
                self.assertRegex(t, "。.+と .+へ。$")
                with open(path, "wb") as f:
                    f.write(before)
        self.assertIn("ずれ：無い", self.line())

    def test_models_reads_the_last_start_line(self):
        sid = os.path.join(self.home, ".claude", "projects", re.sub(r"[^A-Za-z0-9]", "-", self.place), "s1.jsonl")

        def start(text):
            return {"type": "attachment", "attachment": {"type": "hook_additional_context", "hookEvent": "SessionStart", "content": [text]}}

        def table(*rows):
            answer = {"type": "assistant", "message": {"model": OPUS}}
            self.write(sid, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in [*rows, answer]))
            code, out = self.team("models", self.place, "--opt", self.opt)
            self.assertEqual(code, 0, out)
            return out
        now = f"【正本から立ち上がる】\n\n【版】規則と道具 v9.9.9（{self.head[:7]}）。ずれ：無い。"
        old = "【正本から立ち上がる】\n\n【版】規則と道具 v9.9.8（1234567）。ずれ：無い。"
        self.assertIn(f"{self.head[:7]}（写しと同じ）", table(start(old), start(now)))
        self.assertIn("1234567：読み直しが要る", table(start(now), start(old)))
        self.assertIn("版の行が無い：読み直しが要る", table(start("【正本から立ち上がる】")))
        talk = {"type": "user", "message": {"content": now}}                      # 会話の文の同じ字は読まない
        out = table(start(old), talk)
        self.assertIn("1234567：読み直しが要る", out)
        self.assertIn("読み直しが要る会話 1", out)


class SwapTextTests(Base):
    """shared-tool-swap.md の、5 役の場所を読む行と控えを移す行を、字のまま偽の場所に流す（#331）。"""

    def setUp(self):
        super().setUp()
        self.build()
        with open(os.path.join(HERE, "..", "docs", "shared-tool-swap.md"), encoding="utf-8") as f:
            self.pre, self.back = re.findall(r"^```bash\n(.*?)^```$", f.read(), re.M | re.S)
        self.agents = os.path.join(self.place, ".claude", "agents")

    def sh(self, block):
        text = 'set -u\nstop(){ echo "=== 止めた：$1"; exit 1; }\n' + block.replace("python3", sys.executable) + "echo 通った\n"
        p = subprocess.run(["bash", "-c", text], capture_output=True, text=True,
                           env={"PATH": "/usr/bin:/bin", "HOME": self.home, "ARH_PROFILE": old_team.OLD,
                                "N": self.place, "T": os.path.join(self.tool, "tools", "ops", "team.py")})
        self.assertEqual(p.stderr, "")
        return p.returncode, p.stdout

    def test_anything_extra_stops_before_a_change(self):
        self.assertEqual(self.sh(self.pre)[0], 0)
        makers = {"sonnet.md.before-1.bak": lambda p: self.write(p, "x"), "foo.before-2.md": lambda p: self.write(p, "x"),
                  "x.before-1": os.mkdir, "y.before-1": lambda p: os.symlink("無い先", p), "z.before-1": lambda p: self.write(p, "x")}
        for name, make in makers.items():
            with self.subTest(name):
                p = os.path.join(self.agents, name)
                make(p)
                code, out = self.sh(self.pre)
                self.assertEqual(code, 1, out)
                self.assertIn(name, out)
                self.assertIn("何も替えていない", out)
                self.assertTrue(os.path.lexists(p))
                os.rename(p, os.path.join(self.d, "aside-" + name))

    def test_only_the_tools_own_backups_are_moved_and_named(self):
        own = self.write(os.path.join(self.agents, "opus.md.before-12"), "x")
        code, out = self.sh(self.back)
        self.assertEqual(code, 0, out)
        moved = [n for n in os.listdir(os.path.dirname(self.agents)) if n.startswith("opus.md.before-12.")]
        self.assertEqual(len(moved), 1)
        self.assertIn(f"控えを移した：{own} → {os.path.join(os.path.dirname(self.agents), moved[0])}", out)
        others = [os.path.join(self.agents, n) for n in ("sonnet.md.before-1.bak", "foo.before-2.md", "x.before-1", "y.before-1")]
        self.write(others[0], "x")
        self.write(others[1], "x")
        os.mkdir(others[2])
        os.symlink("無い先", others[3])
        code, out = self.sh(self.back)
        self.assertEqual(code, 1, out)
        self.assertNotIn("控えを移した", out)
        self.assertTrue(all(os.path.lexists(p) for p in others))


class StartTextTests(Base):
    def setUp(self):
        super().setUp()
        self.build()
        self.fake("print('- 問題（止めている）：x#1 a'); print('- 始める：x#2 b ' + ' '.join(sys.argv[1:]))")

    def fake(self, body):
        self.write(os.path.join(self.tool, "tools", "ops", "plan.py"), "import sys\n" + body + "\n")

    def text(self, cwd, **d):
        p = subprocess.run([sys.executable, "-I", os.path.join(self.tool, "tools", "ops", "hooks", "session_start.py")],
                           input=json.dumps({"cwd": cwd, **d}), capture_output=True, text=True,
                           env={"PATH": "/usr/bin:/bin", "HOME": self.home, "ARH_TOOL": self.tool})
        return json.loads(p.stdout)["hookSpecificOutput"]["additionalContext"]

    def test_the_new_place_gets_the_new_text_and_the_board(self):
        new = self.text(self.place)
        self.assertIn(os.path.join(self.prof, "rules.md"), new)
        self.assertNotIn("docs/operations.md", new)
        self.assertIn("- 問題（止めている）：x#1 a\n- 始める：x#2 b --brief", new)
        self.assertNotIn("次の作業", new)
        old = self.text(self.home)
        self.assertIn("docs/operations.md", old)
        self.assertNotIn("問題と、始める票", old)

    def test_the_role_comes_from_the_place_or_the_title(self):
        for cwd, title, want in ((os.path.join(self.place, "session-v"), "【K 整備】", "--role v"), (self.place, "【K 整備】", "--role k"), (self.place, "[V 検証]", "--role v"),
                                 (self.place, "T 理論", "--role t")):
            self.assertIn(want, self.text(cwd, session_title=title), title)
        for title in ("CREST の仕事", "", None):
            self.assertNotIn("--role", self.text(self.place, session_title=title))

    def test_each_board_line_is_cut(self):
        """始めの表示の行にも _cut が掛かる（#312）。"""
        self.fake("print('長' * 500); print('短い行')")
        got = self.text(self.place)
        self.assertIn("長" * 120 + "…（切った）\n短い行", got)
        self.assertNotIn("長" * 121, got)

    def test_an_unreadable_board_says_so(self):
        for body in ("sys.exit(2)", "", "import time; time.sleep(9)"):
            self.fake(body)
            got = self.text(self.place)
            self.assertIn("確かめられなかった", got)
            self.assertIn("無い、とは読まない", got)

    def test_resume_is_registered_here_only(self):
        """利用者の設定の hook は startup・clear・compact で働く。「再開」はこの場所の設定だけ：二重に出ない。"""
        h = json.load(open(os.path.join(self.place, ".claude", "settings.json")))["hooks"]["SessionStart"]
        self.assertEqual([x["matcher"] for x in h], ["resume"])
        self.assertIn("session_start.py", h[0]["hooks"][0]["command"])


if __name__ == "__main__":
    unittest.main()
