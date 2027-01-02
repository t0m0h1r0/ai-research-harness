"""arh/repos.py（repositories・dependencies の段、G-14・#61）の試験。**既定が偽物**：試験の全体で、命令の実行
（arh.verify の subprocess.run・Popen）を「呼ばれたら失敗」に差し替える。役割の利用者の命令は、一時の場所の上で効果だけを
真似る偽物の Runner（git・cmp・install・sha256sum・cat・venv・pip・du）。本物の GitHub・PyPI・runuser に届かない。"""

from __future__ import annotations

import contextlib
import hashlib
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from arh import config
from arh import repos as rp
from arh import verify as vf

HERE = os.path.dirname(os.path.abspath(__file__))
PROFILE = os.path.join(HERE, "fixtures", "project_former.toml")
TOOL = os.path.dirname(HERE)
AT = chr(64)                       # 合成の email は実行時に組み立てる（漏えいの検査の規則に当たらないように）
NOREPLY_A = "12345+someone" + AT + "users.noreply.github.com"
NOREPLY_B = "67890+other" + AT + "users.noreply.github.com"
PLAIN_EMAIL = "me" + AT + "example.invalid"
_nets = []


def setUpModule():
    def no_run(*a, **k):
        raise AssertionError("本物の命令に届いた（試験は偽物の Runner を渡す）")
    no_run.net = True
    for attr in ("run", "Popen"):
        n = mock.patch.object(vf.subprocess, attr, no_run)
        n.start()
        _nets.append(n)


def tearDownModule():
    for n in _nets:
        n.stop()


def done(code=0, out=""):
    return subprocess.CompletedProcess([], code, out, "")


