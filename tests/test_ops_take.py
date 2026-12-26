"""#272 の順 2：`waits.py take`・`done`（tools/ops/work.py の take・done・post）の試験。

偽の gh の形は gh api の実物の鍵（読み：test_ops_next.py と同じ。書き：POST の答えのコメントの id・body・created_at）。
二重の取得は、偽の gh の POST の時に、別の取得の行を先か後に差し込んで再生する。
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import old_team  # noqa: E402,F401  前の役の文字の試験
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tools", "ops"))
sys.path.insert(0, ROOT)
import waits as WT  # noqa: E402
from arh import leakcheck as LK  # noqa: E402

R = "ccd-two-phase"
ID1 = f"{R}#482/100.1"
ID2 = f"{R}#482/100.2"


def cm(i, who, body, at="2026-12-20T05:00:00Z", assoc="OWNER"):
    return {"id": i, "body": f"【{who}】\n{body}", "created_at": at, "updated_at": at, "author_association": assoc}


class TakeDoneTests(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="arh-take-test-")
        self.addCleanup(shutil.rmtree, self.work, True)
        self.local = os.path.join(self.work, "leak-local.toml")
        with open(self.local, "w") as f:
            f.write('forbidden = ["zz-not-in-any-body-zz"]\n')
        self.open = {R: [{"number": 482, "title": "x", "labels": [{"name": "owner:d"}]}], "ai-research-harness": []}
        self.comments = {f"{R}#482": [cm(100, "B 総監督", f"[作業] d 主 READY G4\n[作業] d 次 READY G4 requires={ID1}")]}
        self.posts = []
        self.next_id = 200
        self.on_post = None               # 書きの時に差し込む行（二重の取得の再生）
        self.fail_post = False
        self.fail_read_after_post = False

    def run_(self, argv, **kw):
        self.assertEqual(argv[:2], ["gh", "api"])
        if "-X" in argv:
            self.assertEqual(argv[2:4], ["-X", "POST"])
            path, body = argv[4], argv[6]
            self.assertTrue(body.startswith("body="))
            if self.fail_post:
                return subprocess.CompletedProcess(argv, 1, "", "HTTP 502")
            if self.on_post:
                self.on_post()
            self.next_id += 1
            parts = path.split("/")
            c = cm(self.next_id, "x", "", at=f"2026-12-20T06:{self.next_id - 200:02d}:00Z")
            c["body"] = body[len("body="):]
            self.comments.setdefault(f"{parts[2]}#{parts[4]}", []).append(c)
            self.posts.append(c)
            return subprocess.CompletedProcess(argv, 0, json.dumps(c), "")
        path = argv[-1]
        if self.fail_read_after_post and self.posts:
            return subprocess.CompletedProcess(argv, 1, "", "HTTP 502")
        if "/issues?state=open" in path:
            return subprocess.CompletedProcess(argv, 0, json.dumps(self.open[path.split("/")[2]]), "")
        parts = path.split("?")[0].split("/")
        return subprocess.CompletedProcess(argv, 0, json.dumps(self.comments.get(f"{parts[2]}#{parts[4]}", [])), "")

    def main(self, *args, local=True):
        out = io.StringIO()
        extra = ["--leak-local", self.local] if local else []
        code = WT.main(["--work", self.work, *args, *extra], run=self.run_, out=out, env={}, home=self.work)
        return code, out.getvalue()

    def state(self, wid, role="d"):
        out = io.StringIO()
        WT.main(["--work", self.work, "next", role, "--json"], run=self.run_, out=out, env={}, home=self.work)
        p = json.loads(out.getvalue())
        return [x["id"] for x in p["ready"]], p["counts"]

    def test_take_top_ready_then_done_frees_the_dependent(self):
        code, out = self.main("take", "d")
        self.assertEqual(code, 0, out)
        self.assertIn(f"== 取った：{ID1}（コメント 201）", out)
        self.assertEqual(self.posts[0]["body"], f"【D】作業を取る（waits.py take）\n[作業] id={ID1} RUNNING by=d")
        ready, counts = self.state(ID1)
        self.assertEqual((ready, counts["RUNNING"], counts["依存待ち"]), ([], 1, 1))
        code, out = self.main("done", "d", ID1)
        self.assertEqual(code, 0, out)
        self.assertIn(f"== 済み：{ID1}（コメント 202）。次の READY：{ID2}", out)
        self.assertEqual(self.posts[1]["body"], f"【D】作業を済み（waits.py done）\n[作業] id={ID1} DONE by=d")
        self.assertEqual(self.state(ID1)[0], [ID2])

    def test_take_explicit_id_and_refusals_write_nothing(self):
        code, out = self.main("take", "d", ID2)                                   # 依存待ち
        self.assertEqual(code, 2)
        self.assertIn("READY の作業でない（READY・依存待ち）", out)
        code, out = self.main("take", "c", ID1)                                   # ほかの役割の作業
        self.assertEqual(code, 2)
        self.assertIn("無い", out)
        code, out = self.main("take", "d", "x#1/2.3")                             # id の形
        self.assertEqual(code, 2)
        self.comments[f"{R}#482"].append(cm(150, "D 設計", f"[作業] id={ID1} WAITING", at="2026-12-20T05:10:00Z"))
        code, out = self.main("take", "d")                                        # READY が無い
        self.assertEqual((code, "READY の作業が無い" in out), (2, True))
        self.assertEqual(self.posts, [])

    def test_double_take_first_writer_wins(self):
        """先に別の取得が書かれていれば、自分の行は無効で、取らない（次の READY を出す）。"""
        self.comments[f"{R}#482"][0] = cm(100, "B 総監督", "[作業] d 主 READY G4\n[作業] d 次 READY G4")
        self.on_post = lambda: self.comments[f"{R}#482"].append(
            cm(199, "B 総監督", f"[作業] id={ID1} RUNNING by=b", at="2026-12-20T05:59:00Z"))
        code, out = self.main("take", "d")
        self.assertEqual(code, 2, out)
        self.assertIn(f"先に取られた：{ID1}（先の取得 199。自分の行 201 は無効の行）。次の READY：{ID2}", out)
        code, out = self.main("next", "d", "--json", local=False)
        self.assertIn("既に RUNNING（先の取得 199 が在る）", out)

    def test_double_take_later_writer_loses(self):
        """自分が先なら取る（後から書いた別の取得は無効の行）。"""
        code, out = self.main("take", "d")
        self.assertEqual(code, 0, out)
        self.comments[f"{R}#482"].append(cm(299, "B 総監督", f"[作業] id={ID1} RUNNING by=b", at="2026-12-20T07:00:00Z"))
        code, out = self.main("next", "d", "--json", local=False)
        self.assertIn("既に RUNNING（先の取得 201 が在る）", out)

    def test_running_again_after_computing_is_valid(self):
        self.comments[f"{R}#482"] += [cm(150, "D 設計", f"[作業] id={ID1} RUNNING", at="2026-12-20T05:10:00Z"),
                                      cm(151, "D 設計", f"[作業] id={ID1} COMPUTING", at="2026-12-20T05:11:00Z"),
                                      cm(152, "D 設計", f"[作業] id={ID1} RUNNING", at="2026-12-20T05:12:00Z")]
        out = io.StringIO()
        WT.main(["--work", self.work, "next", "d", "--json"], run=self.run_, out=out, env={}, home=self.work)
        p = json.loads(out.getvalue())
        self.assertEqual((p["counts"]["RUNNING"], p["bad"]), (1, []))

    def test_done_refusals(self):
        self.comments[f"{R}#482"].append(cm(150, "B 総監督", "[作業] d 予備 FROZEN G4", at="2026-12-20T05:10:00Z"))
        for wid, why in ((f"{R}#482/150.1", "FROZEN"), (f"{R}#482/999.1", "読んだ所に無い")):
            with self.subTest(wid=wid):
                code, out = self.main("done", "d", wid)
                self.assertEqual(code, 2)
                self.assertIn(why, out)
        self.main("take", "d")
        self.main("done", "d", ID1)
        code, out = self.main("done", "d", ID1)                                   # 二度目
        self.assertEqual((code, "DONE：DONE を書かない" in out), (2, True))
        code, out = self.main("done", "c", ID2)                                   # ほかの役割
        self.assertEqual(code, 2)
        self.assertEqual(len(self.posts), 2)

    def test_done_not_read_back_when_frozen_in_between(self):
        """書く間に B が凍結した：D の DONE は無効の行（凍結の解除の決まり）で、DONE と読めない（終了 2）。"""
        self.main("take", "d")
        self.on_post = lambda: self.comments[f"{R}#482"].append(
            cm(250, "B 総監督", f"[作業] id={ID1} FROZEN", at="2026-12-20T06:01:30Z"))
        code, out = self.main("done", "d", ID1)
        self.assertEqual(code, 2, out)
        self.assertIn("読み直して DONE と読めない", out)

    def test_leak_check_gates_the_write(self):
        with mock.patch.object(LK, "DEFAULT_LOCAL", os.path.join(self.work, "no-such-default.toml")):
            code, out = self.main("take", "d", local=False)                       # 既定の場所に無い・指定も無い
        self.assertEqual(code, 2)
        self.assertIn("漏えいの検査のローカルの設定が無い", out)
        for content, why in (('forbidden = ["ccd-two-phase"]\n', "漏えいの検査に当たった"),
                             ('unknown = 1\n', "漏えいの検査ができない")):
            with self.subTest(why=why):
                with open(self.local, "w") as f:
                    f.write(content)
                code, out = self.main("take", "d")
                self.assertEqual(code, 2)
                self.assertIn(why, out)
        out = io.StringIO()
        code = WT.main(["--work", self.work, "take", "d", "--leak-local", os.path.join(self.work, "none.toml")], run=self.run_,
                       out=out, env={}, home=self.work)
        self.assertEqual((code, "漏えいの検査のローカルの設定が無い" in out.getvalue()), (2, True))
        self.assertEqual(self.posts, [])

    def test_write_or_reread_failure_is_not_taken(self):
        self.fail_post = True
        code, out = self.main("take", "d")
        self.assertEqual(code, 1)
        self.assertIn("書けない", out)
        self.fail_post = False
        self.fail_read_after_post = True
        code, out = self.main("take", "d")
        self.assertEqual(code, 1)
        self.assertIn("取ったとも済んだとも読まない", out)


if __name__ == "__main__":
    unittest.main()


FAKE_GH = r'''#!/usr/bin/env python3
import json, os, sys
st = os.environ["FAKE_STATE"]
with open(st) as f:
    d = json.load(f)
a = sys.argv[1:]
if "-X" in a:
    body = a[a.index("-f") + 1][len("body="):]
    c = {"id": 201, "body": body, "created_at": "2026-12-20T06:00:00Z", "author_association": "OWNER"}
    d["comments"].append(c)
    d["posts"] += 1
    with open(st, "w") as f:
        json.dump(d, f)
    print(json.dumps(c))
elif "/issues?state=open" in a[-1]:
    print(json.dumps([{"number": 482, "labels": [{"name": "owner:d"}]}] if "ccd-two-phase" in a[-1] else []))
else:
    print(json.dumps(d["comments"] if "/issues/482/" in a[-1] else []))
'''


class LaunchFormTests(unittest.TestCase):
    """配る形（python3 -I で台本を直に）：arh の読み込み・漏えいの検査・書き・読み直しが通る。実の gh は PATH の後ろで、呼べば落ちる。"""

    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="arh-take-launch-")
        self.addCleanup(shutil.rmtree, self.d, True)
        os.mkdir(os.path.join(self.d, "bin"))
        gh = os.path.join(self.d, "bin", "gh")
        with open(gh, "w") as f:
            f.write(FAKE_GH)
        os.chmod(gh, 0o755)
        self.state = os.path.join(self.d, "state.json")
        with open(self.state, "w") as f:
            json.dump({"posts": 0, "comments": [cm(100, "B 総監督", "[作業] d 主 READY G4")]}, f)
        self.local = os.path.join(self.d, "leak-local.toml")

    def run_take(self, forbidden):
        with open(self.local, "w") as f:
            f.write(f'forbidden = ["{forbidden}"]\n')
        env = {"PATH": os.path.join(self.d, "bin") + ":/usr/bin:/bin", "FAKE_STATE": self.state, "HOME": self.d,
               "GH_CONFIG_DIR": os.path.join(self.d, "ghcfg")}
        p = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "tools", "ops", "waits.py"), "--work", self.d, "take", "d",
                            "--leak-local", self.local], capture_output=True, text=True, env=env, timeout=60, cwd=self.d)
        with open(self.state) as f:
            return p, json.load(f)["posts"]

    def test_launch_form_take_and_leak_refusal(self):
        p, posts = self.run_take("ccd-two-phase")
        self.assertEqual((p.returncode, posts), (2, 0), p.stdout + p.stderr)
        self.assertIn("漏えいの検査に当たった", p.stdout)
        p, posts = self.run_take("zz-not-in-any-body-zz")
        self.assertEqual((p.returncode, posts), (0, 1), p.stdout + p.stderr)
        self.assertIn(f"== 取った：{ID1}（コメント 201）", p.stdout)
