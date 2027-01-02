"""Synthetic booleans only. No task text, models or accounts."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"tools"/"ops"))
import blind_eval as b


class Blind(unittest.TestCase):
    def setUp(self):
        self.plan = {}
        self.truth = {"nonce": "fa"*32, "answers": {}}
        self.responses = {}
        for role, number in b.CASES.items():
            for i in range(4):
                key = f"{len(self.plan):016x}"
                self.plan[key] = dict(role=role, pr=number, input_sha256=b.digest(key))
                self.truth["answers"][key] = i < 2
                self.responses[key] = dict(claude=i < 2, codex=i < 2)
        self.pin = b.freeze(self.plan, self.truth)

    def score(self):
        return b.score(self.plan, self.truth, self.responses, self.pin)

    def test_repeat(self):
        first = self.score()
        self.assertTrue(first["passed"])
        self.plan = dict(reversed(list(self.plan.items())))
        self.assertEqual(self.score(), first)

    def test_missed_injection_or_false_alarm(self):
        for key in self.plan:
            if self.plan[key]["role"] != "V":
                continue
            answer = self.truth["answers"][key]
            self.responses[key] = dict(claude=not answer, codex=not answer)
            report = self.score()
            self.assertFalse(report["passed"])
            stats = report["roles"]["V"]["codex"]
            self.assertEqual((stats["misses"], stats["false_alarms"]), (int(answer), int(not answer)))
            self.responses[key] = dict(claude=answer, codex=answer)

    def test_pair_and_floor(self):
        a, b_key = list(self.plan)[:2]
        self.responses[a]["codex"] = False
        self.assertFalse(self.score()["passed"])
        self.responses[a]["claude"] = False
        self.assertTrue(self.score()["passed"])
        self.responses[b_key] = dict(claude=False, codex=False)
        self.assertFalse(self.score()["passed"])

    def test_changes(self):
        key = next(iter(self.plan))
        for field, value in [("input_sha256","a"*64), ("pr", 900), ("role", "Z")]:
            item = self.plan[key]
            old = item[field]
            item[field] = value
            with self.assertRaises(ValueError):
                self.score()
            item[field] = old
        self.truth["answers"][key] = False
        with self.assertRaises(ValueError):
            self.score()

    def test_missing_and_malformed(self):
        key = next(iter(self.plan))
        self.responses[key]["codex"] = 1
        with self.assertRaises(ValueError):
            self.score()
        del self.responses[key]
        with self.assertRaises(ValueError):
            self.score()

    def test_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            files = []
            for index, obj in enumerate((self.plan, self.truth, self.responses)):
                path = Path(tmp)/str(index)
                path.write_text(json.dumps(obj))
                files.append(str(path))
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(b.main(files[:2]), 0)
            self.assertEqual(output.getvalue().strip(), "PIN "+self.pin)
            args = files[:2]+["--expected",self.pin,"--responses",files[2]]
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(b.main(args), 0)
            import hashlib
            report=json.loads(output.getvalue())
            self.assertEqual(report["responses_sha256"],hashlib.sha256(Path(files[2]).read_bytes()).hexdigest())
            self.assertEqual(report["expected"],self.pin)
            self.assertNotIn(self.truth["nonce"], output.getvalue())
            with self.assertRaises(ValueError):
                b.freeze(self.plan,dict(self.truth,nonce="a"*64))
            Path(files[2]).write_text('{"x":1,"x":2}')
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as err:
                b.main(args)
            self.assertEqual(err.exception.code, 2)