class FakeRole:
    """役割の利用者の命令の効果を、一時の場所の上で真似る。"""

    def __init__(self, t):
        self.t, self.calls, self.fail, self.held, self.outside = t, [], {}, set(), []

    @contextlib.contextmanager
    def holding(self, r):
        if self.t.busy == r:
            raise vf.RoleBusy(r)
        self.held.add(r)
        try:
            yield
        finally:
            self.held.discard(r)

    def as_role(self, r, argv, cwd, timeout):
        self.calls.append((r, list(argv)))
        if r not in self.held:
            self.outside.append((r, argv[0]))         # 段の全体を鍵の中で動かしているか（C の判定 PR #75 の重要 1）
        if self.t.busy == r:
            raise vf.RoleBusy(r)
        for key, code in self.fail.items():
            if key in " ".join(argv):
                return done(code)
        a = argv
        if a[:2] == ["git", "--no-optional-locks"]:      # 読み取りの印を外して照らす（印の有無は別の試験で見る）
            a = ["git"] + a[2:]
        if a[:2] == ["git", "--no-replace-objects"]:
            a = ["git"] + a[2:]
        if a[:2] == ["git", "clone"]:
            dest = a[-1]
            os.makedirs(os.path.join(dest, ".git", "hooks"))
            self._w(os.path.join(dest, ".git", "fakeurl"), a[-2])
            self._w(os.path.join(dest, ".git", "fakehead"), self.t.branch_head)   # 取得した直後は枝の先頭
            if self.t.req_text is not None:
                self._w(os.path.join(dest, "requirements.lock"), self.t.req_text)
            return done(0)
        if a[0] == "git" and a[1] == "-C":
            dest, rest = a[2], a[3:]
            if rest == ["config", "--get", "remote.origin.url"]:
                return self._r(os.path.join(dest, ".git", "fakeurl"))
            if rest == ["rev-parse", "HEAD"]:
                return self._r(os.path.join(dest, ".git", "fakehead"))
            if rest[:3] == ["checkout", "--quiet", "--detach"] and len(rest) == 4:
                if rest[3] not in self.t.commits:
                    return done(128)                     # git：取得した中に無いコミット（fatal: reference is not a tree）
                if not self.t.checkout_noop:
                    self._w(os.path.join(dest, ".git", "fakehead"), rest[3])
                return done(0)
            if rest == ["status", "--porcelain"]:
                return done(0, " M work.txt\n" if os.path.exists(os.path.join(dest, "work.txt")) else "")
            if rest == ["config", "--get", "user.email"]:
                return self._r(os.path.join(dest, ".git", "email"))
            if rest[0] == "config" and len(rest) == 3:
                self._w(os.path.join(dest, ".git", rest[1].replace("user.", "")), rest[2])
                return done(0)
        if a[:2] == ["cmp", "-s"]:
            if not os.path.exists(a[3]):
                return done(2)
            return done(0 if open(a[2], "rb").read() == open(a[3], "rb").read() else 1)
        if a[0] == "install":
            shutil.copy(a[-2], a[-1])
            os.chmod(a[-1], 0o755)
            return done(0)
        if a[0] == "sha256sum":
            if not os.path.exists(a[1]):
                return done(1)
            return done(0, hashlib.sha256(open(a[1], "rb").read()).hexdigest() + "  x\n")
        if a[0] == "cat":
            return self._r(a[1])
        if len(a) > 2 and a[1:3] == ["-m", "venv"]:
            os.makedirs(os.path.join(a[3], "bin"))
            return done(0)
        if a[0].endswith("/bin/pip"):
            return done(0)
        if a[0].endswith("/bin/python") and a[1:] == ["-I", "-c", "pass"]:
            return done(0 if self.t.py_ok else 1)
        if a[0].endswith("/bin/python") and a[1] == "-c":
            self._w(a[-1], a[-2])
            return done(0)
        if a[:2] == ["du", "-sk"]:
            return done(0, "1234\tx\n")
        raise AssertionError(f"真似ていない命令：{a[:3]}")

    @staticmethod
    def _w(p, text):
        with open(p, "w") as f:
            f.write(text)

    @staticmethod
    def _r(p):
        try:
            with open(p) as f:
                return done(0, f.read() + "\n")
        except OSError:
            return done(1)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "root")
        self.cfg = config.load(PROFILE)
        self.cfg["deploy"]["git_author_name"] = "t"
        self.cfg["deploy"]["git_author_email"] = NOREPLY_A
        for name in self.cfg["runtimes"]:
            if self.cfg["runtimes"][name]["kind"] == "venv":
                self.cfg["runtimes"][name]["requirements"] = "requirements.lock"
        for r in self.cfg["roles"]:
            os.makedirs(rp._under(self.root, rp.workdir(self.cfg, r)))
        self.busy = None
        self.py_ok = True
        self.req_text = "pkg==1.0 --hash=sha256:" + "0" * 64 + "\n"
        self.branch_head = "ab" * 20                      # 取得した直後の HEAD（default_branch の先頭）
        self.commits = {"ab" * 20, "cd" * 20}             # 取得した中にあるコミット
        self.checkout_noop = False                        # checkout が 0 で終わるのに HEAD が動かない形（故障の注入）
        self.runner = FakeRole(self)

    def repos(self, dry=False):
        return rp.stage_repositories(self.cfg, self.root, self.runner, dry, TOOL)

    def deps(self, dry=False):
        return rp.stage_dependencies(self.cfg, self.root, self.runner, dry)

    def dest(self, r="a", key="research"):
        return rp._under(self.root, rp.clone_dir(self.cfg, r, key))


