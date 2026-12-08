"""tools/ops/rehearsal_v05.sh（v0.5.0 の条件 2 の稽古の本文。#1 B 7525370438）の、流さずに見られる守りの試験。

本文は試験用のホストでだけ流す物なので、ここでは流さない（研究のホストで試験用のホストの文を流さない）。見る物：構文、最初の命令が
ホストの確かめで、それより前に何も作らない事、消す命令は稽古の場所の名を名指す物だけである事、REV が手元の履歴の commit で、
その版の bootstrap.sh・restore.py・preserve.py が本文の使う形（--check-gates・稽古の場所）を持つ事、MANIFEST の形が
G の手元の本物の形の写し（rehearsal の expect）と同じ鍵を持つ事。
"""
import os
import re
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BODY = os.path.join(ROOT, "tools", "ops", "rehearsal_v05.sh")


def text() -> str:
    with open(BODY, encoding="utf-8") as f:
        return f.read()


def rev() -> str:
    return re.search(r"^REV=([0-9a-f]{40})$", text(), re.M).group(1)


def at_rev(path: str) -> str:
    return subprocess.run(["git", "-C", ROOT, "show", f"{rev()}:{path}"], capture_output=True, text=True, check=True).stdout


def have(sha: str) -> bool:
    return subprocess.run(["git", "-C", ROOT, "cat-file", "-e", sha + "^{commit}"], capture_output=True).returncode == 0


class RehearsalV05Tests(unittest.TestCase):
    def test_syntax(self):
        self.assertEqual(subprocess.run(["bash", "-n", BODY]).returncode, 0)

    def test_host_guard_comes_before_anything_is_made(self):
        lines = [l for l in text().splitlines() if l.strip() and not l.lstrip().startswith("#")]
        first = next(i for i, l in enumerate(lines) if l.startswith("[ -e /etc/arh-test-host ]"))
        before = "\n".join(lines[:first])
        for verb in ("mkdir", "git ", "python3", "rm ", "cp ", "bash ", ">"):
            self.assertNotIn(verb, before.replace("stop() {", ""), verb)
        self.assertIn("[ ! -e /opt/arh-tool-local ]", lines[first])           # 研究のホストの置き場が在れば止まる
        self.assertIn("[ ! -e /etc/pve ]", lines[first])
        self.assertIn('[ ! -e "$SRC" ] && [ ! -e "$BASE" ]', lines[first + 2])  # 稽古の場所の残りが在れば止まる

    def test_removals_name_only_rehearsal_places(self):
        rms = [l.split("#")[0].strip() for l in text().splitlines() if re.search(r"\brm\b", l.split("#")[0])]
        self.assertEqual(rms, ['rm -rf "$WORK/session-c/reh05-nogate"', 'rm -rf /var/tmp/arh-rehearsal "$SRC"'])
        self.assertIn("SRC=/var/tmp/arh-reh05-src-$RUN", text())
        self.assertIn("BASE=/var/tmp/arh-rehearsal ", text())
        self.assertIn("WORK=$BASE/work", text())

    @unittest.skipUnless(have(rev()), "REV が手元の履歴に無い（浅い取得）")
    def test_rev_has_the_used_forms(self):
        boot = at_rev("tools/ops/bootstrap.sh")
        self.assertIn("BASE=/var/tmp/arh-rehearsal;", boot)                   # 本文の BASE と同じ稽古の場所
        self.assertIn('ARH_REHEARSAL:-0}" = 1', boot)
        rs = at_rev("tools/ops/restore.py")
        self.assertIn('"--check-gates"', rs)
        self.assertIn("git-template", rs)
        self.assertIn("置く先に既に在る物がある", rs)                          # s10 が待つ止まりの語
        gate = at_rev("arh/hooks/pre-push")
        self.assertIn("道具の版が固定のコミットと違う", gate)                   # s8 が待つ止まりの語
        self.assertIn("tmp_parent", at_rev("tools/ops/preserve.py"))

    @unittest.skipUnless(have(rev()), "REV が手元の履歴に無い（浅い取得）")
    def test_check_gates_row_shape_matches_s9(self):
        rs = at_rev("tools/ops/restore.py")
        self.assertIn('print("| %s | %s | %s |" % r, file=out)', rs)
        self.assertIn('state = "無い"', rs)
        self.assertIn('[(n[len("session-"):].upper(), os.path.join(work, n))', rs)   # 持ち主は session-c → C

    def test_push_identity_is_built_at_run_time(self):
        self.assertIn('WHO="reh05"@"users.noreply.github.com"', text())
        self.assertNotIn("reh05@users", text())


if __name__ == "__main__":
    unittest.main()
