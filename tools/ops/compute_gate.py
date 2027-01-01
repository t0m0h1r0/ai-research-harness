"""Isolated admission only. No subprocess launch, credentials or live scheduler."""
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from hooks import launch_guard
from session_gate import Refused


def admit(session, root, observe, writer, argv, fixture):
    """The controller owns fixture, API, paths, task approval and ledger."""
    if session.role!="N" or session.principal!="primary":
        raise Refused("only primary N")
    frozen=tuple(argv)
    def checked():
        path=Path(__file__).with_name("launch_approved.py")
        if launch_guard.tool_ok(str(path)):
            raise Refused("launcher changed")
        import launch_approved
        if Path(launch_approved.__file__).resolve()!=path.resolve():
            raise Refused("wrong launcher")
        a,cmd=launch_approved.parse(list(frozen))
        if fixture.approval(a["approval"])!=frozen:
            raise Refused("missing or mismatched primary approval")
        launch_approved.check(a,cmd,fixture.api,fixture.roots,fixture.pythons)
        session.check(root,observe(),writer)
        return fixture.reserve_once(a["job"],a["commit"],a["approval"])
    return session.invoke(root,observe,writer,"ledger",checked)