class RepositoriesTests(Base):
    def test_clone_rename_author_hook_and_idempotent(self):
        rep = self.repos()
        self.assertEqual(rep["status"], "done", rep["problems"])
        self.assertEqual(self.runner.outside, [])                      # 段の全体を役割の鍵の中で（C の重要 1）
        self.assertEqual(rep["clones"]["a/research"], {"head": "ab" * 20, "rev": None, "clean": True})   # 確かめる版（E の Major 2）
        d = self.dest()
        self.assertTrue(os.path.isdir(os.path.join(d, ".git")))
        self.assertEqual(open(os.path.join(d, ".git", "email")).read(), self.cfg["deploy"]["git_author_email"])
        hook = os.path.join(d, ".git", "hooks", "pre-push")
        self.assertEqual(open(hook, "rb").read(), open(os.path.join(TOOL, "arh", "hooks", "pre-push"), "rb").read())
        self.assertFalse([n for n in os.listdir(os.path.dirname(d)) if ".tmp-" in n])     # 一時の名前は名前を変えた
        clones = [a for r, a in self.runner.calls if a[:2] == ["git", "clone"]]
        self.assertEqual(len(clones), len(self.cfg["roles"]))           # clone = true の research だけ、役割ごと
        self.assertTrue(all(c[c.index("--branch") + 1] == "main" for c in clones))
        self.runner.calls = []
        rep = self.repos()                                              # 2 回目：取得も設定もしない
        self.assertEqual((rep["status"], rep["actions"], rep["same"]), ("done", [], len(self.cfg["roles"])))
        self.assertFalse([a for r, a in self.runner.calls if a[:2] == ["git", "clone"] or a[0] == "install"])
        self.assertFalse([a for r, a in self.runner.calls if "checkout" in a])   # 固定が無ければ取り出さない（#91）

    def test_read_only_git_does_not_take_optional_locks(self):
        # 読み取りの git は --no-optional-locks（index を書き直さない。M5 の 3 回目の T-10・T-11、#54）。書く git には付けない
        self.repos()
        self.repos()
        gits = [a for r, a in self.runner.calls if a[:1] == ["git"]]
        reads = [a for a in gits if ("status" in a or "rev-parse" in a or "--get" in a)]
        writes = [a for a in gits if "clone" in a or ("config" in a and "--get" not in a)]
        self.assertTrue(reads and writes)
        self.assertTrue(all(a[1] == "--no-optional-locks" for a in reads), reads)
        self.assertFalse([a for a in writes if "--no-optional-locks" in a])

    def test_existing_clone_is_not_changed(self):
        self.repos()
        d = self.dest()
        with open(os.path.join(d, "work.txt"), "w") as f:
            f.write("未コミットの変更")                                  # R-DEP-3
        rep = self.repos()
        self.assertEqual(open(os.path.join(d, "work.txt")).read(), "未コミットの変更")
        self.assertEqual(rep["clones"]["a/research"]["clean"], False)    # 変えないが、清潔でないことを記録
        FakeRole._w(os.path.join(d, ".git", "fakeurl"), "https://github.com/other/repo.git")
        rep = self.repos()
        self.assertEqual(rep["status"], "failed")
        self.assertIn("URL が設定と違う", rep["problems"][0])

    def test_non_git_dir_link_and_other_hook_are_conflicts(self):
        os.makedirs(self.dest())                                       # git でない
        rep = self.repos()
        self.assertIn("git のリポジトリでない", rep["problems"][0])
        os.rmdir(self.dest())
        os.symlink(self.tmp.name, self.dest())                         # リンク
        self.assertIn("ディレクトリでない", self.repos()["problems"][0])
        os.unlink(self.dest())
        self.repos()
        FakeRole._w(os.path.join(self.dest(), ".git", "hooks", "pre-push"), "#!/bin/sh\nexit 0\n")   # 別のフック
        rep = self.repos()
        self.assertEqual(rep["status"], "failed")
        self.assertIn("pre-push のフックが別の物", rep["problems"][0])

    def test_author_is_required_and_noreply_only(self):
        for name, email, want in ((None, None, "ローカルの上書きに無い"), ("t", PLAIN_EMAIL, "noreply")):
            self.cfg["deploy"]["git_author_name"], self.cfg["deploy"]["git_author_email"] = name, email
            rep = self.repos()
            self.assertEqual(rep["status"], "failed")
            self.assertIn(want, rep["problems"][0])
            self.assertFalse([a for r, a in self.runner.calls if a[:2] == ["git", "clone"]])   # 決めずに取得しない
        self.cfg["deploy"]["git_author_email"] = NOREPLY_A
        self.repos()
        FakeRole._w(os.path.join(self.dest(), ".git", "email"), NOREPLY_B)
        self.assertIn("作者の email が設定と違う", self.repos()["problems"][0])

    def test_failed_clone_leaves_temp_and_is_reported_next_time(self):
        self.runner.fail = {"git clone": 128}
        rep = self.repos()
        self.assertEqual(rep["status"], "failed")
        self.assertIn("取得に失敗", rep["problems"][0])
        self.assertFalse(os.path.exists(self.dest()))                  # 最終の場所に作りかけを残さない
        os.makedirs(os.path.join(os.path.dirname(self.dest()), ".research.tmp-abc"))   # 中断の残り（消さない）
        self.runner.fail = {}
        rep = self.repos()
        self.assertIn("a/.research.tmp-abc", rep["stray"])
        self.assertTrue(os.path.isdir(os.path.join(os.path.dirname(self.dest()), ".research.tmp-abc")))

    def test_busy_role_and_dry_run(self):
        self.busy = "a"
        rep = self.repos()
        self.assertEqual(rep["status"], "failed")
        self.assertIn("役割が動いている", rep["problems"][0])
        self.busy = None
        self.runner.calls = []
        rep = self.repos(dry=True)
        self.assertEqual(rep["status"], "planned")
        self.assertEqual(self.runner.calls, [])                        # dry-run は役割の利用者で何も動かさない
        self.assertFalse(os.path.exists(self.dest()))


