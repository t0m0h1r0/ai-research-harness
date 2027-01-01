"""One-shot controller for a trusted, isolated executor. No shell or production adapter."""
from contextlib import closing
from dataclasses import dataclass
import hashlib
import json
import re
import sqlite3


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
    role: str = ""
    prior: str = ""


class Journal:
    def __init__(self,path):
        self.path=path
        with closing(sqlite3.connect(path)) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS operations(
                       number TEXT PRIMARY KEY, frozen TEXT NOT NULL, status TEXT NOT NULL)""")

    def state(self,number):
        with closing(sqlite3.connect(self.path)) as db:
            row=db.execute("SELECT status FROM operations WHERE number=?",(number,)).fetchone()
        return row[0] if row else None

    @staticmethod
    def freeze(ticket):
        return json.dumps(vars(ticket),sort_keys=True,allow_nan=False)

    def execute(self,ticket,document,adapter):
        # Only the controller supplies the decision source and fixed operations.
        if (not isinstance(document,bytes) or not document.strip() or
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
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT frozen,status FROM operations WHERE number=?",(ticket.number,)).fetchone()
            if row:
                if row==(frozen,"verified"):
                    return "unchanged"
                raise Hold("consumed or ambiguous approval")
            if db.execute("SELECT 1 FROM operations WHERE status!='verified'").fetchone():
                raise Hold("reconcile pending operation first")
            if ticket.prior:
                prior=db.execute("SELECT frozen FROM operations WHERE number=?",(ticket.prior,)).fetchone()
                if not prior:
                    raise Hold("unknown switch")
                old=Ticket(**json.loads(prior[0]))
                if (old.verb!="switch" or old.target!=ticket.source or old.source!=ticket.target
                        or old.generation+1!=ticket.generation):
                    raise Hold("not an inverse")
            if adapter.owner()!=(ticket.source,ticket.generation) or not adapter.ready(ticket):
                raise Hold("stale or not ready")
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
        with closing(sqlite3.connect(self.path)) as db, db:
            result=db.execute("UPDATE operations SET status='verified' WHERE number=? AND frozen=?",
                              (ticket.number,self.freeze(ticket)))
            if result.rowcount!=1:
                raise Hold("no matching operation")
        return "verified"
