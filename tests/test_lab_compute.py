from dataclasses import replace
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"tools/ops"),str(ROOT/"tests")]
import compute_gate
import session_gate
import test_launch_approved as fixtures
import launch_approved


class Compute(unittest.TestCase):
    def test_admission(self):
        p=patch.object(session_gate.profile.roles,"PROFILE",str(ROOT/"profiles/basilisk-cupy/project.toml"))
        p.start()
        self.addCleanup(p.stop)
        source=fixtures.LaunchApproved()
        source.setUp()
        self.addCleanup(source.doCleanups)
        root=Path(source.root)/"shared"
        session_gate.profile.build(root)
        team=session_gate.profile.compile_team()
        fixture=Mock(roots=source.roots,pythons=source.pythons,api=source.api)
        args=source.base()
        fixture.approval.return_value=tuple(args)
        for engine in ("claude","codex"):
            writer=Mock(engine=engine,env="local",generation=1)
            writer.check.return_value=1
            writer.apply.side_effect=lambda op,fn,actor:fn()
            s=session_gate.Session("N",engine,"one","local",1,session_gate.revision(team))
            model,depth=team["roles"]["N"][engine]
            def observe():
                return dict(thread="one",role="N",engine=engine,model=model,effort=depth)
            def run(session=s):
                compute_gate.admit(session,root,observe,writer,args,fixture)
            fixture.reserve_once.reset_mock()
            for bad in (replace(s,principal="helper"),replace(s,role="P"),replace(s,generation=2)):
                with self.assertRaises(session_gate.Refused):
                    run(bad)
            with patch.object(compute_gate.launch_guard,"tool_ok",return_value="drift"):
                with self.assertRaises(session_gate.Refused):
                    run()
            with patch.object(fixture,"approval",return_value=()):
                with self.assertRaises(session_gate.Refused):
                    run()
            with patch.object(launch_approved,"JOB_STATE_SHA256",fixtures.la.JOB_STATE_SHA256):
                with patch.dict(source.comment,body="missing"),self.assertRaises(launch_approved.Refused):
                    run()
                fixture.reserve_once.assert_not_called()
                run()
                fixture.reserve_once.assert_called_once_with(source.job,fixtures.C,"123")
