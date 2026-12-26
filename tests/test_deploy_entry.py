"""tools/ops/deploy_entry.sh（起こし役：版のたびに文を直さない立ち上げ。#1 G 7528415004 の 3、B 7528598112 の S3）の試験。
本文は新しい空の入れ物でだけ流す物なので、ここでは流さない。流さずに見られる守り：最初の命令がホストの検査・照らしの道具の
SHA-256 が同じ版の release_check.py と同じ・照らした commit だけを取り HEAD を読む・REV にその commit を渡す・消すのは自分の
一時の場所だけ。"""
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


import shutil  # noqa: E402
import tempfile  # noqa: E402

GIT_ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
GIT_ENV.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)


class DeployEntryRunTests(unittest.TestCase):
    """#251 E の Minor：守りを動かして見る。台本の本文の行のまま、ホストの検査の場所・置き場・取り先だけを一時の場所に
    差し替え、apt-get・curl を偽にして流す（本物の /opt・/etc・/var/tmp・GitHub には触れない）。"""
    def setUp(self):
        self.t = tempfile.mkdtemp(prefix="arh-entry-test-")
        self.addCleanup(shutil.rmtree, self.t, True)
        b = os.path.join(self.t, "bin")
        os.makedirs(b)
        with open(os.path.join(b, "apt-get"), "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        with open(os.path.join(b, "curl"), "w") as f:                       # -o <場所> に、偽の照らしの道具を写す
            f.write('#!/bin/sh\nwhile [ $# -gt 0 ]; do [ "$1" = -o ] && out=$2; shift; done\ncp "$FAKE_RC" "$out"\n')
        for n in ("apt-get", "curl"):
            os.chmod(os.path.join(b, n), 0o755)
        self.path = b + os.pathsep + os.environ["PATH"]
        src = os.path.join(self.t, "src")                                   # 偽の基盤のリポジトリ：2 つの版の bootstrap.sh
        subprocess.run(["git", "init", "-q", "-b", "main", src], check=True, env=GIT_ENV)
        g = ["git", "-C", src, "-c", "user.name=t", "-c", "user.email=t-at-example", "-c", "commit.gpgsign=false"]
        os.makedirs(os.path.join(src, "tools", "ops"))
        self.commits = []
        for who in ("CHECKED", "MAIN"):
            with open(os.path.join(src, "tools", "ops", "bootstrap.sh"), "w") as f:
                f.write(f'echo "BOOT FROM {who} REV=$REV"\n')
            subprocess.run(g + ["add", "-A"], check=True, env=GIT_ENV)
            subprocess.run(g + ["commit", "-qm", who], check=True, env=GIT_ENV)
            self.commits.append(subprocess.run(["git", "-C", src, "rev-parse", "HEAD"], capture_output=True, text=True,
                                               env=GIT_ENV).stdout.strip())
        subprocess.run(["git", "clone", "-q", "--bare", src, os.path.join(self.t, "fake.git")], check=True, env=GIT_ENV)

    def body(self, rc_sha):
        s = text()
        rep = [("/opt/arh-tool-local", os.path.join(self.t, "no-opt")), ("/etc/arh-test-host", os.path.join(self.t, "no-mark")),
               ("/etc/pve", os.path.join(self.t, "no-pve")), ("/var/tmp/arh-entry-XXXXXX", os.path.join(self.t, "arh-entry-XXXXXX")),
               ("/var/tmp/arh-bootstrap.sh", os.path.join(self.t, "boot.sh")),
               ("REPO=https://github.com/t0m0h1r0/ai-research-harness", "REPO=" + os.path.join(self.t, "fake"))]
        for a, b in rep:
            self.assertIn(a, s)
            s = s.replace(a, b)
        s = re.sub(r"^RC_SHA=[0-9a-f]{64}", f"RC_SHA={rc_sha}", s, flags=re.M)
        for real in ("/opt/", "/etc/", "/var/tmp/", "github.com/t0m0h1r0/ai-research-harness.git"):
            self.assertNotIn(real, s.replace("raw.githubusercontent.com", ""))
        return s

    def run_body(self, rc_out, rc_code=0, entry=None, rc_sha=None):
        fake = os.path.join(self.t, "release_check.py")
        with open(fake, "w") as f:
            f.write(f"import sys\nprint({rc_out!r}, end='')\nsys.exit({rc_code})\n")
        sha = rc_sha or hashlib.sha256(open(fake, "rb").read()).hexdigest()
        env = dict(GIT_ENV, PATH=self.path, HOME=os.path.join(self.t, "home"), FAKE_RC=fake,
                   ENTRY_REV=entry if entry is not None else "a" * 40)
        p = subprocess.run(["bash", "-c", self.body(sha)], capture_output=True, text=True, env=env, timeout=120)
        return p.returncode, p.stdout + p.stderr

    def test_runs_the_bootstrap_of_the_checked_commit_and_shows_the_version_first(self):
        c = self.commits[0]
        code, out = self.run_body(f"== 流す版：v0.6.2（{c[:7]}）、承認：#1 のコメント 1\n{c}\n")
        self.assertEqual(code, 0, out)
        self.assertTrue(out.lstrip().startswith("== 流す版：v0.6.2"), out)
        self.assertIn(f"BOOT FROM CHECKED REV={c}", out)                        # main の版でなく、照らした版
        self.assertNotIn("BOOT FROM MAIN", out)
        self.assertIn("取った木の HEAD は、照らした commit と同じ", out)

    def test_each_guard_stops_at_its_step(self):
        c = self.commits[0]
        good = f"== 流す版\n{c}\n"
        cases = {
            "entry-rev": dict(rc_out=good, entry="a" * 7),
            "release-check-tool": dict(rc_out=good, rc_sha="0" * 64),
            "release（終了 1）": dict(rc_out=f"=== RELEASE STOP：承認が無い ===\n{c}\n", rc_code=1),
            "release（40 桁でない）": dict(rc_out="== 流す版\nnot-a-commit\n"),
            "checkout": dict(rc_out=f"== 流す版\n{'b' * 40}\n"),
        }
        for name, kw in cases.items():
            with self.subTest(name):
                code, out = self.run_body(**kw)
                self.assertEqual(code, 1, out)
                self.assertIn(f"=== DEPLOY STOP step={name.split('（')[0]} ===", out)
                self.assertIn("== 次：", out)
                self.assertNotIn("BOOT FROM", out)
        code, out = self.run_body(f"=== RELEASE STOP：承認が無い ===\n", rc_code=1)
        self.assertIn("=== RELEASE STOP：承認が無い ===", out)                    # 照らしの止まりの行を見せる