class DependenciesTests(Base):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.repos()["status"], "done")
        self.runner.calls = []

    def venv_roles(self):
        return [r for r in self.cfg["roles"] if self.cfg["runtimes"][self.cfg["roles"][r]["runtime"]]["kind"] == "venv"]

    def venv(self, r="a"):
        return rp._under(self.root, rp.venv_dir(self.cfg, r))

    def test_per_role_venv_with_hashes_marker_and_cost(self):
        rep = self.deps()
        self.assertEqual(rep["status"], "done", rep["problems"])
        venvs = {self.venv(r) for r in self.venv_roles()}
        self.assertEqual(len(venvs), len(self.venv_roles()))           # 役割ごとに別の環境（F の判断）
        self.assertTrue(all(os.path.isdir(v) for v in venvs))
        pips = [a for r, a in self.runner.calls if a[0].endswith("/bin/pip")]
        self.assertTrue(all("--require-hashes" in a for a in pips if "-r" in a))
        sha = hashlib.sha256(self.req_text.encode()).hexdigest()
        self.assertEqual(open(os.path.join(self.venv(), rp.MARK)).read(),
                         rp.mark_text(sha, self.cfg["dependencies"]["python"],
                                      self.cfg["runtimes"][self.cfg["roles"]["a"]["runtime"]].get("extras") or []))
        self.assertEqual(self.runner.outside, [])                      # 全ての命令が役割の鍵の中
        eds = [a for r, a in self.runner.calls if "-e" in a]
        self.assertTrue(eds and all("--no-build-isolation" in a and "--no-index" in a for a in eds))   # 重要 2
        self.assertEqual(rep["cost"]["a"]["kib"], 1234)
        self.assertIn("seconds", rep["cost"]["a"])
        self.runner.calls = []
        rep = self.deps()                                               # 2 回目：同じ
        self.assertEqual((rep["actions"], rep["same"]), ([], len(self.venv_roles())))
        self.assertFalse([a for r, a in self.runner.calls if "venv" in a])

    def test_incomplete_or_changed_env_is_renamed_not_deleted(self):
        os.makedirs(os.path.join(self.venv(), "bin"))                  # 印の無い環境（途中で止まった）
        with open(os.path.join(self.venv(), "keep.txt"), "w") as f:
            f.write("x")
        rep = self.deps()
        self.assertEqual(rep["status"], "done", rep["problems"])
        wd = os.path.dirname(self.venv())
        old = [n for n in os.listdir(wd) if ".incomplete-" in n]
        self.assertEqual(len(old), 1)
        self.assertTrue(os.path.exists(os.path.join(wd, old[0], "keep.txt")))   # 消さずに残す
        self.req_text = "pkg==2.0 --hash=sha256:" + "1" * 64 + "\n"   # 一覧が変わる
        FakeRole._w(os.path.join(self.dest(), "requirements.lock"), self.req_text)
        rep = self.deps()
        self.assertTrue(any("名前を変えて残した" in x for x in rep["actions"] if x.startswith("a：")))

    def test_marker_includes_python_and_extras(self):
        self.deps()
        self.runner.calls = []
        self.cfg["dependencies"]["python"] = "3.99"                     # 解釈系の版が変わる → 作り直す
        rep = self.deps()
        self.assertTrue(any("名前を変えて残した" in x for x in rep["actions"]))
        self.runner.calls = []
        name = self.cfg["roles"]["a"]["runtime"]
        self.cfg["runtimes"][name]["extras"] = ["gpu"]                   # extras が変わる → 作り直す
        rep = self.deps()
        self.assertTrue(any(x.startswith("a：前の環境") for x in rep["actions"]))

    def test_broken_env_with_marker_is_rebuilt(self):
        self.deps()
        self.py_ok = False                                               # 印はあるが解釈系が起動できない（E の Minor）
        rep = self.deps()
        self.assertTrue(any(x.startswith("a：前の環境") for x in rep["actions"]))

    def test_runtime_without_requirements_is_not_installed_and_reported(self):
        for name in self.cfg["runtimes"]:
            self.cfg["runtimes"][name].pop("requirements", None)
        rep = self.deps()
        self.assertEqual(rep["status"], "partial")                      # done にしない（E の Major 1）
        self.assertEqual(len(rep["not_installed"]), len(self.venv_roles()))
        self.assertIn("導入しない", rep["not_installed"][0])
        self.assertFalse([a for r, a in self.runner.calls if "venv" in a or a[0].endswith("/bin/pip")])

    def test_failures_stop(self):
        self.runner.fail = {"--require-hashes": 1}
        rep = self.deps()
        self.assertEqual(rep["status"], "failed")
        self.assertIn("pipが失敗", rep["problems"][0])
        self.assertFalse(os.path.exists(os.path.join(self.venv(), rp.MARK)))   # 印を書かない
        self.runner.fail = {}
        os.unlink(os.path.join(self.dest(), "requirements.lock"))
        self.assertIn("固定の一覧を読めない", self.deps()["problems"][0])

    def test_dry_run_runs_nothing(self):
        rep = self.deps(dry=True)
        self.assertEqual(rep["status"], "planned")
        self.assertEqual(self.runner.calls, [])


