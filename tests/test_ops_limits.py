"""今の体制の正本の、配分・独立の文（#353）。値や文を替える時は、元の番号を確かめてこの試験も替える。"""
import importlib.util
import os
import shutil
import tempfile
import tomllib
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
PROFILE = os.path.join(HERE, "..", "profiles", "basilisk-cupy")
_spec = importlib.util.spec_from_file_location("role_start_limits", os.path.join(HERE, "..", "tools", "ops", "role_start.py"))
RS = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(RS)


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
        self.assertEqual(set(p), {"start", "resume", "handover", "review", "delegate", "lab"})
        for key in p:
            self.assertTrue(p[key].strip(), key)


class EmptyStartTests(unittest.TestCase):
    def test_empty_start_prompt_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            project = os.path.join(d, "project.toml")
            shutil.copyfile(os.path.join(PROFILE, "project.toml"), project)
            a = types.SimpleNamespace(claude="/test/claude", tmux="/test/tmux", place=d)
            for text, ok in (("起こす", True), (" ", False)):
                with open(os.path.join(d, "engines.toml"), "w", encoding="utf-8") as f:
                    f.write(f'[prompts]\nstart = "{text}"\n')
                with mock.patch.object(RS, "PROJECT", project):
                    if ok:
                        RS.command(a, "K", "fixture")
                    else:
                        with self.assertRaisesRegex(RS.Refuse, "空"):
                            RS.command(a, "K", "fixture")


if __name__ == "__main__":
    unittest.main()
