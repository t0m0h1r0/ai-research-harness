"""tools/ops/deploy_entry.sh（起こし役：版のたびに文を直さない立ち上げ。#1 G 7528415004 の 3、B 7528598112 の S3）の試験。
本文は新しい空の入れ物でだけ流す物なので、ここでは流さない。流さずに見られる守り：最初の命令がホストの検査・照らしの道具の
SHA-256 が同じ版の release_check.py と同じ・照らした commit だけを取り HEAD を読む・REV にその commit を渡す・消すのは自分の
一時の場所だけ。"""
import hashlib
import os
import re
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BODY = os.path.join(ROOT, "tools", "ops", "deploy_entry.sh")


def text():
    with open(BODY, encoding="utf-8") as f:
        return f.read()


class DeployEntryTests(unittest.TestCase):
    def test_syntax_and_mode(self):
        self.assertEqual(subprocess.run(["bash", "-n", BODY]).returncode, 0)
        self.assertTrue(os.stat(BODY).st_mode & 0o111)

    def test_release_check_sha_matches_the_same_tree(self):
        rc = re.search(r"^RC_SHA=([0-9a-f]{64})", text(), re.M).group(1)
        with open(os.path.join(ROOT, "tools", "ops", "release_check.py"), "rb") as f:
            self.assertEqual(hashlib.sha256(f.read()).hexdigest(), rc)          # 照らしの道具を替えたら、ここも替える

    def test_host_guard_comes_first(self):
        lines = [l for l in text().splitlines() if l.strip() and not l.lstrip().startswith("#")]
        first = next(i for i, l in enumerate(lines) if "[ ! -e /opt/arh-tool-local ]" in l)
        before = "\n".join(lines[:first])
        for verb in ("apt-get", "curl", "git ", "python3", "mkdir", "mktemp", "rm "):
            self.assertNotIn(verb, before)
        for cond in ("[ ! -e /etc/arh-test-host ]", '[ ! -e "$HOME/work" ]', "[ ! -e /etc/pve ]"):
            self.assertIn(cond, lines[first])

    def test_only_the_checked_commit_runs(self):
        t = text()
        self.assertIn('python3 -I "$T/release_check.py"', t)
        self.assertIn('[[ "$COMMIT" =~ ^[0-9a-f]{40}$ ]]', t)
        self.assertIn('[ $rc = 0 ]', t)                                          # 照らしが失敗なら止まる
        self.assertIn('checkout -q --detach "$COMMIT"', t)
        self.assertIn('[ "$(git -C "$T/h" rev-parse HEAD)" = "$COMMIT" ]', t)    # S3：取った木の HEAD ＝ 照らした commit
        self.assertIn('exec env REV="$COMMIT" bash /var/tmp/arh-bootstrap.sh', t)
        self.assertIn("/$ENTRY_REV/tools/ops/release_check.py", t)               # 照らしの道具は台本と同じ版
        self.assertNotIn("releases/latest", t)                                   # 照らしは道具に任せる（2 つ目の読みを作らない）

    def test_removals_are_only_its_own_temp_place(self):
        rms = [l.strip() for l in text().splitlines() if re.search(r"\brm\b", l.split("#")[0])]
        self.assertEqual(rms, ["trap 'rm -rf \"$T\"' EXIT", 'rm -rf "$T"'])
        self.assertIn("T=$(mktemp -d /var/tmp/arh-entry-XXXXXX)", text())


if __name__ == "__main__":
    unittest.main()
