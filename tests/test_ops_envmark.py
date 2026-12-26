"""tools/ops/envmark.py（v0.3.1：「いま書いてよい環境」の印）の試験。gh は偽（応答の形は gh api の実物から：無い時は終了 1 で
本文に "status":"404"、在る時は content〔base64〕と sha）。本物の gh は呼ばない（run を差し替える）。"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import old_team  # noqa: E402,F401  前の役の文字の試験
import base64
import datetime as dt
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools", "ops"))
spec = importlib.util.spec_from_file_location("envmark", os.path.join(HERE, "..", "tools", "ops", "envmark.py"))
EM = importlib.util.module_from_spec(spec)
spec.loader.exec_module(EM)
import preserve  # noqa: E402
import role  # noqa: E402

NOW = dt.datetime(2026, 12, 7, 12, 0, 0, tzinfo=dt.timezone.utc)
NOTFOUND = '{"message":"Not Found","documentation_url":"https://docs.github.com/rest/repos/contents","status":"404"}'


class EnvmarkTests(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="arh-envmark-test-")
        self.addCleanup(shutil.rmtree, self.work, True)
        self.mark = None          # 置き先の印（dict）と sha
        self.sha = None
        self.vis = [{"private": True, "visibility": "private"}]
        self.calls = []
        self.put_rc = 0
        self.get_rc = None
        self.dest_rc = 0
        self.history = []          # gh api repos/R/commits?path=… の実物の形（コミットの配列。sha を見る）
        self.last = None
        self.windows = ""          # tmux list-panes の出力（「窓の名 番号」の行）
        self.proc = os.path.join(self.work, "proc")              # 試験の処理だけを並べた偽の /proc（本物のこのホストを読まない）
        os.makedirs(self.proc)

    def run_(self, argv, **kw):
        self.calls.append(argv)
        if argv[0] == "tmux":
            return subprocess.CompletedProcess(argv, 0 if self.windows else 1, self.windows, "")
        self.assertEqual(argv[:2], ["gh", "api"])
        if argv[2] == f"repos/{preserve.DEST}" and argv[3:] == ["--jq", ".full_name"]:   # 印の置き先が読めるか
            return subprocess.CompletedProcess(argv, self.dest_rc, "" if self.dest_rc else preserve.DEST + "\n",
                                               "gh: Not Found (HTTP 404)" if self.dest_rc else "")
        if argv[2] == f"repos/{preserve.DEST}":                                # 非公開の確かめ
            v = self.vis.pop(0) if len(self.vis) > 1 else self.vis[0]
            return subprocess.CompletedProcess(argv, 0, json.dumps(v), "")
        if "-X" in argv:
            self.assertEqual(argv[2:5], ["-X", "PUT", f"repos/{preserve.DEST}/contents/active/writer.json"])
            if self.put_rc:
                return subprocess.CompletedProcess(argv, self.put_rc, "", "HTTP 409")
            f = dict(x.split("=", 1) for x in argv[5:] if "=" in x)
            self.assertEqual(f.get("sha"), self.sha)                           # 今の版を渡す（無い時は渡さない）
            self.mark = json.loads(base64.b64decode(f["content"]))
            self.sha = "s" + str(len(self.calls))
            return subprocess.CompletedProcess(argv, 0, "{}", "")
        if "commits?path=active/writer.json" in argv[2]:                       # 印の履歴（新しい順）
            return subprocess.CompletedProcess(argv, 0, json.dumps(self.history), "")
        if "?ref=" in argv[2]:                                                 # 消える前の最後の印
            body = base64.b64encode(json.dumps(self.last).encode()).decode()
            return subprocess.CompletedProcess(argv, 0, json.dumps({"content": body, "sha": "old"}), "")
        self.assertEqual(argv[2], f"repos/{preserve.DEST}/contents/active/writer.json")
        if self.get_rc:
            return subprocess.CompletedProcess(argv, self.get_rc, "", "HTTP 502")
        if self.mark is None:
            return subprocess.CompletedProcess(argv, 1, NOTFOUND, "gh: Not Found (HTTP 404)")
        body = base64.b64encode(json.dumps(self.mark).encode()).decode()
        return subprocess.CompletedProcess(argv, 0, json.dumps({"content": body, "sha": self.sha, "encoding": "base64"}), "")

    def main(self, *args):
        out = io.StringIO()
        code = EM.main(["--work", self.work, *args], run=self.run_, out=out, now=lambda: NOW, proc=self.proc)
        return code, out.getvalue()

    def name(self):
        with open(os.path.join(self.work, ".arh-env")) as f:
            return f.read().strip()

    def puts(self):
        return [c for c in self.calls if "-X" in c]

    def test_same_dest_as_preserve(self):
        self.assertEqual(role.MARK_DEST, preserve.DEST)

    def test_init_once(self):
        code, out = self.main("init")
        self.assertEqual(code, 0)
        n = self.name()
        self.assertRegex(n, r"^env-[0-9a-f]{8}$")
        self.assertEqual(os.stat(os.path.join(self.work, ".arh-env")).st_mode & 0o777, 0o600)
        self.assertIn("既に在る", self.main("init")[1])
        self.assertEqual(self.name(), n)

    def test_status(self):
        self.main("init")
        me = self.name()
        self.assertEqual(self.main("status")[0], 3)                            # 印が無い
        self.mark, self.sha = {"env": me, "since": "2026-12-07T11:00:00Z"}, "s0"
        code, out = self.main("status")
        self.assertEqual(code, 0)
        self.assertIn(f"この環境 {me} が書いてよい", out)
        self.mark = {"env": "env-00000000", "since": "2026-12-07T10:00:00Z"}
        code, out = self.main("status")
        self.assertEqual(code, 2)
        self.assertIn("別の環境 env-00000000 が書いてよい（世代 ―、2026-12-07T10:00:00Z から）", out)
        self.get_rc = 1
        self.assertEqual(self.main("status")[0], 1)                            # 読めない
        self.get_rc = None
        self.mark = {"env": "壊れ"}
        self.assertIn("印の中身が壊れている", self.main("status")[1])
        self.mark = None
        self.dest_rc = 1                                                       # C の #184：置き先そのものが読めない
        code, out = self.main("status")
        self.assertEqual(code, 1)
        self.assertIn("印の置き先を読めない", out)
        code, out = self.main("claim", "--from", "none", "--old-stopped")
        self.assertEqual(code, 1)
        self.assertEqual(self.puts(), [])

    def test_status_without_name_is_other(self):
        """名の無い環境で印が在る時は「別の環境」（終了 2）。読めないと取り違えない（v0.3.1 の予備の LXC の文の偽物の流しで見つけた）。"""
        self.mark, self.sha = {"env": "env-0000abcd", "gen": 1, "since": "2026-12-07T13:00:00Z"}, "s1"
        code, out = self.main("status")
        self.assertEqual(code, 2)
        self.assertIn("別の環境 env-0000abcd が書いてよい（世代 1、2026-12-07T13:00:00Z から。この環境は名なし）", out)
        self.assertFalse(os.path.exists(os.path.join(self.work, ".arh-env")))   # status は名を作らない
        os.makedirs(os.path.join(self.work, "session-g"))
        tm = role.Tmux(lambda *a, **k: subprocess.CompletedProcess([], 1, "", ""), "/nonexistent/sock")
        with self.assertRaises(role.Stop) as cm:                               # start も起こさない
            role.start(self.work, "g", None, True, "/bin/true", tm, [], io.StringIO(), lambda: NOW, self.run_)
        self.assertIn("この環境は名なし", str(cm.exception))

    def test_vanished_mark_is_not_none(self):
        """その 74 の A：運用を始めた後に印が消えた時は「印が無い」と読まない。start も status も止まり、戻すのは --from vanished だけ。"""
        self.main("init")
        me = self.name()
        self.history = [{"sha": "d" * 40}, {"sha": "w" * 40}]                   # 消した書き込み・その前の書き込み
        self.last = {"env": "env-0000abcd", "gen": 7, "since": "2026-12-07T09:00:00Z"}
        code, out = self.main("status")
        self.assertEqual(code, 1)
        self.assertIn("印が消えた（前は在った。最後は env-0000abcd（世代 7））", out)
        os.makedirs(os.path.join(self.work, "session-g"))
        tm = role.Tmux(lambda *a, **k: subprocess.CompletedProcess([], 1, "", ""), "/nonexistent/sock")
        with self.assertRaises(role.Stop) as cm:
            role.start(self.work, "g", None, True, "/bin/true", tm, [], io.StringIO(), lambda: NOW, self.run_)
        self.assertIn("印が消えた", str(cm.exception))
        code, out = self.main("claim", "--from", "none", "--old-stopped")       # 初めての形では戻せない
        self.assertEqual(code, 1)
        self.assertIn("印は vanished（--from none と合わない）", out)
        self.assertEqual(self.puts(), [])
        code, out = self.main("claim", "--from", "vanished", "--old-stopped")
        self.assertEqual(code, 0, out)
        self.assertEqual((self.mark["env"], self.mark["gen"]), (me, 8))          # 世代は消える前の続き
        self.assertIn("前の環境を止めた事は、人の申告（--old-stopped）で確かめた。技術の強制ではない", out)
        self.history = [{"sha": "d" * 40}]                                     # 最後の中身が読めない形
        self.mark = None
        code, out = self.main("status")
        self.assertIn("最後の中身は読めない", out)

    def test_claim_first_and_switch_and_lost_old_env(self):
        code, out = self.main("claim", "--from", "none")
        self.assertEqual(code, 1)
        self.assertIn("先に init", out)
        self.main("init")
        me = self.name()
        code, out = self.main("claim", "--from", "none", "--old-stopped", "--note", "初めの印")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.mark, {"env": me, "gen": 1, "since": "2026-12-07T12:00:00Z", "note": "初めの印"})
        self.assertIn("この環境", self.main("claim", "--from", "none", "--old-stopped")[1])     # 既にこの環境：替えない
        self.assertEqual(len(self.puts()), 1)
        self.mark, self.sha = {"env": "env-0000abcd", "gen": 4, "since": "2026-12-07T09:00:00Z"}, "s9"   # 古い環境が失われた
        code, out = self.main("claim", "--from", "none", "--old-stopped")
        self.assertEqual(code, 1)
        self.assertIn("印は env-0000abcd（--from none と合わない）", out)
        code, out = self.main("status")
        self.assertIn("別の環境 env-0000abcd が書いてよい（世代 4、", out)       # status が前の環境の名・世代を出す
        code, out = self.main("claim", "--from", "env-0000abcd")
        self.assertEqual(code, 1)
        self.assertIn("--old-stopped が要る", out)                              # 人の確かめの引数が無ければ止まる
        self.assertEqual(self.mark["env"], "env-0000abcd")
        code, out = self.main("claim", "--from", "env-0000abcd", "--old-stopped")
        self.assertEqual(code, 0, out)
        self.assertEqual((self.mark["env"], self.mark["gen"]), (me, 5))         # 世代は 1 増える
        self.assertIn("（世代 5）", out)

    def test_claim_refusals(self):
        self.main("init")
        for args, word in ((["claim", "--from", "x", "--old-stopped"], "--from は"),
                           (["claim", "--from", "none", "--old-stopped", "--note", "x" * 101], "100 字"),
                           (["claim", "--from", "none", "--old-stopped", "--note", "token=ghp_" + "a" * 36], "門に当たった")):
            code, out = self.main(*args)
            self.assertEqual(code, 1, args)
            self.assertIn(word, out, args)
        self.vis = [{"private": False, "visibility": "public"}]
        self.assertIn("非公開でない", self.main("claim", "--from", "none", "--old-stopped")[1])
        self.vis = [{"private": True, "visibility": "private"}, {"private": False, "visibility": "public"}]
        self.assertIn("非公開でない", self.main("claim", "--from", "none", "--old-stopped")[1])  # 書く直前にもう一度
        self.vis = [{"private": True, "visibility": "private"}]
        self.put_rc = 1
        self.assertIn("印を書けない", self.main("claim", "--from", "none", "--old-stopped")[1])   # 版が合わない（409 など）
        self.assertEqual(self.mark, None)

    def test_env_name_and_records_are_not_preserved(self):
        """ユーザーの指示その 73 の 3：環境の名・印・待ちの記録・役割の印は保全の写しに入らない（戻した環境は新しい名を作る）。"""
        for rel in (".arh-env", ".arh-waits/g.json", ".arh-roles/g.json", ".arh-roles/g.stopped.json"):
            os.makedirs(os.path.dirname(os.path.join(self.work, rel)) or self.work, exist_ok=True)
            with open(os.path.join(self.work, rel), "w") as f:
                f.write("x\n")
        home = os.path.join(self.work, "home")
        os.makedirs(os.path.join(home, ".claude", "projects", preserve.slug(self.work), "memory"))
        srcs = [s for s, _ in preserve.sources(self.work, home)] + [s for s, _ in preserve.extra(self.work)[0]]
        self.assertFalse([s for s in srcs if ".arh-" in s], srcs)

    def test_role_start_obeys_the_mark(self):
        os.makedirs(os.path.join(self.work, "session-g"))
        self.main("init")
        self.mark, self.sha = {"env": "env-00000000", "gen": 3, "since": "2026-12-07T10:00:00Z"}, "s0"
        out = io.StringIO()
        ps = []
        tm = role.Tmux(lambda *a, **k: subprocess.CompletedProcess([], 1, "", ""), "/nonexistent/sock")
        with self.assertRaises(role.Stop) as cm:
            role.start(self.work, "g", None, True, "/bin/true", tm, ps, out, lambda: NOW, self.run_)
        self.assertIn("別の環境 env-00000000 が書いてよい（世代 3、2026-12-07T10:00:00Z から）", str(cm.exception))
        self.assertFalse(os.path.exists(os.path.join(self.work, ".arh-roles", "g.json")))
        self.get_rc = 1
        with self.assertRaises(role.Stop) as cm:
            role.start(self.work, "g", None, True, "/bin/true", tm, ps, out, lambda: NOW, self.run_)
        self.assertIn("印を確かめられない", str(cm.exception))

    def see(self, pid, argv, cwd):
        d = os.path.join(self.proc, str(pid))
        os.makedirs(d)
        with open(os.path.join(d, "cmdline"), "wb") as f:
            f.write(b"\0".join(a.encode() for a in argv) + b"\0")
        os.symlink(cwd, os.path.join(d, "cwd"))

    def mine(self):
        self.main("init")
        me = self.name()
        self.mark, self.sha = {"env": me, "gen": 2, "since": "2026-12-07T10:00:00Z", "note": ""}, "s0"
        return me

    def test_release_and_cancel(self):
        """v0.5 の T1：手放す・流し直し・取り消し。世代は変えない。手放した環境は status 4、role.py start は止まる。"""
        me = self.mine()
        code, out = self.main("release", "--snapshot", "20261207T120000Z", "--note", "通し")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.mark, {"env": me, "gen": 2, "since": "2026-12-07T10:00:00Z", "note": "",
                                     "released": {"at": "2026-12-07T12:00:00Z", "snapshot": "20261207T120000Z",
                                                  "note": "通し"}})
        self.assertIn("手放した", self.puts()[-1][self.puts()[-1].index("-f") + 1])
        code, out = self.main("status")
        self.assertEqual(code, 4, out)
        self.assertIn(f"この環境 {me} が印を手放した（世代 2、2026-12-07T12:00:00Z、写し 20261207T120000Z）", out)
        n = len(self.puts())
        code, out = self.main("release", "--snapshot", "20261207T120000Z")      # 流し直し：替えない
        self.assertEqual((code, len(self.puts())), (0, n), out)
        self.assertIn("既に手放した", out)
        code, out = self.main("release", "--snapshot", "20261207T130000Z")      # 違う写し：取り消してから
        self.assertEqual((code, len(self.puts())), (1, n), out)
        self.assertIn("先に release --cancel", out)
        code, out = self.main("claim", "--from", me, "--old-stopped")           # 自分の手放した印を claim で戻さない
        self.assertEqual((code, len(self.puts())), (1, n), out)
        self.assertIn("release --cancel", out)
        os.makedirs(os.path.join(self.work, "session-g"))
        tm = role.Tmux(lambda *a, **k: subprocess.CompletedProcess([], 1, "", ""), "/nonexistent/sock")
        with self.assertRaises(role.Stop) as cm:
            role.start(self.work, "g", None, True, "/bin/true", tm, [], io.StringIO(), lambda: NOW, self.run_)
        self.assertIn("手放した", str(cm.exception))
        self.assertFalse(os.path.exists(os.path.join(self.work, ".arh-roles", "g.json")))
        code, out = self.main("release", "--cancel")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.mark, {"env": me, "gen": 2, "since": "2026-12-07T10:00:00Z", "note": ""})
        self.assertEqual(self.main("status")[0], 0)
        n = len(self.puts())
        self.assertIn("手放していない", self.main("release", "--cancel")[1])
        self.assertEqual(len(self.puts()), n)

    def test_next_env_claims_after_release(self):
        """次の環境が取る：after_release を残し、世代は 1 増える。手放した前の環境は別の環境として止まる。"""
        me = self.mine()
        self.main("release", "--snapshot", "20261207T120000Z")
        old = me
        os.remove(os.path.join(self.work, ".arh-env"))                          # 同じ置き先の印を、別の環境として読む
        self.main("init")
        new = self.name()
        self.assertEqual(self.main("status")[0], 2)
        self.assertIn(f"別の環境 {old} が印を手放した", self.main("status")[1])
        code, out = self.main("claim", "--from", old, "--old-stopped")
        self.assertEqual(code, 0, out)
        self.assertEqual((self.mark["env"], self.mark["gen"]), (new, 3))
        self.assertEqual(self.mark["after_release"]["snapshot"], "20261207T120000Z")
        self.assertNotIn("released", self.mark)
        self.assertIn("前の環境が手放した後", out)
        self.assertEqual(self.main("status")[0], 0)

    def test_release_refusals(self):
        code, out = self.main("release", "--snapshot", "20261207T120000Z")
        self.assertEqual(code, 1)
        self.assertIn("先に init", out)
        self.main("init")
        me = self.name()
        for args, word in ((["release"], None), (["release", "--snapshot", "x", "--cancel"], None)):
            with self.assertRaises(SystemExit):                                 # どちらか 1 つが要る・両方は不可
                self.main(*args)
        code, out = self.main("release", "--snapshot", "2026-12-07")
        self.assertIn("写しの名", out)
        self.assertEqual(self.main("release", "--snapshot", "20261207T120000Z")[1].count("印が無い"), 1)
        self.mark, self.sha = {"env": "env-0000abcd", "gen": 1, "since": "2026-12-07T09:00:00Z"}, "s9"
        for args in (["release", "--snapshot", "20261207T120000Z"], ["release", "--cancel"]):
            code, out = self.main(*args)
            self.assertEqual(code, 1, args)
            self.assertIn("印がこの環境", out)
        self.mark = {"env": me, "gen": 1, "since": "x", "released": {"at": "x", "snapshot": "bad"}}
        code, out = self.main("status")
        self.assertEqual(code, 1)
        self.assertIn("手放しの形が違う", out)
        self.mark = {"env": me, "gen": 1, "since": "x"}
        self.vis = [{"private": False, "visibility": "public"}]
        self.assertIn("非公開でない", self.main("release", "--snapshot", "20261207T120000Z")[1])
        self.assertEqual(self.puts(), [])

    def test_release_refused_while_roles_run_here(self):
        """手放す前に、このホストで役割が動いていない事を見る（橋・生きた印・窓・作業の場所が合う claude）。"""
        me = self.mine()
        place = os.path.join(self.work, "session-c")
        os.makedirs(place)
        self.see(401, ["claude", "rc"], self.work)
        code, out = self.main("release", "--snapshot", "20261207T120000Z")
        self.assertEqual(code, 1, out)
        self.assertIn("橋（番号 401）", out)
        shutil.rmtree(os.path.join(self.proc, "401"))
        self.see(402, ["/opt/fake-place/claude/versions/9.9.9", "x"], place)
        self.assertIn("作業の場所が合う claude c", self.main("release", "--snapshot", "20261207T120000Z")[1])
        shutil.rmtree(os.path.join(self.proc, "402"))
        self.see(403, ["/opt/fake-place/claude/versions/9.9.9", "--print", "x"], self.work)   # 橋の子の形（E の #211）
        code, out = self.main("release", "--snapshot", "20261207T120000Z")
        self.assertEqual(code, 1, out)
        self.assertIn("そのほかの claude の処理（番号 403。橋の子を含む", out)
        shutil.rmtree(os.path.join(self.proc, "403"))
        self.windows = "role-d 403\n"
        self.assertIn("窓 role-d", self.main("release", "--snapshot", "20261207T120000Z")[1])
        self.windows = ""
        os.makedirs(os.path.join(self.work, ".arh-roles"), mode=0o700)
        with open(os.path.join(self.work, ".arh-roles", "e.json"), "w") as f:
            json.dump({"pid": os.getpid(), "starttime": role.start_time(os.getpid())}, f)
        os.chmod(os.path.join(self.work, ".arh-roles", "e.json"), 0o600)
        self.assertIn("印の生きた役割 e", self.main("release", "--snapshot", "20261207T120000Z")[1])
        os.remove(os.path.join(self.work, ".arh-roles", "e.json"))
        self.assertEqual(self.puts(), [])
        self.assertEqual(self.main("release", "--snapshot", "20261207T120000Z")[0], 0)
        self.assertEqual(self.mark["env"], me)


if __name__ == "__main__":
    unittest.main()
