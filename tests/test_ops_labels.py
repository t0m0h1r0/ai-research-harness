"""tools/ops/labels.py の試験。gh は偽物だけ（本物を呼べば落ちる）。"""
import io
import json
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import old_team  # noqa: E402,F401
import labels as LB  # noqa: E402

FIVE = os.path.join(HERE, "fixtures", "project_five.toml")
REPOS = ("t0m0h1r0/ccd-two-phase", "t0m0h1r0/ai-research-harness")


class LabelTests(unittest.TestCase):
    def setUp(self):
        self.labels = {r: {"owner:a": "旧", "owner:k": "手で書いた説明", "status:doing": ""} for r in REPOS}
        self.items = {r: [] for r in REPOS}
        self.sent, self.broken, self.lost = [], "", False

    def run_(self, argv, **kw):
        self.assertEqual(argv[:2], ["gh", "api"])
        path = argv[4] if argv[2] == "-X" else argv[-1]
        if self.broken and self.broken in path:
            return subprocess.CompletedProcess(argv, 1, "", "HTTP 500")
        repo = "/".join(path.split("/")[1:3])
        if argv[2] == "-X":
            self.assertEqual((argv[3], path), ("POST", f"repos/{repo}/labels"))       # 作る事だけ（替え・消しを呼ばない）
            d = dict(x.split("=", 1) for x in argv[6::2])
            self.sent.append((repo, d["name"]))
            if not self.lost:
                self.labels[repo][d["name"]] = d["description"]
            return subprocess.CompletedProcess(argv, 0, "{}", "")
        data = [{"name": k, "description": v} for k, v in self.labels[repo].items()] if "/labels" in path else self.items[repo]
        return subprocess.CompletedProcess(argv, 0, json.dumps(data), "")

    def main(self, *args):
        out = io.StringIO()
        return LB.main([*args, "--profile", FIVE], run=self.run_, out=out), out.getvalue()

    def test_plan_writes_nothing(self):
        code, out = self.main("make")
        self.assertEqual((code, self.sent), (0, []))
        self.assertIn("owner:v\t無い（作る：担当：V 検証）", out)
        self.assertIn("まだ無い物：22", out)

    def test_apply_makes_only_the_missing_ones(self):
        code, out = self.main("make", "--apply")
        self.assertEqual(code, 0, out)
        want = {f"{k}:{r}" for k in ("owner", "needs") for r in "ptnvk"} | {"wait:fable", "fix"}
        self.assertEqual(sorted(self.sent), sorted((r, n) for r in REPOS for n in want - {"owner:k"}))
        for r in REPOS:
            self.assertEqual((self.labels[r]["owner:a"], self.labels[r]["owner:k"]), ("旧", "手で書いた説明"))
        self.assertIn("説明が違う：手で書いた説明。替えない", out)
        self.sent.clear()
        self.assertEqual((self.main("make", "--apply")[0], self.sent), (0, []))

    def test_apply_reads_back(self):
        self.lost = True
        self.assertEqual(self.main("make", "--apply")[0], 1)
        self.broken = "/labels"
        self.assertEqual(self.main("make")[0], 2)

    def put(self, *rows):
        self.items[REPOS[0]] = [dict(number=n, labels=[{"name": x} for x in names], **({"pull_request": {}} if n > 100 else {})) for n, *names in rows]

    def test_check(self):
        self.put((1, "owner:p", "status:doing", "needs:v"), (2, "status:doing"), (3, "owner:k", "owner:t"), (4, "owner:f"), (5, "owner:n", "needs:e"),
                 (6, "owner:z"), (101,), (7, "owner:t", "needs-user", "needs-decision"))
        code, out = self.main("check")
        self.assertEqual(code, 1)
        got = dict(x.split("\t") for x in out.splitlines() if "\t" in x)
        r = REPOS[0]
        self.assertEqual(got, {f"{r}#2": "担当が無い", f"{r}#3": "担当が 2 つ（owner:k・owner:t）", f"{r}#4": "前の役のラベル（owner:f）",
                               f"{r}#5": "前の役のラベル（needs:e）", f"{r}#6": "どの役でもないラベル（owner:z）", f"{r}#101（PR）": "担当が無い"})
        self.assertIn("開いている 8 件のうち、直す物 6", out)

    def test_check_while_moving_and_clean(self):
        self.put((1, "owner:f"), (2, "owner:g"), (3, "owner:c"), (4, "owner:a", "needs:e"))
        self.assertEqual([x.split("#")[1][0] for x in self.main("check", "--moved", "k")[1].splitlines() if "\t" in x], ["1", "2"])
        self.assertEqual([x.split("#")[1][0] for x in self.main("check", "--moved", "k,v")[1].splitlines() if "\t" in x], ["1", "2", "3", "4"])
        self.assertEqual(self.main("check", "--moved", "")[0], 0)
        self.assertEqual(self.main("check", "--moved", "x")[0], 2)
        self.put((1, "owner:p"))
        self.assertEqual(self.main("check")[0], 0)
        self.broken = "/issues"
        self.assertEqual(self.main("check")[0], 2)                                    # 読めない時は「直す物 0」と言わない


if __name__ == "__main__":
    unittest.main()
