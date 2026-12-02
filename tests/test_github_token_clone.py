"""#128 の案 A その 2 の試験：資格情報の手伝い（arh git-credential）、systemd にトークンを渡させる命令、非公開の取得、
動作の確認の (b) の利用者ごとの確かめ。全て偽物（本物の systemd-run・git・gh・claude に届かない）。"""
import importlib.util
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from arh import admin as ad  # noqa: E402
from arh import gitcred  # noqa: E402
from arh import repos as rp  # noqa: E402
from arh import verify as vf  # noqa: E402
from tests_helpers_token import MARK  # noqa: E402

_spec = importlib.util.spec_from_file_location("trepos", os.path.join(HERE, "test_repos.py"))
trepos = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(trepos)
ROOT = os.geteuid() == 0


def done(code=0, out=""):
    return subprocess.CompletedProcess([], code, out, "")


class GitCredentialTests(unittest.TestCase):
    ENV = {"GH_TOKEN": MARK, "ARH_GIT_CRED_PATHS": "o/r"}

    def ask(self, text, action="get", env=None):
        return gitcred.answer(action, text, env or self.ENV)

    def test_answers_only_get_for_github_https_and_listed_path(self):
        for path in ("o/r", "o/r.git", "/o/r.git"):
            with self.subTest(path=path):
                self.assertEqual(self.ask(f"protocol=https\nhost=github.com\npath={path}\n"),
                                 f"username=x-access-token\npassword={MARK}\n")

    def test_refuses_everything_else(self):
        cases = {
            "store": ("protocol=https\nhost=github.com\npath=o/r\n", "store", None),
            "erase": ("protocol=https\nhost=github.com\npath=o/r\n", "erase", None),
            "other host": ("protocol=https\nhost=example.com\npath=o/r\n", "get", None),
            "http": ("protocol=http\nhost=github.com\npath=o/r\n", "get", None),
            "no path (useHttpPath off)": ("protocol=https\nhost=github.com\n", "get", None),
            "other repo": ("protocol=https\nhost=github.com\npath=o/other\n", "get", None),
            "no token": ("protocol=https\nhost=github.com\npath=o/r\n", "get", {"ARH_GIT_CRED_PATHS": "o/r"}),
            "newline token": ("protocol=https\nhost=github.com\npath=o/r\n", "get",
                              {"GH_TOKEN": "a\nb", "ARH_GIT_CRED_PATHS": "o/r"}),
            "no list": ("protocol=https\nhost=github.com\npath=o/r\n", "get", {"GH_TOKEN": MARK}),
            # 完全一致を固定する（E の PR #134 の重要 1）：パスの前方一致・延長、ホストの接尾辞・前方一致
            "path longer": ("protocol=https\nhost=github.com\npath=o/r2\n", "get", None),
            "path shorter": ("protocol=https\nhost=github.com\npath=o/\n", "get", None),
            "path deeper": ("protocol=https\nhost=github.com\npath=o/r/x\n", "get", None),
            "host suffix": ("protocol=https\nhost=notgithub.com\npath=o/r\n", "get", None),
            "host prefix": ("protocol=https\nhost=github.com.evil.example\npath=o/r\n", "get", None),
            "host case": ("protocol=https\nhost=GitHub.com\npath=o/r\n", "get", None),
            "dup key": ("protocol=https\nhost=example.com\nhost=github.com\npath=o/r\n", "get", None),
        }
        for name, (text, action, env) in cases.items():
            with self.subTest(case=name):
                self.assertEqual(self.ask(text, action, env), "")

    def test_answers_the_input_of_current_git(self):
        # git 2.47 が手伝いに渡す実際の形（#128 の S2c で記録）：配列の鍵を複数の行で送る
        text = ("capability[]=authtype\ncapability[]=state\nprotocol=https\nhost=github.com\n"
                "path=o/r.git\nwwwauth[]=Basic realm=\"GitHub\"\nwwwauth[]=Bearer realm=\"x\"\n")
        self.assertEqual(self.ask(text), f"username=x-access-token\npassword={MARK}\n")

    def test_array_keys_do_not_open_the_dup_key_guard(self):
        # 配列の鍵を許しても、1 つの値の鍵の繰り返しは今までどおり拒む
        for text in ("capability[]=a\ncapability[]=b\nprotocol=https\nhost=example.com\nhost=github.com\npath=o/r\n",
                     "protocol=https\nhost=github.com\npath=o/other\npath=o/r\ncapability[]=a\n",
                     "protocol=http\nprotocol=https\nhost=github.com\npath=o/r\n",
                     "protocol=https\nhost[]=github.com\npath=o/r\n",            # 配列の形の host は host でない
                     "protocol=https\nhost=github.com\nhost=example.com\npath=o/r\n",   # 正しい値が先でも拒む
                     "protocol=https\nhost=github.com\npath=o/r\npath=o/other\n",
                     "protocol=https\nhost=github.com\npath=o/r\nx[1]=a\nx[1]=b\n"):   # [] で終わらない鍵の繰り返しは拒む
            with self.subTest(text=text):
                self.assertEqual(self.ask(text), "")


