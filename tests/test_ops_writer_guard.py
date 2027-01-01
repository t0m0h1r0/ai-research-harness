import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_ops_envmark as fixture
from writer_guard import Writer, Denied, Operations
from unittest.mock import Mock


class GuardTests(unittest.TestCase):
    def test_both(self):
        for engine in ("claude", "codex"):
            with self.subTest(engine=engine):
                f = fixture.EnvmarkTests()
                f.setUp()
                self.addCleanup(f.doCleanups)
                self.assertEqual(f.main("init")[0], 0)
                self.assertEqual(f.main("claim","--from","none","--old-stopped")[0], 0)
                binding = Path(f.work)/".arh-engine"
                binding.write_text(json.dumps(dict(engine=engine, env=f.name(), generation=1)))
                writer = Writer(f.work, engine, f.run_)
                with self.assertRaises(Denied):
                    Writer(f.work, "claude" if engine == "codex" else "codex", f.run_)
                proc = Path(f.proc)/"555"
                proc.mkdir()
                (proc/"cwd").symlink_to(f.work)
                (proc/"cmdline").write_bytes(engine.encode()+b"\0")
                release = lambda: f.main("release","--snapshot","20261207T120000Z")[0]
                self.assertEqual(release(), 1)
                (proc/"cmdline").unlink()
                self.assertEqual(writer.apply("post", release), 1)
                with self.assertRaises(Denied):
                    writer.apply("ledger",self.fail,actor="P")
                sink = Mock()
                ops = Operations(writer,"N",sink,sink)
                ops.reserve("job")
                sink.reserve.assert_called_once_with("job")
                sink.reset_mock()
                f.mark["gen"] += 1
                for call in (lambda:ops.push(f.work,"lab"),lambda:ops.post("fixture/lab",1,"text"),
                             lambda:ops.reserve("job")):
                    with self.assertRaises(Denied):
                        call()
                self.assertEqual(sink.call_count,1)
                self.assertEqual(sink.call_args.args[0][:2],["git","check-ref-format"])
                sink.reserve.assert_not_called()
                for action in ("push","post","ledger","answer","send","start"):
                    with self.assertRaises(Denied):
                        writer.apply(action,self.fail,actor="N")
                with self.assertRaises(Denied):
                    Writer(f.work,engine,f.run_)
                self.assertEqual(release(), 0)

    def test_matrix(self):
        import writer_guard as g
        f=fixture.EnvmarkTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.assertEqual(f.main("init")[0],0)
        root=Path(f.work)
        env=f.name()
        for local in ("binding","env","missing"):
            if local=="binding":
                (root/".arh-engine").write_text(json.dumps(dict(engine="claude",env=env,generation=1)))
            elif local=="env":
                (root/".arh-engine").unlink()
            else:
                (root/".arh-env").unlink()
            for state in ("none","this","other","released","error"):
                with self.subTest(local=local,state=state):
                    f.get_rc=1 if state=="error" else None
                    f.mark=None if state=="none" else dict(env="env-ffffffff" if state=="other" else env,gen=1)
                    if state=="released":
                        f.mark["released"]=dict(at="now",snapshot="20261207T120000Z")
                    allowed=(state=="none" and local!="binding") or (state=="this" and local!="missing")
                    if allowed:
                        g.check_claude(root,f.run_,f.proc)
                    else:
                        with self.assertRaises((g.Denied,g.role.Stop)):
                            g.check_claude(root,f.run_,f.proc)

    def test_codex_scope(self):
        import writer_guard as g
        f=fixture.EnvmarkTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        f.main("init")
        f.main("claim","--from","none","--old-stopped")
        proc=Path(f.proc)/"123"
        proc.mkdir()
        (proc/"cmdline").write_bytes(b"node\0/opt/bin/codex\0")
        (proc/"cwd").symlink_to(f.work)
        g.check_claude(f.work,f.run_,f.proc)
        binding=Path(f.work)/".arh-engine"
        binding.write_text(json.dumps(dict(engine="claude",env=f.name(),generation=1)))
        with self.assertRaises(g.Denied):
            g.check_claude(f.work,f.run_,f.proc)
        self.assertEqual(f.main("release","--snapshot","20261207T120000Z")[0],1)
        binding.unlink()
        self.assertEqual(f.main("release","--snapshot","20261207T120000Z")[0],0)
