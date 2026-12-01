"""tools/m5/readvar.py（状態のファイルを、コードとして実行せずにデータとして読む）の試験。"""
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "tools", "m5", "readvar.py")
spec = importlib.util.spec_from_file_location("readvar", PATH)
rv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rv)


class ReadVarTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.f = os.path.join(self.tmp.name, "env")

    def put(self, text):
        with open(self.f, "w", encoding="utf-8") as fh:
            fh.write(text)

    def test_reads_declare_lines(self):
        self.put('declare -- TOOL="/opt/arh-m5.Ab12"\ndeclare -- JR="arh-job-m5keep-0123456789ab"\n'
                 'declare -- p1="submitted True pid=other"\n')
        self.assertEqual(rv.read(self.f, "TOOL"), "/opt/arh-m5.Ab12")
        self.assertEqual(rv.read(self.f, "JR"), "arh-job-m5keep-0123456789ab")
        self.assertEqual(rv.read(self.f, "p1"), "submitted True pid=other")

    def test_last_definition_wins(self):
        self.put('declare -- TOOL="/a"\ndeclare -- TOOL="/b"\n')
        self.assertEqual(rv.read(self.f, "TOOL"), "/b")

    def test_refuses_unknown_key_and_bad_values(self):
        self.put('declare -- A="python3 -I /x"\ndeclare -- TOOL="/x $(touch y)"\ndeclare -- JR="job1"\n'
                 'declare -- P="relative/path"\n')
        for k in ("A", "TOOL", "JR", "P", "MISSING"):
            self.assertIsNone(rv.read(self.f, k), k)

    def test_m3_unit_names_with_and_without_run(self):
        # M3 の unit の名（#107）：0.5 の回は名に回が無く、回ごとの名は -r<数字>。ほかの形は読まない
        for value, ok in (("arh-m3-auto.service", True), ("arh-m3-auto-r2.service", True), ("arh-m3-auto-r123.service", True),
                          ("arh-m3-auto-x.service", False), ("arh-m3-auto-r1234.service", False), ("ssh.service", False)):
            self.put(f'declare -- AUTO_UNIT="{value}"\n')
            self.assertEqual(rv.read(self.f, "AUTO_UNIT") == value, ok, value)
        for value, ok in (("arh-rc-test.service", True), ("arh-rc-test-r2.service", True), ("sshd.service", False)):
            self.put(f'declare -- RC_UNIT="{value}"\n')
            self.assertEqual(rv.read(self.f, "RC_UNIT") == value, ok, value)

    def test_unescape_only_bash_double_quote_escapes(self):
        self.assertEqual(rv.unescape(r'a\"b\\c\$d\`e'), 'a"b\\c$d`e')
        self.assertIsNone(rv.unescape(r"a\nb"))                       # それ以外の逃がしは読まない
        self.assertIsNone(rv.unescape("a\\"))

    def test_other_shapes_are_ignored(self):
        # $'…' の形・関数・コマンドは行として当たらない（実行もしない）
        self.put("declare -- TOOL=$'/x\\n'\nTOOL=/y\ntouch z\nfoo () { :; }\n")
        self.assertIsNone(rv.read(self.f, "TOOL"))

    def test_cli(self):
        self.put('declare -- L="/etc/arh/local.toml"\n')
        p = subprocess.run([sys.executable, "-I", PATH, self.f, "L"], capture_output=True, text=True)
        self.assertEqual((p.returncode, p.stdout), (0, "/etc/arh/local.toml\n"))
        p = subprocess.run([sys.executable, "-I", PATH, self.f, "TOOL"], capture_output=True, text=True)
        self.assertEqual((p.returncode, p.stdout), (2, ""))


if __name__ == "__main__":
    unittest.main()
