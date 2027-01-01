"""tools/ops/rebuild.py の単体の試験（#375）。全部の道は一時の場所の下（--root）、外の命令は偽物だけ。網・root・本物の認証に触れない。"""
from __future__ import annotations

import contextlib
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
import json, os, shlex, sys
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
    src = ST + "/elan.tar.gz" if a[-1].endswith(".tar.gz") else os.path.abspath(sys.argv[0])
    open(a[a.index("-o") + 1], "wb").write(open(src, "rb").read())
elif name == "elan-init":
    write(os.environ["ELAN_HOME"] + "/bin/elan", "x")
elif name == "hostname":
    print("192.0.2.7" if a else "himitsu-host")
elif name in ("gh", "claude") and a[:1] == ["auth"]:
    if a[1] == "status":
        sys.exit(0 if os.path.exists(ST + "/login-" + name) else 1)
    write(ST + "/login-" + name, "x")
elif name == "gh" and a[0] == "api":
    print("2027-01-01T00:00:00Z")
elif name == "gh" and a[0] == "release":
    print(json.dumps([{"tagName": "v9.9.9", "isLatest": True, "isDraft": False, "isPrerelease": False}]))
elif name == "claude" and a[0] == "agents":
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
    verb, place = a[2], a[3]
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
    cmd = shlex.split(a[-1])
    get = lambda k: cmd[cmd.index(k) + 1]
    place = a[a.index("-c") + 1]
    rows = jload("sessions", []) + [{"cwd": place, "name": get("--name"), "pid": 100 + len(jload("sessions", []))}]
    write(ST + "/sessions", json.dumps(rows))
    model = read(ST + "/wrong-model") or get("--model")
    folder = "".join(c if c.isascii() and c.isalnum() else "-" for c in place)
    write(os.path.join(ROOT, "home", ".claude", "projects", folder, get("--session-id") + ".jsonl"),
          json.dumps({"type": "assistant", "message": {"model": model}}) + "\n")
elif name == "ledger.sh" and a[0] == "meter":
    write(ROOT + "/proc/" + str(os.getpid()) + "/cmdline", "python\0budget.py\0meter\0")
'''


class Person(rebuild.Human):
    def __init__(self, there=True):
        self.there, self.asked = there, []

    def present(self):
        return self.there

    def ask(self, question):
        self.asked.append(question)
        for key, text in rebuild.KEYS.items():
            if question == text:
                return SECRETS[key]
        return "yes"


class Rebuild(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        for d in ("bin", "state", "proc", "home", "profile", "opt"):
            os.makedirs(os.path.join(self.root, d))
        self.fake = f"#!{sys.executable} -I\n" + FAKE.replace("@ROOT@", repr(self.root))
        for n in TOOLS:
            self.write(f"bin/{n}", self.fake, 0o755)
        self.write("proc/meminfo", "MemTotal: 33554432 kB\nMemAvailable: 31457280 kB\n")
        self.pins()
        for n in ("project.toml", "engines.toml"):
            shutil.copy(os.path.join(PROFILE, n), os.path.join(self.root, "profile"))
        disk = mock.patch.object(rebuild, "free_bytes", return_value=100 << 30)
        disk.start()
        self.addCleanup(disk.stop)
        env = mock.patch.dict(os.environ, {"PATH": os.path.join(self.root, "bin"), "HOME": os.path.join(self.root, "home")}, clear=True)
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
        text = ""
        for name, digest, url in (("claude_code", claude or hashlib.sha256(data).hexdigest(), "https://example.invalid/claude"),
                                  ("elan", elan or rebuild.sha(archive), "https://example.invalid/elan.tar.gz")):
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

    def test_00_fakes_are_used(self):
        for n in TOOLS:
            self.assertEqual(shutil.which(n), os.path.join(self.root, "bin", n))
        self.assertIsNone(shutil.which("claude"))
        a = rebuild.parse(["check", "--root", self.root])
        c = rebuild.Ctx(a, Person())
        self.assertTrue(all(c.which(n).startswith(self.root + os.sep) for n in TOOLS))
        self.assertTrue(all(p.startswith(self.root) for p in (c.opt, c.home, c.place, c.common, c.statedir, c.proc, c.bin, c.lean)))
        self.assertTrue(all(v.startswith(self.root) or k == "LANG" for k, v in c.env().items()))

    def test_all_steps_then_twice_is_same(self):
        code, out = self.up()
        self.assertEqual(code, 0, out)
        self.assertEqual([r[r.index("-s") + 1] for r in self.calls("tmux")], [f"crest-main-{r}" for r in "PKVTN"])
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
        code, out = self.up()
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
        code, out = self.up()
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.calls("git", "clone")), 2)

    def test_existing_host_stops_at_step0_without_changes(self):
        for rel in ("opt/arh-tool/x", "opt/arh-tool-local/x", "home/team/x", "home/.claude/x", "bin/claude"):
            with self.subTest(rel):
                self.write(rel, self.fake, 0o755)
                before = self.snapshot()
                code, out = self.up()
                self.assertEqual(code, 1, out)
                self.assertIn("空のサーバでない", out)
                self.assertNotIn("段 1", out)
                self.assertEqual(self.snapshot(), before)
                self.assertEqual(self.calls("apt-get") + self.calls("git", "clone"), [])
                top = os.path.join(self.root, *rel.split("/")[:2])
                shutil.rmtree(top) if os.path.isdir(top) else os.remove(top)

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

    def test_until_p_then_rest_by_person(self):
        code, out = self.up("--until", "p")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.calls("tmux")), 1)
        self.assertIn("rebuild.sh up --engine claude", out)
        code, out = self.up(person=Person(False))
        self.assertEqual(code, 3, out)
        self.assertIn("貼る 1 行", out)
        self.assertEqual(len(self.calls("tmux")), 1)
        code, out = self.up()
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.calls("tmux")), 5)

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
            code, out = self.up()
        self.assertEqual(code, 0, out)

    def test_lean_installs_once(self):
        code, out = self.up("--with", "lean")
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
        code, out = self.up()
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
        self.write("home/.claude/settings.json", "{}\n")
        code, out = self.up()
        self.assertEqual(code, 1, out)
        with open(os.path.join(self.root, "home/.claude/settings.json"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "{}\n")

    def test_codex_not_yet(self):
        for engine in ("codex", "both"):
            code, out = self.go("up", "--engine", engine)
            self.assertEqual(code, 2, out)
            self.assertIn("まだ無い", out)
        self.assertEqual(self.calls("apt-get"), [])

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
        p = subprocess.run([*sh, "check"], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 3, p.stderr)
        self.assertEqual(self.calls("apt-get"), [])
        os.symlink(sys.executable, os.path.join(self.root, "bin", "python3"))
        p = subprocess.run([*sh, "plan", "--root", self.root], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


if __name__ == "__main__":
    unittest.main()