class ConfigTests(unittest.TestCase):
    def test_author_only_in_local_and_noreply(self):
        d = config.load(PROFILE)
        d["deploy"]["git_author_email"] = NOREPLY_A
        d["deploy"]["git_author_name"] = "t"
        self.assertTrue(any("公開の設定に置かない" in e for e in config.validate(d, public=True)))
        self.assertEqual([e for e in config.validate(d, public=False) if "git_author" in e], [])
        d["deploy"]["git_author_email"] = PLAIN_EMAIL
        self.assertTrue(any("noreply の形" in e for e in config.validate(d, public=False)))




class PinnedRevTests(Base):
    """repositories.<key>.rev（#91）：取得の後に一時の名前の中で固定の版を取り出し、一致してから名前を変える。既にある
    クローンの版が違えば、変えずに衝突。"""
    REV = "cd" * 20

    def setUp(self):
        super().setUp()
        self.cfg["repositories"]["research"]["rev"] = self.REV

    def test_pinned_clone_checks_out_in_temp_before_rename(self):
        rep = self.repos()
        self.assertEqual(rep["status"], "done", rep["problems"])
        self.assertEqual(rep["clones"]["a/research"], {"head": self.REV, "rev": self.REV, "clean": True})
        self.assertIn(f"a/research：取得した（版 {self.REV[:12]} に固定）", rep["actions"])
        co = [a for r, a in self.runner.calls if r == "a" and "checkout" in a]
        self.assertEqual(len(co), 1)
        self.assertIn(".research.tmp-", co[0][2])                        # 一時の名前の中で（最終の場所ではない）
        self.assertEqual(co[0][3:], ["checkout", "--quiet", "--detach", self.REV])
        self.assertNotIn("--no-optional-locks", co[0])                  # 書く git には付けない
        self.assertEqual(self.runner.outside, [])
        self.runner.calls = []
        rep = self.repos()                                              # 2 回目：同じ版なら「同じ」、取り出さない
        self.assertEqual((rep["status"], rep["same"]), ("done", len(self.cfg["roles"])))
        self.assertFalse([a for r, a in self.runner.calls if "checkout" in a])

    def test_rev_not_in_clone_fails_and_keeps_temp(self):
        self.commits = {"ab" * 20}
        rep = self.repos()
        self.assertEqual(rep["status"], "failed")
        self.assertIn("固定の版（cdcdcdcdcdcd）を取り出せない", rep["problems"][0])
        self.assertFalse(os.path.exists(self.dest()))                   # 最終の場所に違う版を置かない
        self.assertTrue([n for n in os.listdir(os.path.dirname(self.dest())) if n.startswith(".research.tmp-")])

    def test_checkout_without_matching_head_fails(self):
        self.checkout_noop = True                                       # 0 で終わるのに HEAD が動かない
        rep = self.repos()
        self.assertEqual(rep["status"], "failed")
        self.assertIn("一致しない", rep["problems"][0])
        self.assertFalse(os.path.exists(self.dest()))

    def test_existing_clone_with_other_head_is_conflict_and_unchanged(self):
        del self.cfg["repositories"]["research"]["rev"]
        self.repos()                                                    # 固定なしで取得（枝の先頭 ab…）
        self.cfg["repositories"]["research"]["rev"] = self.REV
        self.runner.calls = []
        rep = self.repos()
        self.assertEqual(rep["status"], "failed")
        self.assertIn("既にあるクローンの版が固定の版（cdcdcdcdcdcd）と違う", rep["problems"][0])
        self.assertFalse([a for r, a in self.runner.calls if "checkout" in a or (a[0] == "git" and "config" in a
                                                                                  and "--get" not in a)])
        self.assertEqual(open(os.path.join(self.dest(), ".git", "fakehead")).read(), "ab" * 20)   # 変えていない

    def test_existing_clone_with_unreadable_head_is_conflict(self):
        # 既にあるクローンの版が読めない時も、固定の版と照らせないので止める（E の PR #117 の軽微 2）
        del self.cfg["repositories"]["research"]["rev"]
        self.repos()
        self.cfg["repositories"]["research"]["rev"] = self.REV
        FakeRole._w(os.path.join(self.dest(), ".git", "fakehead"), "not-a-sha")
        rep = self.repos()
        self.assertEqual(rep["status"], "failed")
        self.assertIn("既にあるクローンの版を読めない", rep["problems"][0])

    def test_dry_run_shows_pin_and_runs_nothing(self):
        self.runner.calls = []
        rep = self.repos(dry=True)
        self.assertIn(f"a/research：取得する（版 {self.REV[:12]} に固定）", rep["actions"])
        self.assertEqual(self.runner.calls, [])