@unittest.skipUnless(__import__("shutil").which("git"), "git が無い")
class RealGitCredentialTests(unittest.TestCase):
    """実物の git から arh git-credential を呼ぶ（#128 の S2c：直に呼ぶと答えるが、git からは値が渡らなかった）。
    入力は、git 2.47.3 が手伝いに渡した実際の形の記録（研究のホストで、入力を書き留めるだけの偽の手伝いで取った）。"""
    GIT_INPUT = "capability[]=authtype\ncapability[]=state\nprotocol=https\nhost=github.com\npath=o/r.git\n\n"

    def fill(self, paths="o/r"):
        tool = os.path.dirname(HERE)
        env = {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "GH_TOKEN": MARK, "ARH_GIT_CRED_PATHS": paths,
               "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1"}
        return subprocess.run(["git", "-c", "credential.helper=", "-c",
                               f"credential.helper=!python3 -I {tool}/bin/arh git-credential",
                               "-c", "credential.useHttpPath=true", "credential", "fill"],
                              input=self.GIT_INPUT, capture_output=True, text=True, env=env, timeout=60)

    def test_git_gets_the_token_through_the_helper(self):
        p = self.fill()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn(f"password={MARK}", p.stdout)

    def test_git_gets_nothing_for_another_repo(self):
        p = self.fill(paths="o/other")
        self.assertNotEqual(p.returncode, 0)
        self.assertNotIn(MARK, p.stdout + p.stderr)


class CommandShapeTests(unittest.TestCase):
    def test_clone_argv_resets_helpers_and_limits_by_path(self):
        a = rp.clone_argv("https://github.com/o/r.git", "main", "/w/.r.tmp-x", "/opt/t")
        self.assertEqual(a[:7], ["git", "-c", "credential.helper=", "-c",
                                 "credential.helper=!python3 -I /opt/t/bin/arh git-credential",
                                 "-c", "credential.useHttpPath=true"])
        self.assertEqual(a[7:], ["clone", "--quiet", "--branch", "main", "https://github.com/o/r.git", "/w/.r.tmp-x"])

    def test_token_argv_lets_systemd_read_the_file(self):
        a = vf.token_argv("arh-a", "/srv/h/arh-a", None, 90, "/etc/arh/p/secrets/github-arh-a.env", ["gh", "api", "x"],
                          {"ARH_GIT_CRED_PATHS": "o/r"}, "/usr/bin/systemd-run")
        self.assertEqual(a[0], "/usr/bin/systemd-run")
        for want in ("--uid=arh-a", "--gid=arh-a", "--wait", "--pipe", "EnvironmentFile=/etc/arh/p/secrets/github-arh-a.env",
                     "RuntimeMaxSec=90", "--setenv=ARH_GIT_CRED_PATHS=o/r", "--setenv=HOME=/srv/h/arh-a"):
            self.assertIn(want, a)
        self.assertEqual(a[a.index("--"):], ["--", "gh", "api", "x"])
        self.assertFalse([x for x in a if "GH_TOKEN" in x])                 # 値も変数名も argv に出さない


class TokenRole(trepos.FakeRole):
    """as_role_token の呼び出しを記録し、git の -c を外した命令で、取得の効果を真似る。"""

    def __init__(self, t):
        super().__init__(t)
        self.token_calls = []

    def as_role_token(self, r, argv, cwd, timeout, token_path, extra_env=None):
        self.token_calls.append((r, list(argv), token_path, dict(extra_env or {})))
        a = list(argv)
        while len(a) > 2 and a[1] == "-c":
            a = [a[0]] + a[3:]
        return self.as_role(r, a, cwd, timeout)


