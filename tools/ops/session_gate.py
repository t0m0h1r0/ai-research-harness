"""Trusted controller boundary for isolated, typed operations. No arbitrary command entry.

判じの部品（docs/engine-gate.md の ①）を、1 つずつの関数に置く。どれも、合わない・無い・読めない・思わぬ例外を Refused に替える。
"""
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
import hashlib
import json
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import engine_profile as profile
import engines
from writer_guard import ACTIONS


class Refused(RuntimeError):
    pass


@contextmanager
def refusing(part):
    """断りでない例外を、part と元の訳の字を残した断りに替える。"""
    try:
        yield
    except Refused:
        raise
    except Exception as e:                                       # noqa: BLE001
        raise Refused(f"{part}: {type(e).__name__}: {e}") from e


def stamp(out):
    return hashlib.sha256(json.dumps(out,sort_keys=True).encode()).hexdigest()


def revision(team):
    """決まりの版。原本だけでなく、生成の結果の全部（指示書も）から作る。"""
    return stamp(profile.views(team))


@refusing("invalid session")
def check_session(s):
    if s.engine not in engines.names():
        raise Refused("invalid session: unknown engine")
    if (s.principal!="primary" or not s.thread or not s.env or
            type(s.generation)!=int or s.generation<1):
        raise Refused("invalid session or disabled delegate")


@refusing("invalid policy")
def check_policy(s):
    """(役の行, 生成の結果)。"""
    team=profile.compile_team()
    out=profile.views(team)
    if stamp(out)!=s.policy or s.role not in team["roles"]:
        raise Refused("unknown role or changed policy")
    row=team["roles"][s.role]
    if not row["starts"][s.engine].strip():
        raise Refused("empty instruction")
    return row,out


@refusing("invalid deployment")
def check_deployment(root,out):
    # Expectations come from trusted sources, never trust a colocated checksum alone.
    root=Path(root)
    if not root.is_dir():
        raise Refused("missing deployment")
    profile.build(root,create=False,out=out)


@refusing("invalid session evidence")
def check_observed(s,observed,want):
    model,depth=want
    if (observed.get("thread"),observed.get("role"),observed.get("engine"),
            observed.get("model"),observed.get("effort")) != (
            s.thread,s.role,s.engine,model,depth):
        raise Refused("session evidence mismatch")


@refusing("writer not confirmed")
def check_writer(s,writer):
    """世代は、値と型の両方を照らす（真偽と小数は、値が同じでも止める）。"""
    if (writer.engine!=s.engine or writer.env!=s.env or
            type(writer.generation)!=int or writer.generation!=s.generation):
        raise Refused("stale session")
    mark=writer.check()
    if type(mark)!=int or mark!=s.generation:
        raise Refused("stale session")


def check_action(role,action):
    if action not in ACTIONS:
        raise Refused("unsupported operation")
    if action=="ledger" and role!="N":
        raise Refused("only primary N")


@dataclass(frozen=True)
class Session:
    role: str
    engine: str
    thread: str
    env: str
    generation: int
    policy: str
    principal: str = "primary"

    def check(self,root,observed,writer):
        check_session(self)
        row,out=check_policy(self)
        check_deployment(root,out)
        check_observed(self,observed,row.get(self.engine))
        check_writer(self,writer)
        return row

    def invoke(self,root,observe,writer,action,callback):
        check_action(self.role,action)
        begun=[]
        def guarded():
            with refusing("no session evidence"):
                observed=observe()
            self.check(root,observed,writer)
            begun.append(action)
            return callback()
        try:
            return writer.apply(action,guarded,actor=self.role)
        except Refused:
            raise
        except Exception as e:                                   # noqa: BLE001
            if not begun:
                raise Refused(f"writer refused: {type(e).__name__}: {e}") from e
            raise                                                # 操作が始まった後の失敗は、断りと書かない
