"""Isolated admission only. No subprocess launch, credentials or live scheduler."""
from pathlib import Path
import sys
import hashlib
import types

sys.path.insert(0,str(Path(__file__).resolve().parent))
from hooks import launch_guard
from session_gate import Refused


def verified_launcher(path):
    if path.is_symlink() or not path.is_file():
        raise Refused("invalid launcher")
    source=path.read_bytes()
    if hashlib.sha256(source).hexdigest()!=launch_guard.EXPECT_TOOL_SHA256:
        raise Refused("launcher changed")
    launcher=types.ModuleType("verified_launcher")
    launcher.__file__=str(path)
    exec(compile(source,str(path),"exec",dont_inherit=True),vars(launcher))
    return launcher


def admit(session, root, observe, writer, argv, fixture):
    """The controller owns fixture, API, paths, task approval and ledger."""
    if session.role!="N" or session.principal!="primary":
        raise Refused("only primary N")
    frozen=tuple(argv)
    def checked():
        path=Path(__file__).with_name("launch_approved.py")
        launch_approved=verified_launcher(path)
        a,cmd=launch_approved.parse(list(frozen))
        if fixture.approval(a["approval"])!=frozen:
            raise Refused("missing or mismatched primary approval")
        launch_approved.check(a,cmd,fixture.api,fixture.roots,fixture.pythons)
        session.check(root,observe(),writer)
        result=fixture.reserve_once(a["job"],a["commit"],a["approval"])
        if result is None or result is False:
            raise Refused("reservation refused")
        return result
    return session.invoke(root,observe,writer,"ledger",checked)
