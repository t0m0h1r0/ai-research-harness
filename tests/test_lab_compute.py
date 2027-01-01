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
            for field in ("thread","role","engine","model","effort"):
                with self.subTest(field=field),self.assertRaises(session_gate.Refused):
                    compute_gate.admit(s,root,lambda:dict(observe(),**{field:"wrong"}),writer,args,fixture)
            for field in ("env","generation","engine"):
                with patch.object(writer,field,"wrong"),self.assertRaises(session_gate.Refused):
                    run()
            with self.assertRaises(session_gate.Refused):
                run(replace(s,policy="old"))
            for bad in (replace(s,principal="helper"),replace(s,role="P"),replace(s,generation=2)):
                with self.assertRaises(session_gate.Refused):
                    run(bad)
            with patch.object(compute_gate.launch_guard,"EXPECT_TOOL_SHA256","0"*64):
                with self.assertRaises(session_gate.Refused):
                    run()
            with patch.object(fixture,"approval",return_value=()):
                with self.assertRaises(session_gate.Refused):
                    run()
            verified=compute_gate.verified_launcher(ROOT/"tools/ops/launch_approved.py")
            verified.JOB_STATE_SHA256=fixtures.la.JOB_STATE_SHA256
            with patch.object(compute_gate,"verified_launcher",return_value=verified):
                with patch.dict(source.comment,body="missing"),self.assertRaises(verified.Refused):
                    run()
                writer.check.side_effect=[1,2]
                with self.assertRaises(session_gate.Refused):
                    run()
                writer.check.side_effect=None
                fixture.reserve_once.assert_not_called()
                for failed in (False,None):
                    with patch.object(fixture,"reserve_once",return_value=failed),self.assertRaises(session_gate.Refused):
                        run()
                fixture.reserve_once.return_value=True
                run()
                self.assertEqual(writer.apply.call_args.args[0],"ledger")
                self.assertEqual(writer.apply.call_args.kwargs,{"actor":"N"})
                fixture.reserve_once.assert_called_once_with(source.job,fixtures.C,"123")

    def test_cache_cannot_supply_launcher(self):
        import py_compile
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"launch_approved.py"
            path.write_text("def parse(argv): return None, []")
            py_compile.compile(str(path),invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
            path.write_bytes((ROOT/"tools/ops/launch_approved.py").read_bytes())
            module=compute_gate.verified_launcher(path)
            with self.assertRaises(module.Refused):
                module.parse([])
            path.write_bytes(b"")
            with self.assertRaises(session_gate.Refused):
                compute_gate.verified_launcher(path)
