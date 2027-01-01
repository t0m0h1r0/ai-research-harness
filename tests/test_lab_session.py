from dataclasses import replace
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools/ops"))
import session_gate as gate


class SessionTests(unittest.TestCase):
    def setUp(self):
        from unittest.mock import patch
        import roles
        current=Path(__file__).resolve().parents[1]/"profiles/basilisk-cupy/project.toml"
        profile=patch.object(roles,"PROFILE",str(current))
        profile.start()
        self.addCleanup(profile.stop)
    def test_boundary(self):
        with tempfile.TemporaryDirectory() as path:
            root=Path(path)/"profile"
            gate.profile.build(root)
            team=gate.profile.compile_team()
            lines=(root/"codex/P/AGENTS.md").read_text().splitlines()
            self.assertTrue(any("変えない" in line and "CLAUDE.md" in line
                                and "AGENTS.md" in line for line in lines))
            for engine in ("claude","codex"):
                w=Mock(engine=engine,env="lab",generation=1)
                w.check.return_value=1
                w.apply.side_effect=lambda a,cb,actor:cb()
                for r,row in team["roles"].items():
                    session=gate.Session(r,engine,"one","lab",1,gate.revision(team))
                    model,effort=row[engine]
                    seen=dict(thread="one",engine=engine,role=r,model=model,effort=effort)
                    def check(s,action="send"):
                        return s.invoke(root,lambda:seen,w,action,lambda:"accepted")
                    self.assertEqual(check(session),"accepted")
                    if r=="N":
                        self.assertEqual(check(session,"ledger"),"accepted")
                    else:
                        with self.assertRaises(gate.Refused):
                            check(session,"ledger")
                    for bad in (dict(generation=2),dict(principal="helper"),dict(policy="old"),dict(thread="two")):
                        with self.assertRaises(gate.Refused):
                            check(replace(session,**bad))
                    for key in ("model","effort","engine","role","thread"):
                        old=seen.pop(key)
                        with self.assertRaises(gate.Refused):
                            check(session,"answer")
                        seen[key]=old
            (root/"codex/P/AGENTS.md").write_text("drift")
            with self.assertRaises(gate.Refused):
                check(session)
