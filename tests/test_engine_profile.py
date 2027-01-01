"""Checks run without credentials, remote APIs or host configuration."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
BUILDER=ROOT/"tools/ops/engine_profile.py"
LAB=ROOT/"experiments/codex-lab/lab"


class Profile(unittest.TestCase):
    def test_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"shared"
            cmd=[sys.executable,"-IB",str(BUILDER),str(p)]
            self.assertEqual(subprocess.check_output(cmd),b"built\n")
            self.assertEqual(subprocess.check_output(cmd),b"unchanged\n")
            data=json.loads((p/"profile.json").read_bytes())
            self.assertEqual(set(data["roles"]),set("PTNVK"))
            self.assertEqual((p/"claude/CLAUDE.md").read_bytes(),(ROOT/"profiles/basilisk-cupy/CLAUDE.md").read_bytes())
            for r,row in data["roles"].items():
                self.assertEqual(row["starts"]["claude"].replace("CLAUDE.md","AGENTS.md"),row["starts"]["codex"])
                self.assertIn(row["title"],(p/"codex"/r/"AGENTS.md").read_text())
            self.assertFalse(list(p.rglob("HOST.md")))
            (p/"profile.json").write_text("drift")
            self.assertNotEqual(subprocess.run(cmd,capture_output=True).returncode,0)
            self.assertEqual((p/"profile.json").read_text(),"drift")

    def test_shared_cycle(self):
        subprocess.run([sys.executable,"-B","-m","unittest","-b","test_cycle","test_policy"],cwd=LAB,check=True)
