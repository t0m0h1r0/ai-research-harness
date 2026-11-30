"""数える PR の構成（#67 の T2、PR #79 の C・E の判定）の試験。GitHub は偽物だけ（本物の subprocess.run は網）。"""

import contextlib
import io
import itertools
import json
import math
import os
import subprocess
import tempfile
import unittest
from unittest import mock

from arh import prmix as pm
from arh import __main__ as cli


def _no_run(*a, **k):
    raise AssertionError("本物の subprocess.run が呼ばれた")


_net = mock.patch.object(pm.subprocess, "run", _no_run)


def setUpModule():
    _net.start()


def tearDownModule():
    _net.stop()


def pr(n, lines, paths):
    return {"number": n, "additions": lines, "deletions": 0, "files": [{"path": p} for p in paths]}


class Fake:
    def __init__(self, rows, rc=0, exc=None, raw=None):
        self.rows, self.rc, self.exc, self.raw, self.argv = rows, rc, exc, raw, None

    def __call__(self, argv, capture_output, text, timeout):
        self.argv = argv
        if self.exc:
            raise self.exc
        return subprocess.CompletedProcess(argv, self.rc, self.raw if self.raw is not None else json.dumps(self.rows), "")


class FetchTests(unittest.TestCase):
    def test_limit_is_explicit_and_reaching_it_is_an_error(self):
        f = Fake([pr(1, 10, ["a.py"])])
        out = pm.fetch("o/r", "2026-11-28", "2026-11-29", run=f)
        self.assertEqual(f.argv[f.argv.index("--limit") + 1], str(pm.LIMIT))     # 既定の 30 件で切れない
        self.assertEqual(f.argv[f.argv.index("--search") + 1], "merged:2026-11-28..2026-11-29")
        self.assertNotIn("title", f.argv[-1])
        self.assertNotIn("body", f.argv[-1])
        self.assertEqual(out, [{"repo": "o/r", "number": 1, "lines": 10, "paths": ["a.py"]}])
        with mock.patch.object(pm, "LIMIT", 3):
            pm.fetch("o/r", "2026-11-28", "2026-11-29", run=Fake([pr(i, 1, ["a"]) for i in range(2)]))
            with self.assertRaises(pm.MixError) as cm:                           # 上限に達した：切れたかもしれない
                pm.fetch("o/r", "2026-11-28", "2026-11-29", run=Fake([pr(i, 1, ["a"]) for i in range(3)]))
            self.assertIn("期間を分けて", str(cm.exception))

    def test_read_errors(self):
        for f in (Fake([], rc=1), Fake([], exc=subprocess.TimeoutExpired(["gh"], 1)), Fake([], exc=OSError()),
                  Fake([], raw="{bad"), Fake([], raw=json.dumps([{"number": 1}]))):
            with self.subTest(f=f), self.assertRaises(pm.MixError):
                pm.fetch("o/r", "2026-11-28", "2026-11-29", run=f)
        for slug, a, b in (("bad", "2026-11-28", "2026-11-29"), ("o/r", "11-28", "2026-11-29")):
            with self.assertRaises(pm.MixError):
                pm.fetch(slug, a, b, run=Fake([]))

    def test_default_run_is_the_net(self):
        with self.assertRaises(AssertionError):
            pm.fetch("o/r", "2026-11-28", "2026-11-29")


class SummaryTests(unittest.TestCase):
    def test_counts_docs_unknown_and_exclusion(self):
        prs = [{"repo": "o/r", "number": 1, "lines": 10, "paths": ["docs/a.md"]},
               {"repo": "o/r", "number": 2, "lines": 30, "paths": ["README.md", "x/y.md"]},
               {"repo": "o/r", "number": 3, "lines": 50, "paths": ["docs/a.md", "arh/x.py"]},
               {"repo": "o/r", "number": 4, "lines": 70, "paths": ["docs/f%d.md" % i for i in range(100)]},  # 100 件：切れうる
               {"repo": "o/r", "number": 5, "lines": 90, "paths": []},
               {"repo": "o/h", "number": 5, "lines": 999, "paths": ["docs/z.md"]}]
        s = pm.summarize(prs, {"o/h#5"})
        self.assertEqual((s["count"], s["excluded"], s["doc"], s["kind_known"], s["kind_unknown"]), (5, 1, 2, 4, 1))
        self.assertEqual(s["doc_share"], 0.5)
        self.assertEqual(s["median_lines"], 50)
        self.assertEqual(pm.summarize([])["median_lines"], None)


def brute_greater(a, b, c, d):
    n1, n2, k = a + b, c + d, a + c
    tot = math.comb(n1 + n2, k)
    return sum(math.comb(n2, x) * math.comb(n1, k - x) for x in range(c, min(k, n2) + 1) if 0 <= k - x <= n1) / tot


def exact_less(x, y):
    """y が小さい向きの Mann-Whitney の正確な片側の p（全ての並べ替え）。"""
    allv, n1 = list(x) + list(y), len(x)
    obs = sum((a > b) + 0.5 * (a == b) for a in x for b in y)
    cnt = tot = 0
    idx = range(len(allv))
    for comb in itertools.combinations(idx, n1):
        xs = [allv[i] for i in comb]
        ys = [allv[i] for i in idx if i not in comb]
        val = sum((a > b) + 0.5 * (a == b) for a in xs for b in ys)
        tot += 1
        cnt += val >= obs
    return cnt / tot


