"""No network, no process dispatch, no actual research material."""
import copy
import importlib.util
from pathlib import Path
import tomllib
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("independent", ROOT/"experiments/codex-lab/independent.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


def sample():
    sha, proof = "a"*40, "b"*40
    repo = "owner/repo"
    path = "design/checks/example.md"
    head = dict(full_name=repo)
    body = f"【V 検証】中 | 対象 {sha} | 成る\n独立：{path} {proof}"
    return dict(pr=dict(state="open", base=dict(ref="main", repo=head), labels=[],
                        head=dict(ref="codex/lab", sha=sha, repo=dict(head))),
                files=["tools/ops/example.py"],
                comments=[dict(body=body, id=1, created_at="t", updated_at="t", author_association="OWNER")],
                writer=dict(engine="codex", repo=repo, conversation="main", branch="codex/lab", commit=sha),
                reviewer=dict(engine="claude", repo=repo, conversation="v", comment=1, target=sha),
                evidence={"独立":dict(engine="claude", repo=repo, conversation="independent",
                                   path=path, commit=proof, target=sha, agent="v-1", branch="v/a",
                                   text="副：v-1\n枝：v/a\n先に見た物：無し\n")},
                comparisons={"v/a":{proof:"identical"}})


class Independence(unittest.TestCase):
    def setUp(self):
        with (ROOT/"profiles/basilisk-cupy/project.toml").open("rb") as f:
            team = gate.verdict._roles.Team(tomllib.load(f))
        desk = patch.object(gate.verdict, "DESK", gate.verdict.Desk(team))
        desk.start()
        self.addCleanup(desk.stop)

    def test_current_and_missing(self):
        gate.check(sample())
        for part in ("reviewer", "writer", "evidence", "comparisons"):
            data = sample()
            del data[part]
            with self.assertRaises((ValueError, KeyError)):
                gate.check(data)

    def test_reject_self_review(self):
        for role, field, value in (("reviewer","engine","codex"), ("reviewer","conversation","main"),
                                   ("reviewer","comment",2), ("writer","branch","codex/old"),
                                   ("独立","conversation","Main"), ("独立","conversation","v"),
                                   ("独立","engine","codex"), ("独立","branch","codex/lab"),
                                   ("独立","commit","a"*40), ("独立","target","d"*40)):
            with self.subTest(role=role,field=field):
                d = sample()
                (d if role!="独立" else d["evidence"])[role][field] = value
                with self.assertRaises(ValueError):
                    gate.check(d)

    def test_attribution_and_existing_gate(self):
        for who in ("Codex", "K 整備（Codex）", "V 検証（Codex）", "Claude", "C 監修"):
            d = sample()
            c = d["comments"][0]
            c["body"] = c["body"].replace("V 検証",who)
            with self.assertRaises(ValueError):
                gate.check(d)
        d = sample()
        d["pr"]["head"]["repo"]["full_name"]="other/repo"
        with self.assertRaises(ValueError):
            gate.check(d)
        d = sample()
        d["pr"]["labels"].append(dict(name="needs:V"))
        with self.assertRaises(ValueError):
            gate.check(d)

    def test_separate_helpers(self):
        d = sample()
        c = d["comments"][0]
        c["body"] = c["body"].replace("】中","】重・測り") + "\n一人目：design/checks/first.md "+"c"*40
        second = d["evidence"]["一人目"] = copy.deepcopy(d["evidence"]["独立"])
        second.update(conversation="first",branch="v/b",commit="c"*40,agent="v-2",
                      path="design/checks/first.md",text="副：v-2\n枝：v/b\n先に見た物：無し\n")
        d["comparisons"].update({"v/b":{"c"*40:"identical"},"c"*40:{"b"*40:"diverged"}})
        gate.check(d)
        for field in ("conversation","branch","commit"):
            changed=copy.deepcopy(d)
            changed["evidence"]["一人目"][field]=changed["evidence"]["独立"][field]
            with self.assertRaises(ValueError):
                gate.check(changed)

    def test_fields_and_positive_header(self):
        for key in ("labels","created_at","updated_at","files","item","header"):
            d=sample()
            if key=="labels":
                del d["pr"][key]
            elif key=="files":
                d[key]="file"
            elif key=="item":
                d["files"]=[1]
            elif key=="header":
                c=d["comments"][0]
                d["comments"].insert(0,dict(c,id=99,body=c["body"].replace("【V 検証】","【K 整備】")))
            else:
                del d["comments"][0][key]
            with self.subTest(key=key), self.assertRaises(ValueError):
                gate.check(d)
