"""Trusted controller boundary for isolated, typed operations. No arbitrary command entry."""
from dataclasses import dataclass
from pathlib import Path
import hashlib
import json
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import engine_profile as profile


class Refused(RuntimeError):
    pass


def revision(team):
    return hashlib.sha256(json.dumps(team,sort_keys=True).encode()).hexdigest()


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
        if (self.engine not in ("claude","codex") or self.principal!="primary" or
                not self.thread or not self.env or type(self.generation)!=int or self.generation<1):
            raise Refused("invalid session or disabled delegate")
        team=profile.compile_team()
        if revision(team)!=self.policy or self.role not in team["roles"]:
            raise Refused("unknown role or changed policy")
        row=team["roles"][self.role]
        if not row["starts"][self.engine].strip():
            raise Refused("empty instruction")
        # Rebuild expectations from trusted sources, never trust a colocated checksum alone.
        try:
            root=Path(root)
            if not root.is_dir():
                raise Refused("missing deployment")
            profile.build(root,create=False)
        except (ValueError,OSError) as e:
            raise Refused("invalid deployment") from e
        model,depth=row[self.engine]
        if (observed.get("thread"),observed.get("role"),observed.get("engine"),
                observed.get("model"),observed.get("effort")) != (
                self.thread,self.role,self.engine,model,depth):
            raise Refused("session evidence mismatch")
        if (writer.engine!=self.engine or writer.env!=self.env or
                writer.generation!=self.generation or writer.check()!=self.generation):
            raise Refused("stale session")
        return row

    def invoke(self,root,observe,writer,action,callback):
        if action not in ("start","send","answer","ledger","post","push"):
            raise Refused("unsupported operation")
        if action=="ledger" and self.role!="N":
            raise Refused("only primary N")
        def guarded():
            self.check(root,observe(),writer)
            return callback()
        return writer.apply(action,guarded,actor=self.role)
