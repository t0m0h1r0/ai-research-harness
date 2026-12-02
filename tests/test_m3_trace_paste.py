"""tools/m3/trace_paste.txt（#107 の 0.8 の回収の、r2 の痕跡の読み取り）を、偽の根（R=）と偽の systemctl・uptime で流す
試験（C の 0.8 の重要 2）。r2 の道具の場所だけ・作業の場所も・unit もある形で、期待の行を返し、何も変えず、識別・ホスト名を
出さないことを確かめる。"""
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASTE = os.path.join(ROOT, "tools", "m3", "trace_paste.txt")
REAL = ["bash", "stat", "git", "grep", "printf", "cat"]
SYSTEMCTL = ('#!/bin/bash\necho "systemctl $*" >> "$FAKE_DIR/calls"\n'
             'f="$FAKE_DIR/$1-$2"; [ -f "$f" ] || exit 1; cat "$f"; [ "$(cat "$f")" = enabled ] || [ "$(cat "$f")" = active ]\n')
UPTIME = '#!/bin/bash\n[ "$1" = -s ] && [ "$TZ" = UTC ] && echo "2026-12-02 03:00:00"\n'


def git(*a, cwd):
    env = {"PATH": os.environ["PATH"], "HOME": cwd, "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t",
           "GIT_AUTHOR_EMAIL": "t" + "@" + "example.invalid", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t" + "@" + "example.invalid"}
    return subprocess.run(["git", *a], cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout.strip()


class TracePasteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = os.path.join(self.tmp, "root")
        self.bin = os.path.join(self.tmp, "bin")
        self.fake = os.path.join(self.tmp, "fake")
        for d in (self.root, self.bin, self.fake, os.path.join(self.root, "etc/systemd/system")):
            os.makedirs(d)
        for t in REAL:
            os.symlink(shutil.which(t), os.path.join(self.bin, t))
        for name, body in (("systemctl", SYSTEMCTL), ("uptime", UPTIME)):
            with open(os.path.join(self.bin, name), "w") as f:
                f.write(body)
            os.chmod(os.path.join(self.bin, name), 0o755)

    def run_trace(self):
        with open(PASTE) as f:
            lines = [l for l in f.read().splitlines() if l and not l.startswith("#")]
        self.assertEqual(lines.count("R="), 1)
        text = "\n".join(f"R={self.root}" if l == "R=" else l for l in lines) + "\n"
        env = {"PATH": self.bin, "FAKE_DIR": self.fake, "HOME": self.tmp, "GIT_CONFIG_NOSYSTEM": "1", "LANG": "C.UTF-8"}
        p = subprocess.run([os.path.join(self.bin, "bash")], input=text, env=env, capture_output=True, text=True,
                           timeout=60)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        out = p.stdout
        self.assertTrue(out.startswith("=== M3 R2-TRACE BEGIN ===\n") and out.endswith("=== M3 R2-TRACE END ===\n"), out)
        self.assertNotIn(self.root, out)                                 # 偽の根の場所は出さない（本物では空）
        return out.splitlines()[1:-1]

    def tool(self):
        t = os.path.join(self.root, "opt/arh-m3-tool-r2")
        os.makedirs(t)
        with open(os.path.join(t, "a.txt"), "w") as f:
            f.write("a\n")
        git("init", "-q", "-b", "main", cwd=t)
        git("add", "-A", cwd=t)
        git("commit", "-q", "-m", "v1", cwd=t)
        return git("rev-parse", "HEAD", cwd=t)

    def test_nothing_left(self):
        self.assertEqual(self.run_trace(), [
            "r2 /opt/arh-m3-tool-r2 absent", "r2 /var/tmp/arh-m3-r2 absent",
            "r2 /etc/systemd/system/arh-rc-test-r2.service absent", "r2 /etc/systemd/system/arh-m3-auto-r2.service absent",
            "r2 tool head=- changes=-",
            "r2 unit arh-rc-test-r2.service enabled= active=", "r2 unit arh-m3-auto-r2.service enabled= active=",
            "boot since=2026-12-02 03:00:00"])

    def test_tool_only(self):
        head = self.tool()
        o = self.run_trace()
        self.assertRegex(o[0], r"^r2 /opt/arh-m3-tool-r2 birth=\S+( \S+ \S+)? mtime=\d{4}-\d\d-\d\d "
                                                      r"\d\d:\d\d:\d\d\.\d+ \+0000$")   # UTC
        self.assertEqual(o[4], f"r2 tool head={head} changes=0")
        self.assertEqual(o[1], "r2 /var/tmp/arh-m3-r2 absent")

    def test_tool_with_changes_and_work_and_units(self):
        self.tool()
        with open(os.path.join(self.root, "opt/arh-m3-tool-r2/extra"), "w") as f:
            f.write("x\n")
        os.makedirs(os.path.join(self.root, "var/tmp/arh-m3-r2"))
        for u in ("arh-rc-test-r2.service", "arh-m3-auto-r2.service"):
            open(os.path.join(self.root, "etc/systemd/system", u), "w").close()
        for k, v in (("is-enabled-arh-rc-test-r2.service", "disabled"), ("is-active-arh-rc-test-r2.service", "inactive"),
                     ("is-enabled-arh-m3-auto-r2.service", "enabled"), ("is-active-arh-m3-auto-r2.service", "active")):
            with open(os.path.join(self.fake, k), "w") as f:
                f.write(v)
        snap = lambda: sorted((d, sorted(fs), os.stat(os.path.join(d, f)).st_mtime_ns) for d, _, fl in os.walk(self.root)
                              for fs in [fl] for f in fl)
        before = snap()
        out = "\n".join(self.run_trace())
        self.assertIn("r2 tool head=", out)
        self.assertIn("changes=1", out)
        self.assertRegex(out, r"r2 /var/tmp/arh-m3-r2 birth=")
        self.assertIn("r2 unit arh-rc-test-r2.service enabled=disabled active=inactive", out)
        self.assertIn("r2 unit arh-m3-auto-r2.service enabled=enabled active=active", out)
        self.assertEqual(snap(), before)                                 # 読み取りだけ（索引も書き直さない）
        with open(os.path.join(self.fake, "calls")) as f:
            self.assertEqual(sorted({c.split()[1] for c in f.read().splitlines()}), ["is-active", "is-enabled"])

    def test_non_repository_tool(self):
        os.makedirs(os.path.join(self.root, "opt/arh-m3-tool-r2"))
        self.assertEqual(self.run_trace()[4], "r2 tool head=- changes=-")


if __name__ == "__main__":
    unittest.main()
