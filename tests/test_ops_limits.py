"""今の体制の正本の、配分・独立の文・合計の上限（#353）。値や文を替える時は、元の番号を確かめてこの試験も替える。"""
import os
import sys
import tomllib
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools", "ops"))
import plan as PL  # noqa: E402
import roles  # noqa: E402

PROFILE = os.path.join(HERE, "..", "profiles", "basilisk-cupy")


def load(name):
    with open(os.path.join(PROFILE, name), "rb") as f:
        return tomllib.load(f)


class AllocationTests(unittest.TestCase):
    def test_engine_allocation(self):
        e = load("engines.toml")
        self.assertEqual(e["classes"], {"standard": "sonnet", "advanced": "opus", "final": "fable"})
        self.assertEqual(e["codex"]["models"], {"standard": "gpt-6.2-sol", "advanced": "gpt-6.3-astra", "final": "gpt-6.3-astra"})
        self.assertEqual(e["codex"]["efforts"], {"standard": "medium", "advanced": "medium", "final": "xhigh"})
        self.assertEqual(e["codex"]["role_effort"], {"v": "high"})

    def test_independence_and_rehearsal_sentences(self):
        p = load("engines.toml")["prompts"]
        for key, sentence in (("review", "独立した答えを確定するまで結論を開かない。自分の成果を独立検証に数えない。"),
                              ("delegate", "再委任・外部投稿は禁止。"),
                              ("lab", "ツール、外部投稿、設定変更、本番操作、再委任を行わない。")):
            self.assertIn(sentence, p[key], key)
        for key in p:
            self.assertTrue(p[key].strip(), key)


class TotalTests(unittest.TestCase):
    def setUp(self):
        data = load("project.toml")
        self.team, self.cfg = roles.Team(data), data["plan"]

    def run_(self, helpers, *models):
        items = [dict(number=i, title="仕事", author_association="OWNER", labels=[{"name": "owner:t"}],
                      body=f"**依存**：無し\n**重さ**：軽\n**モデルと理由**：{m}\n**終わりの条件**：表が 1 枚\n**上限**：副 1 体・2 時間\n")
                 for i, m in enumerate(models, 1)]
        state = dict(now=0, items={PL.REPOS[0]: items, PL.REPOS[1]: []}, helpers=helpers, usage=None, ledger=None, machine=None)
        return PL.plan(state, self.team, self.cfg)

    def test_total_is_not_a_family(self):
        self.assertEqual(self.team.total, 1)
        self.assertEqual(set(self.team.caps), {"opus", "sonnet", "fable"})

    def test_one_helper_across_families(self):
        res = self.run_([], "Opus", "Sonnet")
        self.assertEqual(len(res["start"]), 1, res)
        self.assertIn("副の合計の空き（全役で 1 体まで）", res["held"][0][1])

    def test_a_running_helper_takes_the_only_slot(self):
        res = self.run_([{"model": "sonnet"}], "Opus")
        self.assertEqual(res["start"], [], res)


if __name__ == "__main__":
    unittest.main()
