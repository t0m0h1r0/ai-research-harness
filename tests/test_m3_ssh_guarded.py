"""tools/m3/ssh_guarded.sh（#107 の試験用のホストへの SSH の経路）の試験。偽の ssh（引数と標準の入力を残すだけ。網に出ない）
で、送る本文が「ホストの検査 → 印の行 → 命令」の順であることを確かめ、その本文を、向こう側の代わりに偽の根（R=）で流して、
検査が止めた時に命令が流れないことを確かめる。研究のホストで、送る本文そのもの（R= のまま）は流さない。"""
import base64
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WRAP = os.path.join(ROOT, "tools", "m3", "ssh_guarded.sh")
TEMPLATE = os.path.join(ROOT, "tools", "m3", "ssh_conf.template")
PASTE = os.path.join(ROOT, "tools", "m3", "host_guard_paste.txt")
ONETIME = os.path.join(ROOT, "tools", "m3", "host_guard_paste_onetime.txt")
FAKE_SSH = '#!/bin/bash\nprintf "%s\\n" "$@" > "$FAKE_DIR/args"\ncat > "$FAKE_DIR/stdin"\nexit "$(cat "$FAKE_DIR/exit" 2>/dev/null || echo 0)"\n'
BODY = 'echo BODY-RAN\n'


class SshGuardedTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.bin = os.path.join(self.tmp, "bin")
        self.fake = os.path.join(self.tmp, "fake")
        for d in (self.bin, self.fake):
            os.makedirs(d)
        for t in ("bash", "grep", "cat", "dirname", "find", "head", "base64", "printf"):
            os.symlink(shutil.which(t), os.path.join(self.bin, t))
        with open(os.path.join(self.bin, "ssh"), "w") as f:
            f.write(FAKE_SSH)
        os.chmod(os.path.join(self.bin, "ssh"), 0o755)
        self.conf = os.path.join(self.tmp, "arh-m3-g.conf")
        open(self.conf, "w").close()

    def wrap(self, *args, body=BODY, conf=None):
        env = {"PATH": self.bin, "FAKE_DIR": self.fake, "ARH_M3_SSH_CONF": conf or self.conf, "LANG": "C.UTF-8"}
        return subprocess.run([os.path.join(self.bin, "bash"), WRAP, *args], input=body, env=env, capture_output=True,
                              text=True, timeout=60)

    def sent(self):
        with open(os.path.join(self.fake, "stdin")) as f:
            return f.read()

    @staticmethod
    def body_of(path):
        with open(path) as f:
            return [l for l in f.read().splitlines() if not l.startswith("#")]

    def test_sends_guard_then_mark_then_commands_with_dedicated_config(self):
        p = self.wrap()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        with open(os.path.join(self.fake, "args")) as f:
            self.assertEqual(f.read().splitlines(), ["-F", self.conf, "-T", "arh-m3-test", "bash -s"])
        lines = self.sent().splitlines()
        self.assertEqual(lines[:-7], ["m3_main() {"] + self.body_of(PASTE) + ['echo "=== M3 SSH GUARD PASSED ==="'])
        self.assertEqual(lines[-4:], ['echo "=== M3 SSH BODY END rc=$rc ==="', 'return "$rc"', "}", "m3_main </dev/null"])
        self.assertEqual(lines[-7], 'command -v base64 >/dev/null 2>&1 || { echo "=== M3-SSH ABORT step=no-base64 ==="; exit 1; }')
        dec = lines[-6]                                                  # 本文は base64 の引数（構造の行に本文の文字が出ない）
        b64 = dec.split("'%s' '", 1)[1].split("'", 1)[0]
        self.assertEqual(dec, f"m3_body=$(printf '%s' '{b64}' | base64 -d) && [ -n \"$m3_body\" ] || "
                              '{ echo "=== M3-SSH ABORT step=decode ==="; exit 1; }')
        self.assertEqual(lines[-5], 'bash -c "$m3_body" </dev/null; rc=$?')
        self.assertEqual(base64.b64decode(b64).decode(), "echo BODY-RAN\n")

    def test_mark_optional_uses_one_time_guard(self):
        self.wrap("--mark-optional")
        self.assertEqual(self.sent().splitlines()[1:-8], self.body_of(ONETIME))

    def test_refuses_without_config_commands_or_with_unknown_argument(self):
        for args, kw, step in (([], {"conf": os.path.join(self.tmp, "none")}, "no-conf"), ([], {"body": ""}, "no-commands"),
                               (["--other"], {}, "bad-arg")):
            with self.subTest(step=step):
                p = self.wrap(*args, **kw)
                self.assertEqual(p.returncode, 1)
                self.assertIn(f"=== M3-SSH ABORT step={step} ===", p.stdout)
                self.assertFalse(os.path.exists(os.path.join(self.fake, "stdin")))   # ssh を呼んでいない

    def test_remote_exit_code_is_returned(self):
        with open(os.path.join(self.fake, "exit"), "w") as f:
            f.write("1")
        self.assertEqual(self.wrap().returncode, 1)

    def test_remote_without_base64_stops_instead_of_reporting_success(self):
        # E の PR #123 の重大：向こうに base64 が無いと、本文を流さずに rc=0 と出していた
        self.wrap()
        bin2 = os.path.join(self.tmp, "bin-nob64")
        os.makedirs(bin2)
        for t in ("bash", "find", "printf"):
            os.symlink(shutil.which(t), os.path.join(bin2, t))
        p = self.remote(self.sent(), "testhost", path=bin2)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("=== M3-SSH ABORT step=no-base64 ===", p.stdout)
        self.assertNotIn("BODY-RAN", p.stdout)
        self.assertNotIn("BODY END", p.stdout)

    def test_undecodable_body_stops(self):
        self.wrap()
        text = self.sent().replace("printf '%s' '", "printf '%s' '!!!", 1)
        p = self.remote(text, "testhost")
        self.assertEqual(p.returncode, 1)
        self.assertIn("=== M3-SSH ABORT step=decode ===", p.stdout)
        self.assertNotIn("BODY END", p.stdout)

    def remote(self, text, state, path=None):
        """送られた本文を、向こう側の代わりに偽の根で流す（R= だけを偽の根に替える）"""
        root = os.path.join(self.tmp, "root-" + state)
        for d in ("dev", "etc", "root", "home", "srv", "opt", "run/systemd"):
            os.makedirs(os.path.join(root, d))
        if state != "hypervisor":
            with open(os.path.join(root, "run/systemd/container"), "w") as f:
                f.write("lxc\n")
        else:
            os.makedirs(os.path.join(root, "etc/pve"))
        if state != "nomark":
            open(os.path.join(root, "etc/arh-test-host"), "w").close()
        if state in ("testhost", "tooling"):
            open(os.path.join(root, "dev/nvidia0"), "w").close()          # 試験用のホストにも GPU がある（指示その 35）
        if state == "tooling":
            os.makedirs(os.path.join(root, "opt/arh-tool-local"))
        if state == "clone":
            os.makedirs(os.path.join(root, "root/work/x/basilisk-cupy/.git"))
        lines = text.splitlines()
        self.assertEqual(lines.count("R="), 1)
        text = "\n".join(f"R={root}" if l == "R=" else l for l in lines) + "\n"
        return subprocess.run([os.path.join(self.bin, "bash"), "-s"], input=text, env={"PATH": path or self.bin, "LANG": "C.UTF-8"},
                              capture_output=True, text=True, timeout=60)

    def test_remote_side_runs_commands_only_after_guard_passes(self):
        self.wrap()
        text = self.sent()
        p = self.remote(text, "testhost")
        self.assertEqual(p.stdout.splitlines()[-3:], ["=== M3 SSH GUARD PASSED ===", "BODY-RAN", "=== M3 SSH BODY END rc=0 ==="])
        for state, step in (("tooling", "host-research-tooling"), ("clone", "host-research-clone"), ("nomark", "host-no-mark"),
                            ("hypervisor", "host-hypervisor")):
            with self.subTest(state=state):
                p = self.remote(text, state)
                self.assertEqual(p.returncode, 1)
                self.assertIn(f"ABORT step={step}", p.stdout)
                self.assertNotIn("GUARD PASSED", p.stdout)
                self.assertNotIn("BODY-RAN", p.stdout)
                self.assertNotIn("BODY END", p.stdout)

    def test_remote_side_one_time_guard_allows_missing_mark_only(self):
        self.wrap("--mark-optional")
        text = self.sent()
        self.assertIn("BODY-RAN", self.remote(text, "nomark").stdout)
        self.assertNotIn("BODY-RAN", self.remote(text, "tooling").stdout)
        self.assertNotIn("BODY-RAN", self.remote(text, "hypervisor").stdout)    # 印を外した形でも、別のホストは通さない

    def test_commands_reading_stdin_do_not_eat_the_rest(self):
        # 本文の中の命令が標準の入力を読んでも、後ろの行が流れる（C の PR #123 の軽微 1）
        self.wrap(body="cat >/dev/null\nread x || true\nhead -c 60 >/dev/null || true\necho AFTER-READ\n")
        p = self.remote(self.sent(), "testhost")
        self.assertEqual(p.stdout.splitlines()[-2:], ["AFTER-READ", "=== M3 SSH BODY END rc=0 ==="])

    def test_body_cannot_close_the_wrapper_or_run_before_the_guard(self):
        # E の PR #123 の軽微 1：本文の単独の `}` で関数を早く閉じ、後ろの行を検査より前に流す形を作らない
        p = self.wrap(body="}\necho OUTSIDE\n")
        self.assertIn("=== M3-SSH ABORT step=body-syntax ===", p.stdout)        # 構文の誤りは送らない
        self.assertFalse(os.path.exists(os.path.join(self.fake, "stdin")))
        self.wrap(body="f() {\necho IN\n}\nf\necho AFTER\n")                  # 中括弧を含む正しい本文
        text = self.sent()
        self.assertNotIn("echo IN", text)                                       # 本文は構造の行に出ない
        p = self.remote(text, "tooling")
        self.assertEqual(p.stdout.splitlines()[-1:], [l for l in p.stdout.splitlines() if "ABORT step=host-research-tooling" in l])
        self.assertNotIn("AFTER", p.stdout)
        self.assertEqual(self.remote(text, "testhost").stdout.splitlines()[-3:], ["IN", "AFTER", "=== M3 SSH BODY END rc=0 ==="])

    def test_body_exit_code_and_end_mark(self):
        self.wrap(body="echo X\nexit 3\n")
        p = self.remote(self.sent(), "testhost")
        self.assertEqual((p.returncode, p.stdout.splitlines()[-1]), (3, "=== M3 SSH BODY END rc=3 ==="))

    def test_config_template_is_isolated_and_non_interactive(self):
        with open(TEMPLATE) as f:
            opts = [l.split(None, 1) for l in f.read().splitlines() if l.strip() and not l.startswith("#")]
        d = {k.strip(): v.strip() for k, v in opts}
        self.assertEqual(d["Host"], "arh-m3-test")
        self.assertEqual(d["HostName"], "ADDRESS")                     # 宛先は書かない（G が手元で入れる）
        for k, v in (("User", "root"), ("IdentityFile", "~/.ssh/arh-m3-g_ed25519"), ("IdentitiesOnly", "yes"),
                     ("UserKnownHostsFile", "~/.ssh/arh-m3-g.known_hosts"), ("BatchMode", "yes"),
                     ("HostKeyAlias", "arh-m3-test"), ("StrictHostKeyChecking", "yes"),
                     ("ForwardAgent", "no"), ("ForwardX11", "no"), ("ClearAllForwardings", "yes"), ("ControlMaster", "no")):
            self.assertEqual(d[k], v, k)


if __name__ == "__main__":
    unittest.main()
