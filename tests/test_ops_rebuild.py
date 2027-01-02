"""tools/ops/rebuild.py の単体の試験（#375）。全部の道は一時の場所の下（--root）、外の命令は偽物だけ。網・root・本物の認証に触れない。"""
from __future__ import annotations

import base64
import contextlib
import fcntl
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import types
import unittest
from unittest import mock

OPS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "ops")
sys.path.insert(0, OPS)
sys.dont_write_bytecode = True
import rebuild  # noqa: E402

PROFILE = os.path.join(OPS, "..", "..", "profiles", "basilisk-cupy")
TOOLS = ("apt-get", "dpkg-query", "curl", "gh", "git", "tmux", "hostname", "python3.13")
SECRETS = {"real_name": "Taro Himitsu", "private_email": "himitsu-private-mail", "author_name": "t-author",
           "author_email": "1+t@users.noreply.github.com", "usage": "shiken"}

FAKE = r'''
import base64, json, os, shlex, sys
ROOT = @ROOT@
ST = ROOT + "/state"
name, a = os.path.basename(sys.argv[0]), sys.argv[1:]
def read(p, d=""):
    try:
        return open(p).read()
    except OSError:
        return d
def write(p, text, mode=0o644):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w").write(text)
    os.chmod(p, mode)
def jload(n, d):
    return json.loads(read(ST + "/" + n) or "null") or d
open(ST + "/calls", "a").write(json.dumps([name, *a]) + "\n")
if name in read(ST + "/fail").split():
    sys.exit(1)
me = open(os.path.abspath(sys.argv[0])).read()
def fake(p, text=None):
    write(p, text or me, 0o755)
if name == "dpkg-query":
    print("install ok installed" if a[-1] in read(ST + "/apt").split() else "")
elif name == "apt-get" and a[0] == "install":
    write(ST + "/apt", " ".join(a[2:]))
elif name == "curl" and "-o" in a:
    if "curl-o" in read(ST + "/fail").split():
        sys.exit(22)
    src = ST + "/elan.tar.gz" if a[-1].endswith(".tar.gz") else ST + "/codex.tgz" if a[-1].endswith(".tgz") else os.path.abspath(sys.argv[0])
    open(a[a.index("-o") + 1], "wb").write(open(src, "rb").read())
elif name == "elan-init":
    write(os.environ["ELAN_HOME"] + "/bin/elan", "x")
elif name == "hostname":
    print("192.0.2.7" if a else "himitsu-host")
elif name == "codex" and a[:1] == ["login"]:
    write(os.path.join(ROOT, "root", ".codex", "x"), "x")
    if a[1:] == ["status"]:
        sys.exit(0 if os.path.exists(ST + "/login-codex") else 1)
    write(ST + "/login-codex", "x")
elif name == "python3.13" and a[-1].endswith("/.arh-engine-view"):
    for r in "PTNVK":
        p, text = a[-1] + "/codex/" + r + "/AGENTS.md", "agents " + r + read(ST + "/canon")
        if os.path.exists(p):
            if read(p) != text:
                sys.exit(1)
        else:
            write(p, text)
elif name in ("gh", "claude") and a[:1] == ["auth"]:
    if a[1] == "status":
        sys.exit(0 if os.path.exists(ST + "/login-" + name) else 1)
    write(ST + "/login-" + name, "x")
elif name == "gh" and a[:2] == ["api", "-i"]:
    method, path = a[a.index("-X") + 1], a[-1]
    code = jload("gh-codes", {}).get(method + " " + path, 200 if method == "GET" else 403)
    head = read(ST + "/gh-head") if method == "GET" else ""
    body = read(ST + "/gh-403") or '{"message":"Resource not accessible by personal access token"}'
    print("HTTP/2.0 %s x\n%s\n%s" % (code, head, body if code == 403 else "{}"))
    sys.exit(0 if code < 300 else 1)
elif name == "gh" and a[0] == "api" and "contents/active/writer.json" in a[1]:
    mark = read(ST + "/mark")
    if not mark:
        print('{"message":"Not Found","status":"404"}')
        sys.exit(1)
    print(json.dumps({"content": base64.b64encode(mark.encode()).decode(), "sha": "x"}))
elif name == "gh" and a[0] == "api" and "commits?path=active/writer.json" in a[1]:
    print("[]")
elif name == "gh" and a[0] == "api":
    print("2027-01-01T00:00:00Z")
elif name == "gh" and a[0] == "release":
    print(json.dumps([{"tagName": "v9.9.9", "isLatest": True, "isDraft": False, "isPrerelease": False}]))
elif name == "claude" and a[0] == "agents":
    write(ST + "/agents-env", json.dumps(sorted(os.environ)))
    print(json.dumps(jload("sessions", [])))
elif name == "git":
    d = ""
    while a[0] in ("-c", "-C", "--no-optional-locks"):
        if a[0] == "-C":
            d = a[1]
        a = a[1:] if a[0] == "--no-optional-locks" else a[2:]
    if a[0] == "clone":
        url, dst = a[-2], a[-1]
        write(dst + "/.git/url", url)
        if "harness" in url:
            for p in ("tools/ops/hooks/session_start.py", "tools/ops/hooks/no_wait.py", "arh/hooks/pre-push", "tools/ops/team.py"):
                write(dst + "/" + p, "# " + p + "\n")
            write(dst + "/docs/host-notes-template.md", "# host\n")
            for n in ("project.toml", "engines.toml"):
                write(dst + "/profiles/basilisk-cupy/" + n, read(ROOT + "/profile/" + n))
        else:
            write(dst + "/requirements/cpu.lock", "cpu\n")
            write(dst + "/requirements/gpu.lock", "gpu\n")
            fake(dst + "/tools/ops/ledger.sh")
    elif a[0] == "rev-parse":
        print("a" * 40)
    elif a[0] == "remote":
        print(read(d + "/.git/url"))
    elif a[0] == "config":
        cfg = jload("gitconfig", {})
        if a[2] == "--get":
            if a[3] not in cfg:
                sys.exit(1)
            print(cfg[a[3]])
        else:
            cfg[a[2]] = a[3]
            write(ST + "/gitconfig", json.dumps(cfg))
elif name == "python3.13" and a[0] == "-m":
    fake(a[2] + "/bin/python")
    fake(a[2] + "/bin/pip")
elif name == "python3.13" and a[1].endswith("formal/check.py"):
    write(ST + "/lean-setup", os.environ["ELAN_HOME"])
elif name == "python3.13":
    i = next(j for j, x in enumerate(a) if x.endswith("team.py"))
    verb, place = a[i + 1], a[i + 2]
    if verb == "build":
        write(place + "/.arh-team", "x")
        write(place + "/HOST.md", read(a[a.index("--host-file") + 1]))
        for r in "ptnvk":
            fake(place + "/session-" + r + "/repo/.git/hooks/pre-push")
    elif verb == "check":
        sys.exit(0 if os.path.exists(place + "/.arh-team") else 1)
    elif verb == "models":
        sys.exit(0 if jload("sessions", []) else 1)
elif name == "tmux":
    write(ST + "/tmux-env", json.dumps([sorted(os.environ), a[-1]]))
    cmd = shlex.split(a[-1])
    get = lambda k: cmd[cmd.index(k) + 1]
    place = a[a.index("-c") + 1]
    rows = jload("sessions", []) + [{"cwd": place, "name": get("--name"), "pid": 100 + len(jload("sessions", []))}]
    write(ST + "/sessions", json.dumps(rows))
    model = read(ST + "/wrong-model") or get("--model")
    folder = "".join(c if c.isascii() and c.isalnum() else "-" for c in place)
    write(os.path.join(ROOT, "root", ".claude", "projects", folder, get("--session-id") + ".jsonl"),
          json.dumps({"type": "assistant", "message": {"model": model}}) + "\n")
elif name == "ledger.sh" and a[0] == "meter":
    write(ROOT + "/proc/" + str(os.getpid()) + "/cmdline", "python\0budget.py\0meter\0")
'''


class Person(rebuild.Human):
    def __init__(self, there=True, may="yes", trial="trial", second="trial", at_first=None, at_second=None):
        """at_first・at_second：その問いに答える時に呼ぶ（途中で条件が替わる形を作る）。"""
        self.may, self.trial, self.second = may, trial, second
        self.at_first, self.at_second = at_first, at_second
        self.there, self.asked = there, []

    def present(self):
        return self.there

    def ask(self, question):
        self.asked.append(question)
        for key, text in rebuild.KEYS.items():
            if question == text:
                return SECRETS[key]
        if "もう 1 つ起こします" in question:
            if self.at_second:
                self.at_second()
            return self.second
        if "trial と打つ" in question:
            if self.at_first:
                self.at_first()
            return self.trial
        return self.may if "P を止めた印" in question else "yes"


