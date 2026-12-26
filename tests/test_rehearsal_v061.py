"""tools/ops/rehearsal_v061.sh（v0.6.1 の条件 2 の稽古の本文。#1 F 7529327296・7528702988。v0.5.0 の本文の版を替えた物）の、流さずに見られる守りの試験。

本文は試験用のホストでだけ流す物なので、ここでは流さない（研究のホストで試験用のホストの文を流さない）。見る物：構文、最初の命令が
ホストの確かめで、それより前に何も作らない事、消す命令は稽古の場所の名を名指す物だけである事、REV が手元の履歴の commit で、
その版の bootstrap.sh・restore.py・preserve.py が本文の使う形（--check-gates・稽古の場所）を持つ事、MANIFEST の形が
G の手元の本物の形の写し（rehearsal の expect）と同じ鍵を持つ事。
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import old_team  # noqa: E402,F401  前の役の文字の試験
import os
import re
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BODY = os.path.join(ROOT, "tools", "ops", "rehearsal_v061.sh")


def text() -> str:
    with open(BODY, encoding="utf-8") as f:
        return f.read()


def rev() -> str:
    return re.search(r"^REV=([0-9a-f]{40})$", text(), re.M).group(1)


def at_rev(path: str) -> str:
    return subprocess.run(["git", "-C", ROOT, "show", f"{rev()}:{path}"], capture_output=True, text=True, check=True).stdout


def have(sha: str) -> bool:
    return subprocess.run(["git", "-C", ROOT, "cat-file", "-e", sha + "^{commit}"], capture_output=True).returncode == 0


class RehearsalV061Tests(unittest.TestCase):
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
        self.assertIn("SRC=/var/tmp/arh-reh061-src-$RUN", text())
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
        self.assertIn('"--tool-rev"', rs)                                     # R0：共有の道具を REV に固定する版
        self.assertIn('--tool-rev "$REV"', boot)
        gate = at_rev("arh/hooks/pre-push")
        self.assertIn("道具の版が固定のコミットと違う", gate)                   # s8 が待つ止まりの語
        self.assertIn("tmp_parent", at_rev("tools/ops/preserve.py"))

    @unittest.skipUnless(have(rev()), "REV が手元の履歴に無い（浅い取得）")
    def test_check_gates_row_shape_matches_s9(self):
        rs = at_rev("tools/ops/restore.py")
        self.assertIn('print("| %s | %s | %s |" % r, file=out)', rs)
        self.assertIn('state = "無い"', rs)
        self.assertIn('[(n[len("session-"):].upper(), os.path.join(work, n))', rs)   # 持ち主は session-c → C

    @unittest.skipUnless(have(rev()), "REV が手元の履歴に無い（浅い取得）")
    def test_s2_to_s4_run_and_the_manifest_shape_matches(self):
        """本文の s2〜s4（偽の元の木・本物の preserve.py で偽の写し・MANIFEST の形の比べ）を、本文の行のまま一時の場所で流す
        （#233 E 7525673384：前の版は s4 で必ず止まり、構文と語だけの試験では見つからなかった）。s0・s1・s5 以後は流さない。"""
        import tempfile
        import shutil
        body = text()
        part = body[body.index("# s2："):body.index("# s5：")]
        for bad in ("/opt", "/etc", "bootstrap", "rm -rf", "restore.py"):
            self.assertNotIn(bad, part)                                       # 偽の場所の中だけ
        head = "\n".join(l for l in body.splitlines() if re.fullmatch(r"REV=[0-9a-f]{40}", l) or l.startswith(("EXPECT=", "stop() {")))
        tmp = tempfile.mkdtemp(prefix="arh-reh061-test-")
        self.addCleanup(shutil.rmtree, tmp, True)
        src = os.path.join(tmp, "src")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "ARH_", "GH_"))}
        env["HOME"] = tmp
        subprocess.run(["git", "clone", "-q", "--no-checkout", ROOT, os.path.join(src, "h")], check=True, env=env)
        subprocess.run(["git", "-C", os.path.join(src, "h"), "checkout", "-q", rev()], check=True, env=env)
        p = subprocess.run(["bash", "-c", f'set -u\n{head}\nSRC={src}\n{part}'], capture_output=True, text=True, env=env,
                           timeout=300)
        out = p.stdout + p.stderr
        self.assertEqual(p.returncode, 0, out[-2000:])
        self.assertIn("== s4 MANIFEST の鍵と階層：本物と一致", out)
        self.assertNotIn("ABORT", out)
        self.assertEqual(len(os.listdir(os.path.join(src, "fakehome", "arh-preserve-archive"))), 2)

    @unittest.skipUnless(have(rev()), "REV が手元の履歴に無い（浅い取得）")
    def test_rev_and_boot_sha_match_the_successor_user_text(self):
        """後継の貼る文（docs/v0.1-user-text.md の版 4）と、同じ版・同じ bootstrap.sh を流す（F 7528702988 の条件 2）。"""
        import hashlib
        boot_sha = re.search(r"^BOOT_SHA=([0-9a-f]{64})", text(), re.M).group(1)
        self.assertEqual(hashlib.sha256(at_rev("tools/ops/bootstrap.sh").encode()).hexdigest(), boot_sha)
        doc = subprocess.run(["git", "-C", ROOT, "show", "c748cb5:docs/v0.1-user-text.md"], capture_output=True,
                             text=True).stdout                      # 版 4 の文（v0.6.1 のタグの版。今の main は版 5）
        if not doc:
            self.skipTest("v0.6.1 の版が手元の履歴に無い（浅い取得）")
        block = re.findall(r"^```\n(.*?)^```$", doc, re.S | re.M)
        self.assertEqual(len(block), 1)
        self.assertIn(f"/{rev()}/tools/ops/bootstrap.sh", block[0])
        self.assertIn(f"REV={rev()} bash", block[0])
        self.assertIn(f'echo "{boot_sha}  /var/tmp/arh-bootstrap.sh" | sha256sum -c -', block[0])
        self.assertIn('s6-check', text())
        self.assertIn("pin == rev", text())                                    # pin ＝ 承認の版

    def test_push_identity_is_built_at_run_time(self):
        self.assertIn('WHO="reh05"@"users.noreply.github.com"', text())
        self.assertNotIn("reh05@users", text())


if __name__ == "__main__":
    unittest.main()
