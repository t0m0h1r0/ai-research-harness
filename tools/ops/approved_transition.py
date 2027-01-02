"""One-shot controller for a trusted, isolated executor. No shell or production adapter."""
from contextlib import closing
from dataclasses import dataclass
import hashlib
import json
import re
import sqlite3
from pathlib import Path
import uuid
from contextlib import contextmanager


class Hold(RuntimeError):
    pass


@dataclass(frozen=True)
class Ticket:
    number: str
    commit: str
    digest: str
    host: str
    verb: str
    generation: int
    source: str
    target: str
    journal: str
    role: str = ""
    previous: str = ""
    prior: str = ""


class Journal:
    @classmethod
    def create(cls,path):
        path=Path(path).absolute()
        if path.resolve()!=path:
            raise Hold("linked path")
        path.touch(mode=0o600,exist_ok=False)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE identity(id TEXT, path TEXT, count INTEGER)")
            db.execute("INSERT INTO identity VALUES(?,?,0)",(uuid.uuid4().hex,str(path)))
            db.execute("""CREATE TABLE operations(
                       number TEXT PRIMARY KEY, frozen TEXT NOT NULL, status TEXT NOT NULL)""")
        return cls(path)

    def __init__(self,path):
        self.path=Path(path).absolute()
        self.identity=None
        with self.db():
            pass

    @contextmanager
    def db(self):
        if self.path.resolve()!=self.path or not self.path.is_file() or self.path.stat().st_nlink!=1:
            raise Hold("missing or linked journal")
        try:
            with closing(sqlite3.connect(self.path.as_uri()+"?mode=rw",uri=True)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                [(key,path,count)]=db.execute("SELECT * FROM identity")
                if (path!=str(self.path) or self.identity not in (None,key) or
                        not re.fullmatch("[0-9a-f]{32}",key) or
                        db.execute("SELECT count(*) FROM operations").fetchone()[0]!=count):
                    raise Hold("journal mismatch")
                self.identity=key
                yield db
        except (sqlite3.Error,ValueError) as exc:
            raise Hold("invalid journal") from exc

    def state(self,number):
        with self.db() as db:
            row=db.execute("SELECT status FROM operations WHERE number=?",(number,)).fetchone()
        return row[0] if row else None

    @staticmethod
    def freeze(ticket):
        return json.dumps(vars(ticket),sort_keys=True,allow_nan=False)

    def execute(self,ticket,document,adapter):
        # Only the controller supplies the decision source and fixed operations.
        if (ticket.journal!=self.identity or not isinstance(document,bytes) or not document.strip() or
                not re.fullmatch("[1-9][0-9]*",ticket.number) or
                not re.fullmatch("[0-9a-f]{40}",ticket.commit) or
                hashlib.sha256(document).hexdigest()!=ticket.digest or
                type(ticket.generation)!=int or ticket.generation<=0 or
                ticket.host!="isolated" or adapter.host!=ticket.host or
                ticket.commit!=adapter.commit or adapter.executor!="N" or
                adapter.author!="K" or adapter.decision(ticket.number)!=ticket or
                adapter.reviews(ticket)!=frozenset(("P","V"))):
            raise Hold("unapproved operation")
        if ticket.verb=="start":
            if (ticket.role not in tuple("PTNVK") or ticket.source!=ticket.target or
                    ticket.source not in ("codex","claude") or ticket.prior):
                raise Hold("one named role required")
        elif (ticket.verb not in ("switch","return") or ticket.role or
              {ticket.source,ticket.target}!={"claude","codex"} or
              bool(ticket.prior)!=(ticket.verb=="return")):
            raise Hold("invalid transition")
        frozen=self.freeze(ticket)
        with self.db() as db:
            row=db.execute("SELECT frozen,status FROM operations WHERE number=?",(ticket.number,)).fetchone()
            if row:
                if row==(frozen,"verified"):
                    return "unchanged"
                raise Hold("consumed or ambiguous approval")
            if db.execute("SELECT 1 FROM operations WHERE status NOT IN ('verified','cancelled')").fetchone():
                raise Hold("reconcile pending operation first")
            history=[Ticket(**json.loads(f)) for f, in db.execute(
                "SELECT frozen FROM operations ORDER BY rowid")]
            if ticket.verb=="start":
                starts=[t.number for t in history if t.verb=="start" and t.role==ticket.role]
                if ticket.previous!=(starts[-1] if starts else ""):
                    raise Hold("start needs exact predecessor")
            if ticket.prior:
                if any(t.prior==ticket.prior for t in history):
                    raise Hold("already returned")
                prior=db.execute("SELECT frozen FROM operations WHERE number=?",(ticket.prior,)).fetchone()
                if not prior:
                    raise Hold("unknown switch")
                old=Ticket(**json.loads(prior[0]))
                if (old.verb!="switch" or old.target!=ticket.source or old.source!=ticket.target
                        or old.generation+1!=ticket.generation):
                    raise Hold("not an inverse")
            if adapter.owner()!=(ticket.source,ticket.generation) or adapter.ready(ticket) is not True:
                raise Hold("stale or not ready")
            db.execute("UPDATE identity SET count=count+1")
            db.execute("INSERT INTO operations VALUES(?,?,'pending')",(ticket.number,frozen))
        # Commit intent before the effect. Never replay after an ambiguous crash.
        if ticket.verb=="start":
            adapter.start_one(ticket)
        else:
            adapter.transfer(ticket)
        return "pending"

    def confirm(self,ticket,observer):
        if (observer.verifier!="V" or observer.host!=ticket.host or observer.commit!=ticket.commit
                or observer.evidence(ticket)!=self.freeze(ticket)):
            raise Hold("independent evidence required")
        with self.db() as db:
            result=db.execute("UPDATE operations SET status='verified' WHERE number=? AND frozen=? AND status IN ('pending','verified')",
                              (ticket.number,self.freeze(ticket)))
            if result.rowcount!=1:
                raise Hold("no matching operation")
        return "verified"