class RevConfigTests(unittest.TestCase):
    def test_rev_accepts_only_full_lowercase_sha(self):
        import tomllib
        with open(PROFILE, "rb") as f:
            base = tomllib.load(f)
        ok = "0123456789abcdef" * 2 + "01234567"
        for value, good in ((ok, True), (ok.upper(), False), (ok[:39], False), (ok + "0", False), ("main", False),
                            ("v1.0", False), ("HEAD", False), (ok[:12], False), (ok + "\n", False)):   # 末尾の改行（C の軽微 1）
            d = __import__("copy").deepcopy(base)
            d["repositories"]["research"]["rev"] = value
            errs = config.validate(d)
            self.assertEqual(errs == [], good, (value, errs))
            if not good:
                self.assertTrue(any("SHA" in e for e in errs), errs)

    def test_rev_requires_clone(self):
        # 取得しないリポジトリの固定は、黙って無視せず設定の誤り（E の PR #117 の軽微 3）
        import tomllib
        with open(PROFILE, "rb") as f:
            d = tomllib.load(f)
        ok = "0123456789abcdef" * 2 + "01234567"
        key = next(k for k, v in d["repositories"].items() if not v.get("clone"))
        d["repositories"][key]["rev"] = ok
        errs = config.validate(d)
        self.assertTrue(any(f"repositories.{key}.rev" in e and "clone = true" in e for e in errs), errs)
        d["repositories"][key]["clone"] = True
        self.assertFalse([e for e in config.validate(d) if f"repositories.{key}.rev" in e])


