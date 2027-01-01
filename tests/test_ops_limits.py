"""今の体制の正本の、配分・独立の文（#353）。値や文を替える時は、元の番号を確かめてこの試験も替える。"""
import os
import tomllib
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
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


if __name__ == "__main__":
    unittest.main()
