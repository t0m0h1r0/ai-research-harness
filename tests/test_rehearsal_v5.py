"""tools/ops/rehearsal_v5.sh（利用者の文の版 5〔起こし役〕の稽古の本文）の、流さずに見られる守りの試験。
本文は試験用のホストでだけ流す。ここで見る物：構文・ホストの確かめが最初・消すのは稽古の場所だけ・起こし役と照らしの道具の
SHA-256 が版 5 の文と起こし役の値と同じ・照らした commit を REV にして、v0.6.1 の稽古と同じ段（s2 以後）を流す事。"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import old_team  # noqa: E402,F401  前の役の文字の試験
import hashlib
import os
import re
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BODY = os.path.join(ROOT, "tools", "ops", "rehearsal_v5.sh")


def text():
    with open(BODY, encoding="utf-8") as f:
        return f.read()


def val(name):
    return re.search(rf"^{name}=([0-9a-f]+)$", text(), re.M).group(1)


def git_show(spec):
    return subprocess.run(["git", "-C", ROOT, "show", spec], capture_output=True).stdout


class RehearsalV5Tests(unittest.TestCase):
    def test_syntax(self):
        self.assertEqual(subprocess.run(["bash", "-n", BODY]).returncode, 0)

    def test_host_guard_comes_before_anything_is_made(self):
        lines = [l for l in text().splitlines() if l.strip() and not l.lstrip().startswith("#")]
        first = next(i for i, l in enumerate(lines) if l.startswith("[ -e /etc/arh-test-host ]"))
        before = "\n".join(lines[:first])
        for verb in ("mkdir", "git ", "python3", "rm ", "cp ", "curl", ">"):
            self.assertNotIn(verb, before.replace("stop() {", ""), verb)
        self.assertIn("[ ! -e /opt/arh-tool-local ]", lines[first])

    def test_removals_name_only_rehearsal_places(self):
        rms = [l.split("#")[0].strip() for l in text().splitlines() if re.search(r"\brm\b", l.split("#")[0])]
        self.assertEqual(rms, ['rm -rf "$WORK/session-c/reh05-nogate"', 'rm -rf /var/tmp/arh-rehearsal "$SRC"'])
        self.assertIn("SRC=/var/tmp/arh-reh5-src-$RUN", text())

    def test_values_match_the_user_text_and_the_entry(self):
        with open(os.path.join(ROOT, "docs", "v0.1-user-text.md"), encoding="utf-8") as f:
            doc = f.read()
        self.assertIn(f"ENTRY_REV={val('ENTRY_REV')} bash /var/tmp/arh-entry.sh", doc)
        self.assertIn(f'echo "{val("ENTRY_SHA")}  /var/tmp/arh-entry.sh"', doc)
        entry = git_show(f"{val('ENTRY_REV')}:tools/ops/deploy_entry.sh")
        if not entry:
            self.skipTest("ENTRY_REV が手元の履歴に無い（浅い取得）")
        self.assertEqual(hashlib.sha256(entry).hexdigest(), val("ENTRY_SHA"))
        self.assertIn(f"RC_SHA={val('RC_SHA')}", entry.decode())
        rc = git_show(f"{val('ENTRY_REV')}:tools/ops/release_check.py")
        self.assertEqual(hashlib.sha256(rc).hexdigest(), val("RC_SHA"))

    def test_rev_is_the_checked_commit_and_the_rest_is_the_v061_steps(self):
        t = text()
        self.assertIn('REV=$(tail -1 "$SRC/rel.out")', t)
        self.assertIn('[ "$(git -C "$SRC/h" rev-parse HEAD)" = "$REV" ]', t)
        self.assertIn('--tag v0.3.2', t)                                         # 注入：リリースの無いタグ
        with open(os.path.join(ROOT, "tools", "ops", "rehearsal_v061.sh"), encoding="utf-8") as f:
            v061 = f.read()
        same = lambda s: s[s.index("# s2："):].replace("V061-REHEARSAL", "X").replace("V5-REHEARSAL", "X")
        self.assertEqual(same(t), same(v061))                                    # s2 以後は v0.6.1 の稽古と 1 字も違わない


if __name__ == "__main__":
    unittest.main()