REAL_POPEN = subprocess.Popen


class RealGitRole:
    """本物の git で、ローカルの一時のリポジトリだけを相手にする Runner（網の外の REAL_POPEN。ネットワークに届かない）。"""

    def __init__(self, home):
        self.env = {"PATH": "/usr/bin:/bin", "HOME": home, "GIT_CONFIG_GLOBAL": os.devnull,
                    "GIT_CONFIG_NOSYSTEM": "1", "LANG": "C"}

    @contextlib.contextmanager
    def holding(self, r):
        yield

    def as_role(self, r, argv, cwd, timeout):
        if argv[0] not in ("git", "cmp", "install"):
            raise AssertionError(f"想定外の命令：{argv[0]}")
        p = REAL_POPEN(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env)
        out, err = p.communicate(timeout=timeout)
        return subprocess.CompletedProcess(argv, p.returncode, out, err)


class RealGitPinTests(Base):
    def setUp(self):
        super().setUp()
        self.runner = RealGitRole(self.tmp.name)
        self.src = os.path.join(self.tmp.name, "src")
        g = lambda *a: self.runner.as_role("x", ["git", "-C", self.src, *a], None, 60)
        os.makedirs(self.src)
        self.assertEqual(g("init", "-q", "-b", "main").returncode, 0)
        g("config", "user.name", "t"); g("config", "user.email", NOREPLY_A)
        revs = []
        for i in range(2):
            with open(os.path.join(self.src, "f.txt"), "w") as f:
                f.write(str(i))
            g("add", "f.txt"); g("commit", "-q", "-m", f"c{i}")
            revs.append(g("rev-parse", "HEAD").stdout.strip())
        self.first, self.second = revs
        for k in list(self.cfg["repositories"]):
            self.cfg["repositories"][k]["clone"] = (k == "research")
        self.cfg["repositories"]["research"]["url"] = self.src           # 試験だけ：ローカルの道（設定の検査の外）
        self.cfg["roles"] = {"a": self.cfg["roles"]["a"]}

    def test_real_git_pins_older_commit_and_detects_moved_head(self):
        self.cfg["repositories"]["research"]["rev"] = self.first
        rep = self.repos()
        self.assertEqual(rep["status"], "done", rep["problems"])
        self.assertEqual(rep["clones"]["a/research"]["head"], self.first)  # 枝の先頭（second）ではなく固定の版
        self.assertEqual(self.repos()["same"], 1)                       # 2 回目は同じ
        self.runner.as_role("a", ["git", "-C", self.dest(), "checkout", "-q", self.second], None, 60)
        rep = self.repos()
        self.assertEqual(rep["status"], "failed")
        self.assertIn("固定の版", rep["problems"][0])
        out = self.runner.as_role("a", ["git", "-C", self.dest(), "rev-parse", "HEAD"], None, 60).stdout.strip()
        self.assertEqual(out, self.second)                              # 変えていない

    def test_real_git_unknown_rev_fails(self):
        self.cfg["repositories"]["research"]["rev"] = "0" * 40
        rep = self.repos()
        self.assertEqual(rep["status"], "failed")
        self.assertIn("取り出せない", rep["problems"][0])
        self.assertFalse(os.path.exists(self.dest()))

if __name__ == "__main__":
    unittest.main()