class Rebuild(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        for d in ("bin", "state", "proc", "root", "home", "profile", "opt"):
            os.makedirs(os.path.join(self.root, d))
        self.fake = f"#!{sys.executable} -I\n" + FAKE.replace("@ROOT@", repr(self.root))
        for n in TOOLS:
            self.write(f"bin/{n}", self.fake, 0o755)
        self.write(rebuild.MARK, "")
        self.write("proc/meminfo", "MemTotal: 33554432 kB\nMemAvailable: 31457280 kB\n")
        self.pins()
        for n in ("project.toml", "engines.toml"):
            shutil.copy(os.path.join(PROFILE, n), os.path.join(self.root, "profile"))
        disk = mock.patch.object(rebuild, "free_bytes", return_value=100 << 30)
        disk.start()
        self.addCleanup(disk.stop)
        env = mock.patch.dict(os.environ, {"PATH": os.path.join(self.root, "bin"), "HOME": os.path.join(self.root, "root")}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def write(self, rel, text, mode=0o644):
        p = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(p, mode)

    def pins(self, claude=None, elan=None, member="elan-init"):
        """偽の固定（claude は偽物の字、elan は偽の elan-init を 1 つ入れた包み）。"""
        archive = os.path.join(self.root, "state", "elan.tar.gz")
        data = self.fake.encode()
        with tarfile.open(archive, "w:gz") as tar:
            info = tarfile.TarInfo(member)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        package = os.path.join(self.root, "state", "codex.tgz")
        with tarfile.open(package, "w:gz") as tar:
            for path in rebuild.CODEX_FILES.values():
                info = tarfile.TarInfo(path)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        text = ""
        for name, digest, url in (("claude_code", claude or hashlib.sha256(data).hexdigest(), "https://example.invalid/claude"),
                                  ("elan", elan or rebuild.sha(archive), "https://example.invalid/elan.tar.gz"),
                                  ("codex", rebuild.sha(package), "https://example.invalid/codex.tgz")):
            text += f'[{name}]\nversion = "9.9.9"\nsha256 = "{digest}"\nurl = "{url}"\nsource = "test"\ncopied = "2027-01-01"\n'
        self.write("profile/rebuild-pins.toml", text)

    def go(self, *args, person=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = rebuild.main([*args, "--root", self.root, "--profile", os.path.join(self.root, "profile"), "--wait", "5"],
                                person or Person())
        return code, out.getvalue()

    def up(self, *args, **kw):
        return self.go("up", "--engine", "claude", *args, **kw)

    def calls(self, name, *head):
        try:
            with open(os.path.join(self.root, "state", "calls"), encoding="utf-8") as f:
                rows = [json.loads(x) for x in f]
        except OSError:
            return []
        return [r for r in rows if r[0] == name and all(h in r for h in head)]

    def snapshot(self):
        out = {}
        for top, dirs, names in os.walk(self.root):
            if top == self.root:
                dirs.remove("state")
            for n in dirs + names:
                p = os.path.join(top, n)
                out[p] = rebuild.sha(p) if os.path.isfile(p) else "dir"
        return out

    def sessions(self, rows):
        self.write("state/sessions", json.dumps(rows))

    def others(self):
        """人が role_start.py で残りの役を起こした形（偽の一覧に足す）。"""
        with open(os.path.join(self.root, "state", "sessions"), encoding="utf-8") as f:
            rows = json.load(f)
        place = os.path.join(self.root, "root", "team")
        self.sessions(rows + [{"cwd": place, "name": f"【{r}】", "pid": 200 + i} for i, r in enumerate("TNVK")])

    def full(self, *args):
        """P まで起こして止まり、残りを人が起こした後の続き。"""
        code, out = self.up(*args)
        self.assertEqual(code, 3, out)
        self.assertIn("role_start.py", out)
        self.others()
        return self.up(*args)

    def test_00_fakes_are_used(self):
        for n in TOOLS:
            self.assertEqual(shutil.which(n), os.path.join(self.root, "bin", n))
        self.assertIsNone(shutil.which("claude"))
        self.assertIsNone(shutil.which("codex"))
        a = rebuild.parse(["check", "--root", self.root])
        c = rebuild.Ctx(a, Person())
        self.assertTrue(all(c.which(n).startswith(self.root + os.sep) for n in TOOLS))
        self.assertTrue(all(p.startswith(self.root) for p in (c.opt, c.home, c.place, c.common, c.statedir, c.proc, c.bin, c.lean)))
        self.assertTrue(all(v.startswith(self.root) or k == "LANG" for k, v in c.env().items() if k != "PYTHONDONTWRITEBYTECODE"))

    def test_all_steps_then_twice_is_same(self):
        code, out = self.full()
        self.assertEqual(code, 0, out)
        self.assertEqual([r[r.index("-s") + 1] for r in self.calls("tmux")], ["crest-main-P"])
        code, out = self.go("check")
        self.assertEqual(code, 0, out)
        before, n = self.snapshot(), [len(self.calls(x)) for x in ("apt-get", "tmux")]
        code, out = self.up()
        self.assertEqual(code, 0, out)
        self.assertEqual([len(self.calls(x)) for x in ("apt-get", "tmux")], n)
        self.assertEqual(len(self.calls("git", "clone")), 2)
        changed = {k for k, v in self.snapshot().items() if before.get(k) != v}
        self.assertFalse({k for k in changed if not k.endswith("/log")}, changed)

    def test_private_values_stay_private(self):
        code, out = self.full()
        self.assertEqual(code, 0, out)
        for word in (*(SECRETS[k] for k in ("real_name", "private_email", "author_email")), "himitsu-host", "192.0.2.7", self.root):
            self.assertNotIn(word, out)
        for rel in ("opt/arh-tool-local/leak-local.toml", "opt/arh-tool-local/ledger.conf", "var/lib/arh-rebuild/HOST.md"):
            self.assertEqual(os.stat(os.path.join(self.root, rel)).st_mode & 0o077, 0, rel)

    def test_failure_then_resume(self):
        self.write("state/fail", "pip")
        code, out = self.up()
        self.assertEqual(code, 1, out)
        self.assertIn("次の 1 手", out)
        self.assertIn("段 6", out)
        self.assertEqual(self.calls("tmux"), [])
        self.write("state/fail", "")
        code, out = self.full()
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.calls("git", "clone")), 2)

    EXISTING = ("opt/arh-tool/x", "opt/arh-hooks/x", "opt/arh-tool-local/x", "opt/crest-lean/x", "srv/arh/x", "var/lib/arh/x",
                "root/team/x", "root/work/x", "root/.claude/x", "root/.codex/x", "home/other/team/x", "home/other/.claude/x",
                "root/.local/bin/claude", "root/.local/bin/codex", "usr/local/bin/codex", "usr/local/bin/bwrap", "bin/claude", "bin/codex")

    def remove_top(self, rel):
        top = os.path.join(self.root, *rel.split("/")[:2])
        shutil.rmtree(top) if os.path.isdir(top) else os.remove(top)

    def test_existing_host_stops_at_step0_without_changes(self):
        for rel in self.EXISTING:
            with self.subTest(rel):
                self.write(rel, self.fake, 0o755)
                before = self.snapshot()
                code, out = self.up("--place", os.path.join(self.root, "root", "elsewhere"))
                self.assertEqual(code, 1, out)
                self.assertIn("空のサーバでない", out)
                self.assertNotIn("段 1", out)
                code, out = self.go("check", "--json")
                self.assertEqual(code, 1, out)
                states = [r["state"] for r in json.loads(out)["steps"]]
                self.assertEqual(states, ["違う"] + ["照らしていない"] * 10)
                self.assertEqual(self.snapshot(), before)
                self.assertFalse(os.path.exists(os.path.join(self.root, "state", "calls")), "命令が呼ばれた")
                self.remove_top(rel)

    def test_cannot_look_is_different(self):
        with mock.patch.object(rebuild, "watched", side_effect=PermissionError("/secret/path")):
            code, out = self.up()
        self.assertEqual(code, 1, out)
        self.assertIn("照らせない（PermissionError）", out)
        self.assertNotIn("/secret/path", out)
        self.assertEqual(self.calls("apt-get"), [])

    def test_old_start_record_and_later_team(self):
        code, out = self.up("--until", "p")
        self.assertEqual(code, 0, out)
        self.write("root/.codex/x", "x")
        code, out = self.up()
        self.assertEqual(code, 1, out)
        self.assertIn("作った物でない", out)
        self.remove_top("root/.codex/x")
        path = os.path.join(self.root, "var/lib/arh-rebuild/journal.json")
        with open(path, encoding="utf-8") as f:
            journal = json.load(f)
        self.write("var/lib/arh-rebuild/journal.json", json.dumps({"started": journal["started"]}))
        n = len(self.calls("git", "clone"))
        code, out = self.up()          # 始めた記録だけ古く残り、体制は「後から出来た物」
        self.assertEqual(code, 1, out)
        self.assertIn("体制", out)
        self.assertEqual(len(self.calls("git", "clone")), n)

    def test_root_needs_mark_and_no_os_tree(self):
        mark = os.path.join(self.root, rebuild.MARK)
        os.remove(mark)
        code, out = self.up()
        self.assertEqual(code, 2, out)
        self.write(rebuild.MARK, "")
        for rel in ("usr/bin/x", "etc/os-release"):
            with self.subTest(rel):
                self.write(rel, "x")
                code, out = self.up()
                self.assertEqual(code, 2, out)
                self.remove_top(rel)
        self.assertFalse(os.path.exists(os.path.join(self.root, "state", "calls")))

    def test_child_env_is_closed(self):
        os.environ.update(ANTHROPIC_API_KEY="himitsu-key", GH_TOKEN="himitsu-token")
        code, out = self.up()
        self.assertEqual(code, 3, out)
        with open(os.path.join(self.root, "state", "agents-env"), encoding="utf-8") as f:
            agents = json.load(f)
        self.assertIn("PYTHONDONTWRITEBYTECODE", agents)
        self.assertNotIn("ANTHROPIC_API_KEY", agents)
        with open(os.path.join(self.root, "state", "tmux-env"), encoding="utf-8") as f:
            env, command = json.load(f)
        self.assertFalse({"ANTHROPIC_API_KEY", "GH_TOKEN"} & set(env))
        self.assertTrue(command.startswith(os.path.join(self.root, "usr/bin/env") + " -i "), command[:80])
        self.assertNotIn("himitsu", command)
        self.assertEqual(os.environ["GH_TOKEN"], "himitsu-token")       # 呼ぶ間だけ替えて、戻す

    def test_only_p_is_started_and_role_start_is_not_called(self):
        with mock.patch.object(rebuild.role_start, "start") as start:
            code, out = self.up()
        self.assertEqual(code, 3, out)
        self.assertIn("残りの 4 役", out)
        self.assertEqual([r[r.index("-s") + 1] for r in self.calls("tmux")], ["crest-main-P"])
        start.assert_not_called()

    def test_p_is_always_asked_with_what_was_seen(self):
        empty, used = (os.path.join(self.root, "root", n) for n in ("empty", "used-state"))
        os.makedirs(empty)
        self.write("root/used-state/T.json", "{}")
        cases = ((("--role-state", used), "指定の場所を見た：止めた印は無い"),
                 (("--role-state", empty), "指定の場所が空か、印の置き場と分からない"),
                 (("--role-state", os.path.join(self.root, "root", "nowhere")), "指定の場所が空か、印の置き場と分からない"),
                 ((), "--role-state の指定が無い"))
        for args, want in cases:
            for answer in ("", "no"):                          # 指定が在っても聞き、yes でなければ起こさない
                with self.subTest((want, answer)):
                    person = Person(may=answer)
                    code, out = self.up(*args, person=person)
                    self.assertEqual(code, 3, out)
                    asked = [q for q in person.asked if "P を止めた印" in q]
                    self.assertEqual(len(asked), 1)
                    self.assertIn(want, asked[0])
                    self.assertNotIn("前に P を起こした記録", asked[0])
                    self.assertEqual(self.calls("tmux"), [])
        code, out = self.up("--role-state", used, "--until", "p")
        self.assertEqual(code, 0, out)
        self.sessions([])
        person = Person(may="")
        code, out = self.up("--role-state", used, person=person)
        self.assertEqual(code, 3, out)
        self.assertIn("前に P を起こした記録が在る", person.asked[-1])
        self.assertEqual(len(self.calls("tmux")), 1)

    def test_p_not_started_when_held_or_unsure(self):
        state = os.path.join(self.root, "root", "roles")
        self.write("root/roles/P.hold", "0123abcd")
        code, out = self.up("--role-state", state)
        self.assertEqual(code, 3, out)
        self.assertIn("わざと止めた役", out)
        self.remove_top("root/roles/P.hold")
        person = Person(may="no")
        code, out = self.up(person=person)
        self.assertEqual(code, 3, out)
        self.assertIn("確かめられない", out)
        self.assertEqual(self.calls("tmux"), [])

    def test_p_hold_seen_even_if_state_list_unreadable(self):
        state = os.path.join(self.root, "root", "roles")
        hold = os.path.join(state, "P.hold")
        self.write("root/roles/P.hold", "0123abcd")
        listdir, there = os.listdir, rebuild.there

        def no_list(path="."):
            if path == state:
                raise PermissionError(path)
            return listdir(path)

        def no_look(path):
            if path == hold:
                raise PermissionError(path)
            return there(path)

        for name, target, fake, want in (("一覧が読めない", rebuild.os, no_list, "わざと止めた役"),
                                         ("印が見られない", rebuild, no_look, "止めた印を見られない")):
            with self.subTest(name), mock.patch.object(target, "listdir" if fake is no_list else "there", fake):
                person = Person()                            # 聞かれたら yes と答える人でも、起こさない
                code, out = self.up("--role-state", state, person=person)
                self.assertEqual(code, 3, out)
                self.assertIn(want, out)
                self.assertFalse([q for q in person.asked if "P を止めた印" in q])
                self.assertEqual(self.calls("tmux"), [])

    def test_p_not_started_when_running_or_list_unreadable(self):
        place = os.path.join(self.root, "root", "team")
        for rows, want in (([{"cwd": place, "name": "【P統括】", "pid": 1}], 1), ([{"cwd": place}], 3)):
            with self.subTest(want):
                self.sessions(rows)
                code, out = self.up()
                self.assertEqual(code, want, out)
                self.assertEqual(self.calls("tmux"), [])

    def test_tool_commit_change_stops(self):
        code, out = self.up("--until", "p")
        self.assertEqual(code, 0, out)
        path = os.path.join(self.root, "var/lib/arh-rebuild/journal.json")
        with open(path, encoding="utf-8") as f:
            journal = json.load(f)
        self.assertEqual(journal["tool_commit"], "a" * 40)
        self.write("var/lib/arh-rebuild/journal.json", json.dumps({**journal, "tool_commit": "b" * 40}))
        code, out = self.up()
        self.assertEqual(code, 1, out)
        self.assertIn("版か pin が違う", out)

    def test_put_never_overwrites(self):
        c = rebuild.Ctx(rebuild.parse(["check", "--root", self.root]), Person())
        target = os.path.join(self.root, "opt", "f")
        self.write("opt/f", "mine")
        with mock.patch.object(rebuild.os.path, "lexists", return_value=False):   # 確かめの後に出来た形
            self.assertRaises(rebuild.Stop, c.put, target, b"other")
        with open(target, encoding="utf-8") as f:
            self.assertEqual(f.read(), "mine")

    def test_no_person_no_login_and_no_answers(self):
        code, out = self.up(person=Person(False))
        self.assertEqual(code, 3, out)
        self.assertEqual(self.calls("gh", "login") + self.calls("claude", "login"), [])
        self.write("state/login-gh", "x")
        self.write("state/login-claude", "x")
        code, out = self.up(person=Person(False))
        self.assertEqual(code, 3, out)
        self.assertFalse(os.path.exists(os.path.join(self.root, "opt/arh-tool")))

    def test_ai_environment_is_not_a_person(self):
        with mock.patch.object(sys.stdin, "isatty", return_value=True), mock.patch.object(sys.stdout, "isatty", return_value=True):
            self.assertTrue(rebuild.Human().present())
            os.environ["CLAUDECODE"] = "1"
            self.assertFalse(rebuild.Human().present())

    def test_until_p_then_continue(self):
        code, out = self.up("--until", "p")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.calls("tmux")), 1)
        self.assertIn("rebuild.sh up --engine claude", out)
        code, out = self.up(person=Person(False))
        self.assertEqual(code, 3, out)
        self.assertIn("role_start.py", out)
        self.sessions([])                                     # P が止まった形：AI や端末なしからは起こさない
        code, out = self.up(person=Person(False))
        self.assertEqual(code, 3, out)
        self.assertIn("貼る 1 行", out)
        self.assertEqual(len(self.calls("tmux")), 1)

    def test_wrong_model_stops_after_one(self):
        self.write("state/wrong-model", "claude-other")
        code, out = self.up()
        self.assertEqual(code, 1, out)
        self.assertEqual(len(self.calls("tmux")), 1)
        code, out = self.up()
        self.assertEqual(code, 1, out)
        self.assertEqual(len(self.calls("tmux")), 1)

    def test_no_or_broken_pin_stops(self):
        for text in ("", '[claude_code]\nversion = "latest"\n'):
            with self.subTest(text):
                self.write("profile/rebuild-pins.toml", text)
                code, out = self.up()
                self.assertEqual(code, 1, out)
                self.assertIn("固定が無いか読めない", out)
                self.assertEqual(self.calls("curl", "-o"), [])

    def test_pinned_version_not_downloadable(self):
        self.write("state/fail", "curl-o")
        code, out = self.up()
        self.assertEqual(code, 1, out)
        self.assertIn("取れない", out)
        self.assertIn("PR で替える", out)
        self.assertFalse(os.path.exists(os.path.join(self.root, "usr/local/bin/claude")))

    def test_claude_appearing_during_fetch_is_kept(self):
        real, dst = rebuild.fetch, os.path.join(self.root, "usr/local/bin/claude")

        def fetch(c, name):
            tmp = real(c, name)
            self.write("usr/local/bin/claude", "intruder", 0o755)
            return tmp

        with mock.patch.object(rebuild, "fetch", fetch):
            code, out = self.up()
        self.assertEqual(code, 1, out)
        self.assertIn("取る間に出来た", out)
        with open(dst, encoding="utf-8") as f:
            self.assertEqual(f.read(), "intruder")
        self.assertEqual(self.calls("claude"), [])

    def test_sha_mismatch_installs_nothing(self):
        self.pins(claude="0" * 64)
        code, out = self.up()
        self.assertEqual(code, 1, out)
        self.assertIn("SHA-256 が固定と違う", out)
        self.assertFalse(os.path.exists(os.path.join(self.root, "usr/local/bin/claude")))

    def test_real_pins_file_is_readable(self):
        c = rebuild.Ctx(rebuild.parse(["check", "--root", self.root]), Person())
        for name, version in (("claude_code", "2.1.358"), ("elan", "4.5.0")):
            self.assertEqual(rebuild.pin(c, name)["version"], version)

    def test_lines_at_step0(self):
        gib, kib = 1 << 30, 1 << 20
        cases = (([], 19, 32, 20, False), ([], 20, 7, 0, True), ([], 20, 6, 20, False),
                 (["--with", "lean"], 29, 32, 20, False), (["--with", "lean"], 30, 7, 10, True),
                 (["--with", "lean"], 30, 32, 9, False))
        for extra, disk, total, avail, passes in cases:
            with self.subTest((extra, disk, total, avail)):
                self.write("proc/meminfo", f"MemTotal: {total * kib} kB\nMemAvailable: {avail * kib} kB\n")
                with mock.patch.object(rebuild, "free_bytes", return_value=disk * gib):
                    c = rebuild.Ctx(rebuild.parse(["check", "--root", self.root, "--profile", os.path.join(self.root, "profile"), *extra]), Person())
                    with contextlib.redirect_stderr(io.StringIO()) as err:
                        if passes:
                            rebuild.do0(c)
                        else:
                            self.assertRaises(rebuild.Stop, rebuild.do0, c)
                self.assertIn("9.9.9（写した日 2027-01-01）", err.getvalue())
                journal = os.path.join(self.root, "var/lib/arh-rebuild/journal.json")
                self.assertEqual(os.path.exists(journal), passes)
                if passes:
                    os.remove(journal)

    def test_lines_are_not_checked_on_resume(self):
        code, out = self.up("--until", "p")
        self.assertEqual(code, 0, out)
        self.write("proc/meminfo", "MemTotal: 1 kB\n")
        with mock.patch.object(rebuild, "free_bytes", return_value=0):
            code, out = self.full()
        self.assertEqual(code, 0, out)

    def test_lean_installs_once(self):
        code, out = self.full("--with", "lean")
        self.assertEqual(code, 0, out)
        home = os.path.join(self.root, "opt/crest-lean/elan")
        self.assertEqual(self.calls("elan-init"), [["elan-init", "-y", "--no-modify-path", "--default-toolchain", "none"]])
        with open(os.path.join(self.root, "state/lean-setup"), encoding="utf-8") as f:
            self.assertEqual(f.read(), home)
        n = len(self.calls("python3.13"))
        code, out = self.up("--with", "lean")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.calls("elan-init")), 1)
        self.assertFalse([r for r in self.calls("python3.13")[n:] if r[-1] == "setup"])

    def test_lean_wrong_sha_or_member_runs_nothing(self):
        for kw, word in ((dict(elan="0" * 64), "SHA-256"), (dict(member="other"), "elan-init の 1 つでない")):
            with self.subTest(word):
                self.pins(**kw)
                code, out = self.up("--with", "lean")
                self.assertEqual(code, 1, out)
                self.assertIn(word, out)
                self.assertEqual(self.calls("elan-init"), [])

    def test_step10_shows_replaced_claude(self):
        code, out = self.full()
        self.assertEqual(code, 0, out)
        self.assertIn("自動の更新", out)
        with open(os.path.join(self.root, "usr/local/bin/claude"), "a", encoding="utf-8") as f:
            f.write("# updated\n")
        code, out = self.go("check", "--json")
        self.assertEqual(code, 1, out)
        last = json.loads(out.splitlines()[-1])["steps"][10]
        self.assertEqual(last["state"], "違う")
        self.assertIn("claude の SHA-256", last["note"])

    def test_existing_user_settings_are_not_rewritten(self):
        code, out = self.up("--until", "p")
        self.assertEqual(code, 0, out)
        self.write("root/.claude/settings.json", "{}\n")
        code, out = self.up()
        self.assertEqual(code, 1, out)
        with open(os.path.join(self.root, "root/.claude/settings.json"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "{}\n")

    def codex(self, engine="codex", *args, **kw):
        return self.go("up", "--engine", engine, *args, **kw)

    def agents(self):
        return [os.path.join(self.root, "root", "team", f"session-{r}", "AGENTS.md") for r in "ptnvk"]

    def test_codex_only_stops_before_start(self):
        code, out = self.codex()
        self.assertEqual(code, 3, out)
        self.assertIn("段 9", out)
        self.assertIn("#356", out)
        for row in ("無い\tCodex の門の対応（#354）", "無い\tCodex の起動と復帰（#356）", "済み\t役の AGENTS.md が正本と同じ"):
            self.assertIn(row, out)
        self.assertNotIn("claude の SHA-256", out)
        self.assertEqual(self.calls("tmux") + self.calls("claude"), [])
        self.assertEqual([r[-1] for r in self.calls("curl", "-o")], ["https://example.invalid/codex.tgz"])
        self.assertEqual(self.calls("codex", "login", "--device-auth"), [["codex", "login", "--device-auth"]])
        self.assertTrue(all(os.path.isfile(p) for p in self.agents()))
        with open(os.path.join(self.root, "var/lib/arh-rebuild/journal.json"), encoding="utf-8") as f:
            made = json.load(f)["made"]                       # 作る前に控えた（claim）
        for rel in ("root/.codex", "usr/local/bin/codex", "usr/local/bin/bwrap", "root/team"):
            self.assertIn(os.path.join(self.root, rel), made)
        with open(os.path.join(self.root, "opt/arh-tool-local/leak-local.toml"), encoding="utf-8") as f:
            self.assertIn("/.codex", f.read())
        before, n = self.snapshot(), len(self.calls("apt-get"))
        code, out = self.codex()
        self.assertEqual(code, 3, out)
        self.assertEqual((len(self.calls("apt-get")), len(self.calls("curl", "-o"))), (n, 1))
        self.assertFalse({k for k, v in self.snapshot().items() if before.get(k) != v and not k.endswith("/log")})
        code, out = self.go("check", "--json")                  # --engine なしは、始めた時の指定
        self.assertEqual(code, 3, out)
        steps = json.loads(out)["steps"]
        self.assertEqual([s["state"] for s in steps[:9]], ["済み"] * 9, out)
        self.assertIn("無い", steps[9]["note"])
        self.assertIn("#354", steps[10]["note"])

    def test_both_starts_claude_only(self):
        code, out = self.codex("both")                       # P だけ起こして止まる
        self.assertEqual(code, 3, out)
        self.assertIn("role_start.py", out)
        self.others()
        code, out = self.codex("both")
        self.assertEqual(code, 0, out)
        self.assertEqual([r[r.index("-s") + 1] for r in self.calls("tmux")], ["crest-main-P"])
        self.assertFalse([r for r in self.calls("tmux") if "codex" in " ".join(r)])
        self.assertIn("無い\tCodex の起動と復帰（#356）", out)
        self.assertIn("段 9 起動：済み（無い：", out)
        self.assertTrue(all(os.path.isfile(p) for p in self.agents()))
        code, out = self.go("check")
        self.assertEqual(code, 0, out)
        self.assertIn("段 9 起動：済み（無い：", out)          # check にも、Codex を起こしていない注
        n = [len(self.calls(x)) for x in ("apt-get", "tmux")] + [len(self.calls("curl", "-o"))]
        code, out = self.codex("both")
        self.assertEqual(code, 0, out)
        self.assertEqual([len(self.calls(x)) for x in ("apt-get", "tmux")] + [len(self.calls("curl", "-o"))], n)

    def test_claude_only_has_no_codex(self):
        code, out = self.full()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.calls("codex"), [])
        self.assertNotIn("Codex の門", out)
        self.assertFalse([p for p in (*self.agents(), os.path.join(self.root, "usr/local/bin/codex")) if os.path.lexists(p)])

    def test_codex_login_needs_person(self):
        code, out = self.codex(person=Person(False))
        self.assertEqual(code, 3, out)
        self.assertEqual(self.calls("codex", "--device-auth"), [])

    def test_codex_bad_package_or_replaced_binary(self):
        with open(os.path.join(self.root, "state", "codex.tgz"), "ab") as f:
            f.write(b"x")
        code, out = self.codex()
        self.assertEqual(code, 1, out)
        self.assertIn("SHA-256 が固定と違う", out)
        self.assertFalse(os.path.exists(os.path.join(self.root, "usr/local/bin/codex")))
        self.pins()
        code, out = self.codex()
        self.assertEqual(code, 3, out)
        with open(os.path.join(self.root, "usr/local/bin/codex"), "a", encoding="utf-8") as f:
            f.write("# updated\n")
        code, out = self.go("check")
        self.assertEqual(code, 1, out)
        self.assertIn("固定の包みから入れた物と違う", out)

    def test_changed_agents_not_rewritten(self):
        code, out = self.codex()
        self.assertEqual(code, 3, out)
        with open(self.agents()[0], "w", encoding="utf-8") as f:
            f.write("hand\n")
        code, out = self.codex()
        self.assertEqual(code, 1, out)
        self.assertIn("段 7", out)
        with open(self.agents()[0], encoding="utf-8") as f:
            self.assertEqual(f.read(), "hand\n")

    def check_steps(self):
        code, out = self.go("check", "--json")
        self.assertEqual(code, 1, out)
        return json.loads(out.splitlines()[-1])["steps"]

    def test_check_does_not_run_replaced_codex(self):
        code, out = self.codex()
        self.assertEqual(code, 3, out)
        for name in ("codex", "bwrap"):                # どちらが違っても codex は流さない
            with self.subTest(name):
                path = os.path.join(self.root, "usr/local/bin", name)
                with open(path, encoding="utf-8") as f:
                    good = f.read()
                self.write(f"usr/local/bin/{name}", good + "# updated\n", 0o755)
                n = len(self.calls("codex"))
                steps = self.check_steps()
                self.assertEqual(len(self.calls("codex")), n)
                self.assertIn("流していない：codex", steps[3]["note"])
                self.write(f"usr/local/bin/{name}", good, 0o755)

    def test_check_does_not_run_replaced_claude(self):
        code, out = self.full()
        self.assertEqual(code, 0, out)
        with open(os.path.join(self.root, "usr/local/bin/claude"), "a", encoding="utf-8") as f:
            f.write("# updated\n")
        n = len(self.calls("claude"))
        steps = self.check_steps()
        self.assertEqual(len(self.calls("claude")), n)
        self.assertIn("流していない：claude", steps[3]["note"])
        self.assertIn("claude を流していない", steps[9]["note"])

    def test_codex_only_different_row_is_not_exit_3(self):
        code, out = self.codex()
        self.assertEqual(code, 3, out)
        self.write("root/team/session-p/repo/.git/hooks/pre-push", f"#!{sys.executable} -I\nraise SystemExit(1)\n", 0o755)
        code, out = self.codex()
        self.assertEqual(code, 1, out)
        self.assertIn("違う\tP の push の前の門", out)
        self.assertIn("段 9 起動：違う", out)

    def test_codex_half_write_leaves_nothing_and_resumes(self):
        real, body = os.fdopen, self.fake.encode()     # 偽の包みの中の codex の中身

        def fdopen(fd, mode="r", *args, **kw):
            f = real(fd, mode, *args, **kw)
            if mode == "wb":
                write = f.write

                def half(data):
                    if data != body:
                        return write(data)
                    write(data[:len(data) // 2])
                    raise OSError("落ちた形")

                f.write = half
            return f

        with mock.patch.object(rebuild.os, "fdopen", fdopen):
            code, out = self.codex()
        self.assertEqual(code, 1, out)
        paths = [os.path.join(self.root, "usr/local/bin", n) for n in ("codex", "bwrap")]
        self.assertFalse([p for p in paths if os.path.lexists(p)])
        code, out = self.codex()
        self.assertEqual(code, 3, out)
        self.assertEqual([rebuild.sha(p) for p in paths], [hashlib.sha256(body).hexdigest()] * 2)
        self.assertTrue(all(os.access(p, os.X_OK) for p in paths))

    def test_codex_appearing_during_fetch_is_kept(self):
        real = rebuild.fetch

        def fetch(c, name):
            tmp = real(c, name)
            self.write("usr/local/bin/codex", "intruder", 0o755)
            return tmp

        with mock.patch.object(rebuild, "fetch", fetch):
            code, out = self.codex()
        self.assertEqual(code, 1, out)
        self.assertIn("上書きしない", out)
        with open(os.path.join(self.root, "usr/local/bin/codex"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "intruder")
        self.assertEqual(self.calls("codex"), [])

    def test_step7_text_says_no_codex_settings(self):
        code, out = self.go("plan")
        self.assertEqual(code, 0, out)
        self.assertIn("Codex が読む設定は置かない", out)
        self.assertNotIn("AGENTS.md と設定", out)

    def test_engine_change_stops_at_step0(self):
        code, out = self.up("--until", "p")
        self.assertEqual(code, 0, out)
        code, out = self.codex("both")
        self.assertEqual(code, 1, out)
        self.assertIn("指定が違う", out)

    def test_real_engine_profile_makes_role_agents(self):
        import engine_profile
        import roles
        dest = os.path.join(self.root, "engine")
        # 全部の試験では old_team が roles.PROFILE を前の形に替える：ここは本物の profile で作る
        real = os.path.join(os.path.dirname(os.path.dirname(OPS)), "profiles", "basilisk-cupy", "project.toml")
        with mock.patch.object(roles, "PROFILE", real):
            engine_profile.build(engine_profile.Path(dest))
        for r in "PTNVK":
            self.assertTrue(os.path.isfile(os.path.join(dest, "codex", r, "AGENTS.md")), r)

    def real_views_then_writer_check(self, engine):
        """本物の engine_profile.py の出力が在る体制で、担当の確かめ（role_start.guard・writer_guard）が効く。"""
        import engine_profile
        import roles
        import writer_guard
        real = os.path.join(os.path.dirname(os.path.dirname(OPS)), "profiles", "basilisk-cupy", "project.toml")
        run, must = rebuild.Ctx.run, rebuild.Ctx.must

        def build(c, dest):
            with mock.patch.object(roles, "PROFILE", real):
                engine_profile.build(engine_profile.Path(c.inside(dest)))

        def real_run(c, *cmd, **kw):
            if any(x.endswith("engine_profile.py") for x in cmd):
                build(c, cmd[-1])
                return 0, ""
            return run(c, *cmd, **kw)

        def real_must(c, *cmd, **kw):
            if any(x.endswith("engine_profile.py") for x in cmd):
                build(c, cmd[-1])
                return ""
            return must(c, *cmd, **kw)

        with mock.patch.object(rebuild.Ctx, "run", real_run), mock.patch.object(rebuild.Ctx, "must", real_must):
            code, out = self.go("up", "--engine", engine)
        self.assertEqual(code, 3, out)                         # 起こす段まで進む（体制は出来ている）
        place = os.path.join(self.root, "root", "team")
        self.assertTrue(os.path.isdir(os.path.join(place, "session-p")))
        start = types.SimpleNamespace(place=place, mark_work=None)
        role = writer_guard.role
        mark = {"env": "env-a", "gen": 1}
        with mock.patch.object(role, "env_name", lambda work: "env-a"), mock.patch.object(role, "read_mark", lambda run: (mark, None)), \
                mock.patch.object(role, "released", lambda m: False), mock.patch.object(role, "procs", lambda *a, **k: []), \
                mock.patch.object(role, "writer_state", lambda work, run: ("this", "")):
            rebuild.role_start.guard(start)                    # 担当の記録が無い体制は、記録が在る扱いにしない
            for bound in ("claude", "codex"):
                self.write("root/team/.arh-engine", json.dumps({"engine": bound, "env": "env-a", "generation": 1}))
                other = "codex" if bound == "claude" else "claude"
                writer_guard.Writer(place, bound)
                self.assertRaises(writer_guard.Denied, writer_guard.Writer, place, other)
                if bound == "claude":
                    rebuild.role_start.guard(start)
                else:
                    self.assertRaises(rebuild.role_start.Refuse, rebuild.role_start.guard, start)
            for wrong in ({"env": "env-b"}, {"generation": 2}):
                with self.subTest(wrong):
                    self.write("root/team/.arh-engine", json.dumps({"engine": "claude", "env": "env-a", "generation": 1, **wrong}))
                    self.assertRaises(rebuild.role_start.Refuse, rebuild.role_start.guard, start)
        # 確かめが本物の出力の在る体制で行われた事
        self.assertEqual(os.path.isfile(os.path.join(place, ".arh-engine-view", "profile.json")), engine != "claude")

    def refused_p(self, word):
        code, out = self.up("--until", "p")
        self.assertEqual(code, 3, out)
        self.assertIn(word, out)
        self.assertEqual(self.calls("tmux"), [])

    def test_p_start_needs_the_writer_mark_of_this_environment(self):
        self.write("state/mark", json.dumps({"env": "env-0000000a", "gen": 1}))
        self.refused_p("担当の確かめが通らない")
        self.assertTrue(self.calls("gh", "repos/t0m0h1r0/ai-research-preserve/contents/active/writer.json"))
        self.write("root/team/.arh-env", "env-0000000a\n")             # 同じ環境の印なら起こす
        code, out = self.up("--until", "p")
        self.assertEqual((code, len(self.calls("tmux"))), (0, 1), out)

    def test_p_start_stops_when_the_mark_is_unreadable(self):
        self.write("state/mark", "not json")
        self.refused_p("担当の確かめが通らない")

    def built_without_p(self):
        """別の環境の印で 1 回流す（体制は出来て、P は起きない）。その後で印を消す。"""
        self.write("state/mark", json.dumps({"env": "env-0000000a", "gen": 1}))
        self.refused_p("担当の確かめが通らない")
        os.remove(os.path.join(self.root, "state", "mark"))
        return os.path.join(self.root, "var", "lib", "arh-rebuild", "roles")

    def test_p_start_stops_while_another_writer_or_starter_holds_the_lock(self):
        state = self.built_without_p()
        for path, word in ((os.path.join(self.root, "root", "team", ".arh-writer.lock"), "担当の確かめが通らない"),
                           (os.path.join(state, "lock"), "ほかの起こしが動いている")):
            with self.subTest(os.path.basename(path)), open(path, "a") as held:
                fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.refused_p(word)
        code, out = self.up("--until", "p")                             # 錠が空けば起こす
        self.assertEqual((code, len(self.calls("tmux"))), (0, 1), out)

    def test_p_start_stops_when_the_previous_p_may_be_alive(self):
        state = self.built_without_p()
        record = os.path.join(state, "P.json")
        for body, word in ((json.dumps({"pid": os.getpid()}), "処理が残っている"), (json.dumps({"pid": 0}), "処理が残っている"),
                           ("{", "記録が読めない")):
            with self.subTest(body):
                with open(record, "w") as f:
                    f.write(body)
                self.refused_p(word)

    def test_unknown_role_state_stays_unknown_after_the_lock_is_made(self):
        self.built_without_p()
        wrong = os.path.join(self.root, "root", "wrong-state")
        for _ in range(2):
            person = Person(may="no")
            self.assertEqual(self.up("--until", "p", "--role-state", wrong, person=person)[0], 3)
            self.assertTrue([q for q in person.asked if "印の置き場と分からない" in q], person.asked)
        os.makedirs(wrong, exist_ok=True)
        open(os.path.join(wrong, "lock"), "w").close()
        person = Person(may="no")
        self.up("--until", "p", "--role-state", wrong, person=person)
        self.assertTrue([q for q in person.asked if "印の置き場と分からない" in q], person.asked)

    def test_p_hold_set_while_the_person_is_asked(self):
        state = self.built_without_p()

        class Holds(Person):
            def ask(self, question):
                if "P を止めた印" in question:
                    os.makedirs(state, exist_ok=True)
                    open(os.path.join(state, "P.hold"), "w").close()
                return super().ask(question)

        code, out = self.up("--until", "p", person=Holds())
        self.assertEqual(code, 3, out)
        self.assertIn("わざと止めた役", out)
        self.assertEqual(self.calls("tmux"), [])

    def test_writer_check_with_claude_team(self):
        self.real_views_then_writer_check("claude")

    def test_writer_check_with_codex_team(self):
        self.real_views_then_writer_check("codex")

    def test_writer_check_with_both_team(self):
        self.real_views_then_writer_check("both")

    def test_codex_pin_is_the_lab_pin(self):
        c = rebuild.Ctx(rebuild.parse(["check", "--root", self.root]), Person())
        p = rebuild.pin(c, "codex")
        with open(os.path.join(OPS, "..", "..", "experiments", "codex-lab", "install"), encoding="utf-8") as f:
            self.assertIn(f"fetch {p['url']} cli.tar.gz {p['sha256']}\n", f.read())
        self.assertIn("公式の SHA-256 の値は確かめていない", p["source"])

    def test_outside_root_refused(self):
        code, out = self.up("--place", "/nonexistent-rebuild-test")
        self.assertEqual(code, 1, out)
        self.assertIn("外", out)
        os.symlink(sys.executable, os.path.join(self.root, "bin", "outside"))
        c = rebuild.Ctx(rebuild.parse(["check", "--root", self.root]), Person())
        self.assertRaises(rebuild.Stop, c.tool, "outside")
        self.assertRaises(rebuild.Stop, c.put, "/nonexistent-rebuild-test", b"x")

    def test_plan_and_check_change_nothing(self):
        before = self.snapshot()
        code, out = self.go("plan")
        self.assertEqual(code, 0, out)
        self.assertIn("戻らない物", out)
        self.assertEqual(self.calls("apt-get") + self.calls("git"), [])
        code, out = self.go("check", "--json")
        self.assertEqual(code, 3, out)
        self.assertEqual(len(json.loads(out)["steps"]), 11)
        self.assertEqual(self.snapshot(), before)

    def test_no_delete_in_scripts(self):
        for n in ("rebuild.py", "rebuild.sh"):
            with open(os.path.join(OPS, n), encoding="utf-8") as f:
                self.assertIsNone(re.search(r"\brm\b|rmtree|unlink|os\.remove|rmdir", f.read()), n)

    def test_shell_entry(self):
        sh = [shutil.which("sh", path="/bin:/usr/bin"), os.path.join(OPS, "rebuild.sh")]
        for verb in ("check", "up"):
            p = subprocess.run([*sh, verb], capture_output=True, text=True, timeout=60)
            self.assertEqual(p.returncode, 3, p.stderr)
            self.assertIn("apt-get install -y --no-remove python3", p.stderr)
        self.assertEqual(self.calls("apt-get"), [])
        os.symlink(sys.executable, os.path.join(self.root, "bin", "python3"))
        p = subprocess.run([*sh, "plan", "--root", self.root], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    # ---- --trial（本物のログインの試し） ----
    SETTINGS = "etc/claude-code/managed-settings.json"

    def isolated(self):
        """守りが全部そろう偽の根。"""
        self.write("proc/self/status", "Name:\tx\nCapBnd:\t0000000000000000\n")
        for d in ("dev", "sys"):
            os.makedirs(os.path.join(self.root, d), exist_ok=True)

    def trial(self, *args, **kw):
        return self.up("--until", "p", "--trial", *args, **kw)

    def journal(self):
        try:
            with open(os.path.join(self.root, "var/lib/arh-rebuild/journal.json"), encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:                       # 段 0 の前で断った
            return {}

    def refused(self, word):
        code, out = self.trial()
        self.assertEqual(code, 3, out)
        self.assertIn(word, out)
        self.assertEqual(self.calls("tmux"), [])
        self.assertNotIn("sessions", self.journal())

    def started_command(self):
        with open(os.path.join(self.root, "state", "tmux-env"), encoding="utf-8") as f:
            return json.load(f)[1]

    def test_trial_stops_while_another_environment_holds_the_mark(self):
        """今の体制を動かしたままの試しは、ここで止まるのが正しい結果。"""
        self.isolated()
        self.write("state/mark", json.dumps({"env": "env-0000000a", "gen": 1}))
        self.refused("担当の確かめが通らない")

    PROD = "repos/t0m0h1r0/ai-research-preserve/contents/active/writer.json"

    def trial_root_built(self, marker=True, mark={"env": "env-0000000b", "gen": 1}):
        """今の体制の印が在るまま、使い捨ての根を 1 回作り（P は起きない）、試し用の置き物を足す。"""
        self.isolated()
        self.write("state/mark", json.dumps({"env": "env-0000000a", "gen": 1}))
        self.refused("担当の確かめが通らない")
        self.write("root/team/.arh-env", "env-0000000b\n")
        if marker:
            self.write("etc/arh-trial-root", "trial\n")
        if mark is not None:
            self.write("etc/arh-trial-mark.json", json.dumps(mark))

    def test_trial_root_uses_its_own_mark(self):
        self.trial_root_built()
        before = len(self.calls("gh", self.PROD))
        code, out = self.trial()
        self.assertEqual((code, len(self.calls("tmux"))), (0, 1), out)
        self.assertEqual(len(self.calls("gh", self.PROD)), before)           # 本番の印は読まない

    def test_trial_mark_place_has_no_effect_without_the_root_marker(self):
        self.trial_root_built(marker=False)
        before = len(self.calls("gh", self.PROD))
        self.refused("担当の確かめが通らない")
        self.assertGreater(len(self.calls("gh", self.PROD)), before)

    def test_trial_mark_place_has_no_effect_without_trial(self):
        self.write("state/mark", json.dumps({"env": "env-0000000a", "gen": 1}))
        code, out = self.up("--until", "p")
        self.assertEqual(code, 3, out)
        for path, body in (("root/team/.arh-env", "env-0000000b\n"), ("etc/arh-trial-root", "trial\n"),
                           ("etc/arh-trial-mark.json", json.dumps({"env": "env-0000000b", "gen": 1}))):
            self.write(path, body)
        code, out = self.up("--until", "p")
        self.assertEqual(code, 3, out)
        self.assertIn("担当の確かめが通らない", out)
        self.assertEqual(self.calls("tmux"), [])

    def test_trial_root_stops_when_a_condition_is_missing(self):
        self.trial_root_built(mark=None)
        self.refused("arh-trial-mark.json が無いか読めない")
        self.write("etc/arh-trial-mark.json", json.dumps({"env": "env-0000000c", "gen": 1}))
        self.refused("担当の確かめが通らない")                                  # 試し用の印でも、判じは同じ
        self.write("etc/arh-trial-mark.json", json.dumps({"env": "env-0000000b", "gen": 1}), 0o666)
        os.chmod(os.path.join(self.root, "etc", "arh-trial-mark.json"), 0o666)
        self.refused("権限が違う")
        os.chmod(os.path.join(self.root, "etc", "arh-trial-mark.json"), 0o644)
        os.makedirs(os.path.join(self.root, "etc", "pve"))
        self.refused("物理のホストの跡")
        os.rmdir(os.path.join(self.root, "etc", "pve"))
        self.write("proc/self/status", "Name:\tx\nCapBnd:\t000001ffffffffff\n")
        self.refused("落としていない権限")
        self.isolated()
        a = rebuild.parse(["up", "--engine", "claude", "--until", "p", "--trial", "--root", self.root,
                           "--profile", os.path.join(self.root, "profile")])
        made = rebuild.Ctx(a, Person()).journal["made"]
        self.assertTrue(rebuild.trial_mark(rebuild.Ctx(a, Person())))
        for missing in (os.path.join(self.root, "root", "team"), os.path.join(self.root, "opt", "arh-tool-local")):
            with self.subTest(os.path.basename(missing)):
                c = rebuild.Ctx(a, Person())
                c.journal["made"] = [m for m in made if m != missing]
                with self.assertRaisesRegex(rebuild.Stop, "この台本の作った物でない"):
                    rebuild.trial_mark(c)

    def test_trial_starts_p_without_remote_control(self):
        self.isolated()
        person = Person()
        code, out = self.trial(person=person)
        self.assertEqual(code, 0, out)
        self.assertEqual([r[r.index("-s") + 1] for r in self.calls("tmux")], ["crest-main-P"])
        self.assertNotIn("--remote-control", self.started_command())
        self.assertIn("--session-id", self.started_command())
        self.assertFalse([q for q in person.asked if "前のサーバ" in q])
        asked = [q for q in person.asked if "今の体制は動いたままです" in q]
        self.assertEqual(len(asked), 1)
        for word in ("3 つのリポジトリ", "issues・contents・pulls", "事だけ"):       # 見た範囲を、人に広く言わない
            self.assertIn(word, asked[0])
        self.assertNotIn("読むだけ", "".join(person.asked))
        self.assertTrue(self.journal()["trial"])
        self.assertNotIn("old_server_stopped", self.journal())
        self.assertNotIn("続きは人が貼る", out)
        posts = self.calls("gh", "POST")
        self.assertEqual(len({r[-1] for r in posts}), 9)                   # 研究・基盤・担当の印の置き先の 3 つずつ
        self.assertTrue([r for r in posts if self.DEST in r[-1]])
        self.assertEqual({tuple(r[1:-1]) for r in posts}, {("api", "-i", "--hostname", "github.com", "-X", "POST")})
        self.assertEqual(self.calls("gh", "PUT") + self.calls("gh", "-f") + self.calls("gh", "-F") + self.calls("gh", "--input"), [])
        with open(os.path.join(self.root, self.SETTINGS), encoding="utf-8") as f:
            got = json.load(f)
        self.assertIs(got["disableRemoteControl"], True)
        self.assertIs(got["disableClaudeAiConnectors"], True)
        self.assertEqual(got["permissions"]["deny"], ["SendMessage", "ListAgents", "mcp__*", "RemoteTrigger", "CronCreate"])

    def test_without_trial_keeps_remote_control_and_old_question(self):
        person = Person()                                    # 守りの偽物は置かない
        code, out = self.up("--until", "p", person=person)
        self.assertEqual(code, 0, out)
        self.assertIn("--remote-control", self.started_command())
        self.assertTrue([q for q in person.asked if "前のサーバは止まっていますか" in q])
        self.assertTrue(self.journal()["old_server_stopped"])
        self.assertNotIn("trial", self.journal())
        self.assertEqual(self.calls("gh", "POST"), [])
        self.assertFalse(os.path.exists(os.path.join(self.root, self.SETTINGS)))

    def test_trial_only_with_up_claude_until_p(self):
        for args in (("up", "--engine", "claude"), ("up", "--engine", "codex", "--until", "p"),
                     ("up", "--engine", "both", "--until", "p"), ("plan", "--engine", "claude", "--until", "p"),
                     ("check", "--engine", "claude", "--until", "p")):
            with self.subTest(args):
                before = self.snapshot()
                with self.assertRaises(SystemExit) as stop:
                    self.go(*args, "--trial")
                self.assertEqual(stop.exception.code, 2)
                self.assertEqual(self.snapshot(), before)
                self.assertFalse(os.path.exists(os.path.join(self.root, "state", "calls")))

    def test_trial_guard_itself_wants_p_only(self):
        self.isolated()
        a = rebuild.parse(["up", "--engine", "claude", "--until", "p", "--trial", "--root", self.root])
        a.until = None
        with self.assertRaisesRegex(rebuild.Stop, "P だけ"):
            rebuild.trial_guard(rebuild.Ctx(a, Person()))
        self.assertEqual(self.calls("gh"), [])

    def test_trial_word_and_record(self):
        self.isolated()
        for word in ("yes", "", "TRIAL"):
            with self.subTest(word):
                code, out = self.trial(person=Person(trial=word))
                self.assertEqual(code, 3, out)
                self.assertIn("段 3", out)
                self.assertEqual(self.calls("tmux"), [])
                self.assertNotIn("trial_confirmed", self.journal())
                self.assertNotIn("old_server_stopped", self.journal())
        for args in ((), ("--until", "p")):                 # 途中で止まった試しの記録でも、--trial 無しは止まる
            with self.subTest(args):
                before, n = self.snapshot(), len(self.calls("gh"))
                code, out = self.up(*args)
                self.assertEqual(code, 1, out)
                self.assertIn("--trial 無しでは続けない", out)
                self.assertEqual((self.snapshot(), len(self.calls("gh"))), (before, n))
                self.assertEqual(self.calls("tmux"), [])

    def test_trial_not_started_if_writes_not_refused(self):
        self.isolated()
        code, out = self.trial(person=Person(second="no"))   # P の起動の手前まで
        self.assertEqual(code, 3, out)
        repos = [rebuild.Ctx(rebuild.parse(["check", "--root", self.root, "--profile", os.path.join(self.root, "profile")]),
                             Person()).repo(n)[0].removeprefix("https://github.com/").removesuffix(".git")
                 for n in ("research", "harness")]
        for repo in repos:
            for tail in ("issues/1/comments", "git/refs", "pulls"):
                for status in (422, 201, 404):
                    with self.subTest((repo, tail, status)):
                        self.write("state/gh-codes", json.dumps({f"POST repos/{repo}/{tail}": status}))
                        self.refused(f"応答 {status}")
            with self.subTest((repo, "read")):
                self.write("state/gh-codes", json.dumps({f"GET repos/{repo}": 403}))
                self.refused("読みの応答が 403")
        self.write("state/gh-codes", "{}")
        self.write("state/gh-head", "X-Oauth-Scopes: repo")
        self.refused("X-OAuth-Scopes")
        self.assertFalse(os.path.exists(os.path.join(self.root, self.SETTINGS)))

    DEST = "t0m0h1r0/ai-research-preserve"

    def breaks(self):
        """守りの条件を 1 つだけ欠けさせる形：(名, 欠けさせる, 断る字)。戻すのは mend。"""
        put = lambda rel, text="x": lambda: self.write(rel, text)                                # noqa: E731
        return (("権限", put("proc/self/status", "CapBnd:\t000001ffffffffff\n"), "落としていない権限"),
                ("GPU", put("dev/nvidia0"), "GPU の装置"),
                ("/sys", put("sys/class"), "/sys が空でない"),
                ("tmux", put(f"tmp/tmux-{os.geteuid()}/default"), "tmux の server が先に在る"),
                ("変数", lambda: os.environ.update(GH_TOKEN="x"), "トークンの変数"),
                ("ssh", put("root/.ssh/id"), ".ssh に物が在る"),
                ("/etc/pve", lambda: os.makedirs(os.path.join(self.root, "etc/pve")), "物理のホストの跡"),
                ("管理の設定", put(self.SETTINGS, "{}"), "中身が違うか読めない"),
                ("managed-settings.d", put("etc/claude-code/managed-settings.d/x.json"), "managed-settings.d に物が在る"),
                ("書き込み", put("state/gh-codes", json.dumps({f"POST repos/{self.DEST}/pulls": 422})), "応答 422"))

    def mend(self):
        for rel in ("dev", "sys", "tmp", "root/.ssh", "etc/pve", "etc/claude-code"):
            shutil.rmtree(os.path.join(self.root, rel), ignore_errors=True)
        os.environ.pop("GH_TOKEN", None)
        self.write("state/gh-codes", "{}")
        self.isolated()

    def test_trial_changes_nothing_when_a_guard_fails(self):
        """試しの守りは、管理の設定も含めて、段 0 より前：何も替わらず、apt もクローンも起きない。"""
        for name, spoil, word in self.breaks():
            with self.subTest(name):
                self.mend()
                if name == "書き込み":                       # gh が先にログイン済みの時だけ、ここで見られる
                    self.write("state/login-gh", "x")
                spoil()
                before = self.snapshot()
                code, out = self.trial()
                self.assertEqual(code, 3, out)
                self.assertIn(word, out)
                self.assertNotIn("段 0", out)
                self.assertEqual(self.snapshot(), before)
                self.assertEqual(self.calls("apt-get") + self.calls("curl") + self.calls("git") + self.calls("tmux"), [])
                self.assertEqual(self.journal(), {})

    def test_trial_looks_again_just_before_start(self):
        """始めに通った条件が途中で欠けても、起こす直前にもう 1 度見て止まる（根の目印が無い形）。"""
        self.isolated()
        for name, spoil, word in self.breaks():
            with self.subTest(name):
                self.mend()
                code, out = self.trial(person=Person(at_second=spoil))
                self.assertEqual(code, 3, out)
                self.assertIn("段 9", out)
                self.assertIn(word, out)
                self.assertEqual(self.calls("tmux"), [])
                self.assertNotIn("sessions", self.journal())

    def stops_before_tools(self, spoil, word):
        """段 3 の確かめの後に替わった物を、段 4 の前に見る：共有の道具は置かれない。"""
        self.isolated()
        code, out = self.trial(person=Person(at_first=spoil))
        self.assertEqual(code, 3, out)
        self.assertIn("段 4", out)
        self.assertIn(word, out)
        self.assertTrue(self.journal()["trial_confirmed"])
        self.assertEqual(self.calls("git", "clone") + self.calls("tmux"), [])
        self.assertFalse(os.path.exists(os.path.join(self.root, "opt", "arh-tool")))

    def test_trial_looks_at_writes_again_before_step4(self):
        self.stops_before_tools(lambda: self.write("state/gh-codes", json.dumps({f"POST repos/{self.DEST}/pulls": 422})), "応答 422")

    def test_trial_looks_at_ssh_again_before_step4(self):
        self.stops_before_tools(lambda: self.write("root/.ssh/id", "x"), ".ssh に物が在る")

    def test_trial_second_launch_stops_with_3(self):
        """P が起きた後は tmux の server が在るので、同じ命令は 3 で止まり、何も替えない。"""
        self.isolated()
        code, out = self.trial()
        self.assertEqual(code, 0, out)
        self.write(f"tmp/tmux-{os.geteuid()}/default", "")       # 本物の tmux が作る socket の代わり
        before = self.snapshot()
        code, out = self.trial()
        self.assertEqual(code, 3, out)
        self.assertIn("tmux の server が先に在る", out)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(len(self.calls("tmux")), 1)

    def trial_ctx(self):
        return rebuild.Ctx(rebuild.parse(["up", "--engine", "claude", "--until", "p", "--trial", "--root", self.root,
                                          "--profile", os.path.join(self.root, "profile")]), Person())

    def mark_refused(self, word):
        with self.assertRaisesRegex(rebuild.Stop, word):
            rebuild.trial_mark(self.trial_ctx())

    def test_trial_mark_wants_each_condition(self):
        """使い捨ての根の条件を、trial_mark だけで 1 つずつ（後ろの守りに隠れない形で）見る。"""
        self.trial_root_built()
        good = json.dumps({"env": "env-0000000b", "gen": 1})
        self.assertEqual(rebuild.trial_mark(self.trial_ctx()), good.encode())
        self.write("proc/self/status", "CapBnd:\t000001ffffffffff\n")
        with self.subTest("trial_guard"):
            self.mark_refused("落としていない権限")
        self.isolated()
        os.makedirs(os.path.join(self.root, "etc", "pve"))
        with self.subTest("/etc/pve"), mock.patch.object(rebuild, "trial_guard"):
            self.mark_refused("物理のホストの跡")
        os.rmdir(os.path.join(self.root, "etc", "pve"))
        for name, text in (("arh-trial-root", "trial\n"), ("arh-trial-mark.json", good)):
            path, lstat = os.path.join(self.root, "etc", name), os.lstat
            word = f"{re.escape(name)} の形か持ち主か権限が違う"
            os.remove(path)
            os.mkdir(path, 0o755)
            with self.subTest((name, "普通のファイル")):
                self.mark_refused(word)
            os.rmdir(path)
            self.write(f"etc/{name}", text)

            def other(p, *args, **kw):
                st = lstat(p, *args, **kw)
                return os.stat_result((*st[:4], st.st_uid + 1, *st[5:10])) if p == path else st

            with self.subTest((name, "持ち主")), mock.patch.object(rebuild.os, "lstat", other):
                self.mark_refused(word)
            for mode in (0o664, 0o646):
                os.chmod(path, mode)
                with self.subTest((name, oct(mode))):
                    self.mark_refused(word)
            os.chmod(path, 0o644)
        self.assertEqual(rebuild.trial_mark(self.trial_ctx()), good.encode())          # 戻せば通る

    def test_trial_empty_mark_stops_without_the_real_mark(self):
        """試し用の印が空・読めない時は、本番の印に回さず止まる。"""
        self.trial_root_built()
        real = rebuild.read
        path = os.path.join(self.root, "etc", "arh-trial-mark.json")
        before = len(self.calls("gh", self.PROD))
        with self.subTest("読めない"), mock.patch.object(rebuild, "read", lambda p: None if p == path else real(p)):
            self.refused("試し用の印が空か読めない")
        self.write("etc/arh-trial-mark.json", "")
        with self.subTest("空"):
            self.refused("試し用の印が空か読めない")
        self.assertEqual(len(self.calls("gh", self.PROD)), before)

    def test_trial_goes_no_further_than_login_when_writes_are_possible(self):
        self.isolated()
        self.write("state/gh-codes", json.dumps({f"POST repos/{self.DEST}/git/refs": 422}))
        code, out = self.trial()
        self.assertEqual(code, 3, out)
        self.assertIn("段 3", out)
        self.assertIn("担当の印の置き先", out)
        self.assertEqual(self.calls("git", "clone", "--no-checkout"), [])
        self.assertNotIn("trial_confirmed", self.journal())
        self.assertFalse(os.path.exists(os.path.join(self.root, "opt", "arh-tool")))
        self.assertEqual(self.calls("tmux"), [])

    def test_trial_mark_place_must_refuse_writes_for_the_right_reason(self):
        self.isolated()
        self.write("state/gh-codes", json.dumps({f"GET repos/{self.DEST}": 404, **{f"POST repos/{self.DEST}/{t}": 404
                                                                                   for t in rebuild.TRIAL_POSTS}}))
        self.assertEqual(self.trial(person=Person(second="no"))[0], 3)      # 届かない認証は通る（起動の手前まで）
        self.assertIn("trial_confirmed", self.journal())
        self.write("state/gh-403", '{"message":"API rate limit exceeded"}')
        self.write("state/gh-codes", "{}")
        self.refused("認証の届かない訳でない")

    def test_trial_not_started_with_token_or_ssh(self):
        self.isolated()
        for name in ("GH_TOKEN", "GITHUB_TOKEN"):
            with self.subTest(name), mock.patch.dict(os.environ, {name: "x"}):
                self.refused("トークンの変数")
        self.write("root/.ssh/known_hosts", "x")
        self.refused(".ssh に物が在る")

    def test_trial_not_started_if_settings_differ(self):
        self.isolated()
        good = rebuild.TRIAL_SETTINGS
        less = {"deny": good["permissions"]["deny"][:-1]}
        for text in (json.dumps({**good, "disableRemoteControl": False}), json.dumps({**good, "permissions": less}),
                     json.dumps({**good, "env": {"A": "1"}}), "{", ""):
            with self.subTest(text[:40]):
                self.write(self.SETTINGS, text)
                self.refused("中身が違うか読めない")
                with open(os.path.join(self.root, self.SETTINGS), encoding="utf-8") as f:
                    self.assertEqual(f.read(), text)
        self.write(self.SETTINGS, json.dumps(good))
        self.write("etc/claude-code/managed-settings.d/x.json", "{}")
        self.refused("managed-settings.d")

    def test_trial_not_started_if_outside_visible(self):
        self.isolated()
        status = "proc/self/status"
        for bit in (16, 17, 18, 21, 22, 27):
            with self.subTest(bit):
                self.write(status, f"CapBnd:\t{1 << bit:016x}\n")
                self.refused("落としていない権限")
        for text in ("Name:\tx\n", "CapBnd:\tzz\n"):
            with self.subTest(text):
                self.write(status, text)
                self.refused("CapBnd が読めない")
        self.isolated()
        for rel in ("dev/nvidia0", "dev/nvidiactl", "dev/dri/card0", "sys/class/x"):
            with self.subTest(rel):
                self.write(rel, "")
                self.refused("GPU の装置" if rel.startswith("dev") else "/sys が空でない")
                shutil.rmtree(os.path.join(self.root, rel.split("/")[0]))
                self.isolated()
        for d in ("dev", "sys"):
            with self.subTest(("無い", d)):
                os.rmdir(os.path.join(self.root, d))
                self.refused(f"{d} が読めない")
                self.isolated()
        self.assertEqual(self.calls("gh", "POST"), [])
        code, out = self.trial()                             # 直せば、同じ記録の続きで起こす
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.calls("tmux")), 1)

    def test_trial_second_p_needs_word(self):
        self.isolated()
        for word in ("yes", "", "TRIAL"):
            with self.subTest(word):
                person = Person(second=word)
                code, out = self.trial(person=person)
                self.assertEqual(code, 3, out)
                self.assertIn("段 9", out)
                self.assertEqual(len([q for q in person.asked if "試しの P を、もう 1 つ起こします" in q]), 1)
                self.assertFalse([q for q in person.asked if "どこでも動いていませんか" in q])
                self.assertEqual(self.calls("tmux"), [])

    def test_trial_still_stops_on_p_hold(self):
        self.isolated()
        self.write("root/roles/P.hold", "0123abcd")
        person = Person()
        code, out = self.trial("--role-state", os.path.join(self.root, "root", "roles"), person=person)
        self.assertEqual(code, 3, out)
        self.assertIn("わざと止めた役", out)
        self.assertFalse([q for q in person.asked if "もう 1 つ起こします" in q])
        self.assertEqual(self.calls("tmux"), [])

    def test_trial_not_started_if_tmux_server_there(self):
        self.isolated()
        rel = f"tmp/tmux-{os.geteuid()}/default"
        self.write(rel, "")
        self.refused("tmux の server が先に在る")
        os.remove(os.path.join(self.root, rel))
        there = rebuild.there

        def no_look(path):
            if path.endswith(rel):
                raise PermissionError(path)
            return there(path)

        with mock.patch.object(rebuild, "there", no_look):
            self.refused("socket が見られない")
        self.assertEqual(self.calls("gh", "POST"), [])

    def test_trial_stops_on_real_record(self):
        self.isolated()
        for record in ({"old_server_stopped": True}, {"sessions": {"p": "x"}}):
            with self.subTest(list(record)):
                self.write("var/lib/arh-rebuild/journal.json", json.dumps(record))
                before = self.snapshot()
                code, out = self.trial()
                self.assertEqual(code, 1, out)
                self.assertIn("--trial では続けない", out)
                self.assertEqual(self.snapshot(), before)
                self.assertFalse(os.path.exists(os.path.join(self.root, "state", "calls")))


if __name__ == "__main__":
    unittest.main()
