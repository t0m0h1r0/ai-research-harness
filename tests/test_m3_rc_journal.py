"""tools/m3/rc_journal.py の置き換え（redact）の試験。端末の OSC の並び（リンクの OSC 8）が写しに残らないこと
（E の #107 の回 r3 の記録の軽微 3：`]8;;<URL>` が残った）。"""
import importlib.util
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("rc_journal", os.path.join(ROOT, "tools", "m3", "rc_journal.py"))
rj = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rj)


class RedactTest(unittest.TestCase):
    def setUp(self):
        self.red = rj.redactor([])

    def test_osc8_link_with_st_or_bel_is_removed(self):
        url = "https://claude.ai/code?environment=env_" + "A" * 24
        for end in ("\x1b\\", "\x07"):
            with self.subTest(end=repr(end)):
                line = f"    \x1b]8;;{url}{end}{url}\x1b]8;;{end}\n"
                self.assertEqual(self.red(line), "    <URL>")

    def test_unterminated_osc_is_removed_to_end_of_line(self):
        self.assertEqual(self.red("Continue \x1b]8;;https://claude.ai/code?environment=env_" + "B" * 24 + "\n"), "Continue ")

    def test_csi_and_controls_still_removed(self):
        self.assertEqual(self.red("\x1b[2K\x1b[1mConnected\x1b[0m \x01arh-rc\n"), "Connected arh-rc")

    def test_text_outside_sequences_is_kept(self):
        self.assertEqual(self.red("[05:27:22] Environment preserved.\n"), "[05:27:22] Environment preserved.")


if __name__ == "__main__":
    unittest.main()