class TestStatTests(unittest.TestCase):
    def test_fisher_matches_brute_force_and_direction(self):
        for a, b, c, d in ((5, 5, 9, 1), (2, 8, 3, 7), (0, 10, 10, 0), (4, 4, 4, 4), (7, 1, 1, 7)):
            self.assertAlmostEqual(pm.fisher_greater(a, b, c, d), brute_greater(a, b, c, d), places=12)
        self.assertLess(pm.fisher_greater(1, 9, 9, 1), 0.01)                    # 施策で文書が多い：小さい p
        self.assertGreater(pm.fisher_greater(9, 1, 1, 9), 0.99)                 # 逆の向き：大きい p

    def test_mann_whitney_direction_and_close_to_exact(self):
        self.assertLess(pm.mann_whitney_less([10, 20, 30, 40, 50], [1, 2, 3, 4, 5]), 0.02)
        self.assertGreater(pm.mann_whitney_less([1, 2, 3, 4, 5], [10, 20, 30, 40, 50]), 0.98)
        x, y = [5, 12, 30, 7, 40, 22, 9], [3, 8, 6, 15, 4, 2, 11]
        self.assertAlmostEqual(pm.mann_whitney_less(x, y), exact_less(x, y), delta=0.02)
        self.assertEqual(pm.mann_whitney_less([], [1]), 1.0)
        self.assertEqual(pm.mann_whitney_less([3, 3], [3, 3]), 1.0)             # 全て同順位

    def test_compare_downgrades_only_toward_lighter_work(self):
        def mk(doc, lines, since="2026-12-03", until="2026-12-05"):
            return {"doc": doc, "kind_known": len(lines), "count": len(lines), "lines": lines,
                    "repos": ["o/r", "o/h"], "since": since, "until": until}
        base = mk(10, list(range(100, 400, 10)), "2026-11-28", "2026-11-29")
        light = mk(10, list(range(10, 160, 5)))
        heavy = mk(10, list(range(500, 800, 10)))
        docs = mk(25, list(range(100, 400, 10)))
        self.assertFalse(pm.compare(base, mk(10, list(range(100, 400, 10))))["downgrade"])
        r = pm.compare(base, light)
        self.assertTrue(r["downgrade"])
        self.assertIn("行数が小さい", r["why"][0])
        self.assertFalse(pm.compare(base, heavy)["downgrade"])                  # 重い向きは効果を偽らない
        r = pm.compare(base, docs)
        self.assertTrue(r["downgrade"])
        self.assertIn("文書", r["why"][0])
        self.assertFalse(pm.compare(dict(docs, since="2026-11-20", until="2026-11-21"), dict(base, since="2026-11-28"))
                         ["downgrade"])

    def test_compare_refuses_inputs_it_cannot_compare(self):
        # 0 件・少ない件数・違うリポジトリ・重なる期間を黙って比べない（E の判定 PR #79 の Minor 1）
        def mk(n, repos=("o/r", "o/h"), since="2026-12-03", until="2026-12-05", doc=0):
            return {"doc": doc, "kind_known": n, "count": n, "lines": [100] * n, "repos": list(repos),
                    "since": since, "until": until}
        base = mk(30, since="2026-11-28", until="2026-11-29")
        self.assertFalse(pm.compare(base, mk(pm.MIN_COUNT))["downgrade"])           # 下限ちょうどは比べる
        for trial, word in ((mk(0), "少ない"), (mk(pm.MIN_COUNT - 1), "少ない"),
                            (mk(30, repos=("o/r",)), "リポジトリ"),
                            (mk(30, since="2026-11-29"), "重なる"), (mk(30, since="2026-11-20", until="2026-11-21"), "重なる")):
            with self.subTest(trial={k: trial[k] for k in ("count", "repos", "since")}), \
                    self.assertRaises(pm.MixError) as cm:
                pm.compare(base, trial)
            self.assertIn(word, str(cm.exception))
        with self.assertRaises(pm.MixError):
            pm.compare(mk(5, since="2026-11-28", until="2026-11-29"), mk(30))       # 基準の側も
        kinds = dict(mk(30), kind_known=3)                                           # 文書の別が分かる件数も見る
        with self.assertRaises(pm.MixError):
            pm.compare(base, kinds)


class CliTests(unittest.TestCase):
    def cli(self, run, *args):
        buf = io.StringIO()
        with mock.patch.object(pm.subprocess, "run", run), contextlib.redirect_stdout(buf), \
                contextlib.redirect_stderr(io.StringIO()):
            rc = cli.main(["pr-mix", *args])
        return rc, buf.getvalue()

    def test_count_and_compare(self):
        with tempfile.TemporaryDirectory() as d:
            rc, out = self.cli(Fake([pr(1, 100, ["a.py"]), pr(2, 200, ["docs/x.md"]), pr(3, 300, ["b.py"])]),
                               "count", "--repo", "o/r", "--repo", "o/h", "--since", "2026-11-28",
                               "--until", "2026-11-29", "--exclude", "o/h#3")
            self.assertEqual(rc, 0)
            o = json.loads(out)
            self.assertEqual((o["count"], o["excluded"], o["limit"]), (5, 1, pm.LIMIT))
            base = os.path.join(d, "b.json")
            with open(base, "w", encoding="utf-8") as f:
                f.write(out)
            self.assertEqual(self.cli(_no_run, "compare", base, base)[0], 1)         # 3 件・同じ期間：比べない
            bad = os.path.join(d, "x.json")
            with open(bad, "w", encoding="utf-8") as f:
                json.dump({"x": 1}, f)
            self.assertEqual(self.cli(_no_run, "compare", bad, base)[0], 2)               # 形が違う
        self.assertEqual(self.cli(Fake([], rc=1), "count", "--repo", "o/r", "--since", "2026-11-28",
                                  "--until", "2026-11-29")[0], 1)


if __name__ == "__main__":
    unittest.main()