@unittest.skipUnless(ROOT, "root だけ（トークンのファイルを root の所有にするため）")
class PrivateCloneTests(trepos.Base):
    def setUp(self):
        super().setUp()
        self.runner = TokenRole(self)

    def put_token(self, r, mode=0o600):
        p = rp._under(self.root, ad.token_file(self.cfg, f"arh-{r}"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(f"GH_TOKEN={MARK}\n")
        os.chmod(p, mode)
        return p

    def test_without_token_file_clones_as_before(self):
        rep = self.repos()
        self.assertNotEqual(rep["status"], "failed", rep)
        self.assertEqual(self.runner.token_calls, [])

    def test_with_token_file_clone_runs_through_systemd_with_the_role_file(self):
        toks = {r: self.put_token(r) for r in self.cfg["roles"]}
        rep = self.repos()
        self.assertNotEqual(rep["status"], "failed", rep)
        got = {c[0]: c for c in self.runner.token_calls}
        self.assertEqual(set(got), {r for r in self.cfg["roles"]})       # 取得する役割ごとに 1 回
        for r, (_, argv, tp, env) in got.items():
            self.assertEqual(tp, toks[r])                                    # 自分のファイルだけ
            self.assertIn("credential.useHttpPath=true", argv)
            self.assertEqual(env, {"ARH_GIT_CRED_PATHS": "t0m0h1r0/basilisk-cupy"})
            self.assertNotIn(MARK, " ".join(argv))
        self.assertNotIn(MARK, repr(rep))

    def test_bad_token_file_stops_without_cloning(self):
        self.put_token("a", mode=0o644)
        rep = self.repos()
        self.assertEqual(rep["status"], "failed")
        self.assertIn("0600", " ".join(rep.get("problems") or []))
        self.assertFalse([c for c in self.runner.calls if c[0] == "a" and "clone" in c[1]])


class AuthRunner:
    """(b) の偽物：GitHub の読み取りと claude auth status の結果を返す。"""

    def __init__(self, gh_rc=0, claude='{"loggedIn": true}', limit="5000"):
        self.gh_rc, self.claude, self.limit, self.calls, self.popen = gh_rc, claude, limit, [], None

    def as_role_token(self, r, argv, cwd, timeout, token_path, extra_env=None):
        self.calls.append(("token", r, list(argv), token_path))
        return done(0, self.limit + "\n") if "rate_limit" in argv else done(self.gh_rc)

    def as_role(self, r, argv, cwd, timeout):
        self.calls.append(("role", r, list(argv)))
        return done(0, self.claude)


@unittest.skipUnless(ROOT, "root だけ")
class CheckAuthTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        from arh import config
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = config.load(os.path.join(HERE, "..", "profiles", "resume-test", "project.toml"))
        self.conf = os.path.join(self.tmp.name, "conf")
        os.makedirs(os.path.join(self.conf, "secrets"))
        os.chmod(self.conf, 0o755)
        os.chmod(os.path.join(self.conf, "secrets"), 0o750)
        self.user_calls = []

    def put(self, user):
        p = os.path.join(self.conf, "secrets", f"github-{user}.env")
        with open(p, "w") as f:
            f.write(f"GH_TOKEN={MARK}\n")
        os.chmod(p, 0o600)

    def run_user(self, user, argv, tok):
        self.user_calls.append((user, list(argv), tok))
        return done(0, "5000\n") if "rate_limit" in argv else done(0)

    def test_pass_when_every_user_reads_with_own_token(self):
        for u in ("arh-orch", "arh-a", "arh-f"):
            self.put(u)
        rn = AuthRunner()
        res, detail = vf.check_auth(self.cfg, self.conf, rn, vf.Paths(), run_user=self.run_user)
        self.assertEqual(res, vf.PASS, detail)
        self.assertEqual([c[0] for c in self.user_calls], ["arh-orch", "arh-orch"])   # 判定：読み取りと認証の確かめ
        self.assertTrue(self.user_calls[0][1][2].endswith("/issues?per_page=1"))
        toks = {c[1]: c[3] for c in rn.calls if c[0] == "token"}
        self.assertEqual(toks, {r: os.path.join(self.conf, "secrets", f"github-arh-{r}.env") for r in ("a", "f")})
        self.assertNotIn(MARK, detail)

    def test_fail_names_users_and_reasons_without_values(self):
        self.put("arh-a")                                    # 判定と f のファイルが無い
        rn = AuthRunner(claude='{"loggedIn": false}')
        res, detail = vf.check_auth(self.cfg, self.conf, rn, vf.Paths(), run_user=self.run_user)
        self.assertEqual(res, vf.FAIL)
        for want in ("arh-orch：GitHub", "arh-f：GitHub", "arh-a：Claude"):
            self.assertIn(want, detail)
        self.assertNotIn(MARK, detail)
        self.assertNotIn(self.conf, detail)

    def test_unauthenticated_read_of_public_repo_is_fail(self):
        # 公開のリポジトリは認証なしでも読める：API の上限が認証なしの形（60）なら FAIL（空の PASS にしない：E の重要 2）
        for u in ("arh-orch", "arh-a", "arh-f"):
            self.put(u)
        res, detail = vf.check_auth(self.cfg, self.conf, AuthRunner(limit="60"), vf.Paths(), run_user=self.run_user)
        self.assertEqual(res, vf.FAIL)
        self.assertIn("arh-a：GitHub（認証されていない", detail)
        res, _ = vf.check_auth(self.cfg, self.conf, AuthRunner(limit=""), vf.Paths(), run_user=self.run_user)
        self.assertEqual(res, vf.FAIL)

    def test_read_failure_is_fail(self):
        for u in ("arh-orch", "arh-a", "arh-f"):
            self.put(u)
        res, detail = vf.check_auth(self.cfg, self.conf, AuthRunner(gh_rc=1), vf.Paths(), run_user=self.run_user)
        self.assertEqual(res, vf.FAIL)
        self.assertIn("arh-a：GitHub（読み取りの終了 1）", detail)


if __name__ == "__main__":
    unittest.main()
