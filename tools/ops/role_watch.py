"""Isolated, named-role watchdog. The caller supplies trusted observation and execution."""
import argparse
from contextlib import closing, contextmanager
import fcntl
import json
from pathlib import Path
import sqlite3
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import engine_profile
from approved_transition import Journal, Hold


def require(ok):
    if not ok:
        raise Hold("role evidence missing or inconsistent")


class Watch:
    @classmethod
    def create(cls,root):
        root=Path(root).absolute()
        require(root==root.resolve())
        root.mkdir(mode=0o700,parents=True,exist_ok=True)
        path=root/"watch.sqlite"
        path.touch(mode=0o600,exist_ok=False)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("""CREATE TABLE roles(
                role TEXT PRIMARY KEY, halted INTEGER DEFAULT 0, pending TEXT,
                last TEXT, state TEXT DEFAULT 'stopped')""")
            db.execute("CREATE TABLE used(number TEXT PRIMARY KEY)")
            db.execute("CREATE TABLE binding(role TEXT PRIMARY KEY, identity TEXT, location TEXT)")
            for role in "PTNVK":
                journal=Journal.create(root/(role+".sqlite"))
                db.execute("INSERT INTO roles(role) VALUES(?)",(role,))
                db.execute("INSERT INTO binding VALUES(?,?,?)",(role,journal.identity,str(root)))
        return cls(root)

    def __init__(self,root):
        self.root=Path(root).absolute()
        self.path=self.root/"watch.sqlite"

    @contextmanager
    def db(self):
        require(self.path.resolve()==self.path and self.path.is_file())
        with closing(sqlite3.connect(self.path.as_uri()+"?mode=rw",uri=True)) as db, db:
            require(db.execute("SELECT count(*) FROM binding WHERE location=?",
                               (str(self.root),)).fetchone()==(5,))
            yield db

    def journal(self,role):
        require(role in tuple("PTNVK"))
        record=Journal(self.root/(role+".sqlite"))
        with self.db() as db:
            require(db.execute("SELECT identity FROM binding WHERE role=?",(role,)).fetchone()
                    ==(record.identity,))
        return record

    @contextmanager
    def lock(self,role):
        require(role in tuple("PTNVK") and self.path.is_file())
        with (self.root/(role+".lock")).open("a") as stream:
            fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
            yield

    def status(self,only=None):
        with self.db() as db:
            rows={r:dict(halted=bool(h),pending=p,last=l,state=s)
                  for r,h,p,l,s in db.execute("SELECT * FROM roles ORDER BY role") if not only or r==only}
        require(len(rows)==(1 if only else 5))
        for r,item in rows.items():
            with self.journal(r).db() as db:
                pending=db.execute("SELECT number FROM operations WHERE status='pending'").fetchone()
                if pending:
                    require(item["pending"] in (None,pending[0]))
                    item.update(pending=pending[0],state="pending")
        return rows

    def halt(self,role,value,identity):
        # Halt must not wait for a slow ready() holding BEGIN IMMEDIATE.
        require(type(value) is bool and role in tuple("PTNVK"))
        path=self.root/(role+".sqlite")
        require(path.resolve()==path and path.is_file() and path.stat().st_nlink==1)
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as reader:
            require(reader.execute("SELECT id,path FROM identity").fetchall()==[(identity,str(path))])
        with self.db() as db:
            require(db.execute("SELECT identity FROM binding WHERE role=?",(role,)).fetchone()==(identity,))
            require(db.execute("UPDATE roles SET halted=? WHERE role=?",(value,role)).rowcount==1)

    def tick(self, role, host):
        # One approval for one named start. No approval means no restart.
        with self.lock(role):
            state=self.status(role)[role]
            active=host.list_role(role)
            require(isinstance(active,list))
            for item in active:
                if self.journal(role).state(item["token"])=="cancelled":
                    self.halt(role,True,self.journal(role).identity)
                    print("ALERT",role,"closed start reappeared",file=sys.stderr,flush=True)
                    raise Hold("closed start reappeared")
            if state["halted"]:
                return "halted"
            team=engine_profile.compile_team()
            row=team["roles"][role]
            writer=host.writer()
            require(writer.engine in ("claude","codex"))
            require(isinstance(host.boot_id,str) and host.boot_id.strip())
            boot=host.boot_id
            epoch=writer.check()
            require(type(epoch) is int and epoch>0)
            engine=writer.engine
            with self.db() as db:
                def finish(token):
                    db.execute("UPDATE roles SET pending=NULL,last=?,state='running' WHERE role=?",
                               (token,role))
                # Inventory covers both engines and previous generations.
                require(isinstance(active,list) and len(active)<=1)
                if active:
                    item=active[0]
                    token=state["pending"] or state["last"]
                    require(token and item==dict(token=token,role=role,env=writer.env,epoch=epoch,
                                                 engine=engine,model=row[engine],ready=True))
                    require(writer.check()==epoch)
                    if self.journal(role).state(token)!="verified":
                        require(state["pending"]==token)
                        return "verify"
                    finish(token)
                    return "running"
            require(not state["pending"])
            handoff=host.handoff(role)
            require(isinstance(handoff,str) and handoff.strip())
            prompt=row["starts"][engine]
            require(prompt.strip())
            message=json.dumps(dict(prompt=prompt,resume=team["prompts"]["resume"],
                                    role=role,engine=engine,generation=epoch,env=writer.env,
                                    handoff=handoff,model=row[engine],boot=boot,
                                    previous=state["last"]),sort_keys=True,ensure_ascii=False).encode()
            ticket=host.authorized(role,message)
            require(ticket.previous==(state["last"] or ""))
            require(ticket.verb=="start" and ticket.role==role and ticket.generation==epoch
                    and ticket.source==engine and ticket.target==engine and ticket.number!=state["last"])
            record=self.journal(role)
            # The host may only consume the exact bytes approved above.
            self_watch=self
            class Start:
                author=host.author
                executor=host.executor
                commit=host.commit
                decision=host.decision
                host_name=host.host
                reviews=host.reviews
                owner=host.owner
                def ready(self,t):
                    return host.boot_id==boot and host.list_role(role)==[] and host.handoff(role)==handoff
                def start_one(self,t):
                    require(writer.check()==epoch)
                    with self_watch.db() as db:
                        db.execute("BEGIN IMMEDIATE")
                        require(db.execute("SELECT halted FROM roles WHERE role=?",(role,)).fetchone()==(0,))
                        db.execute("INSERT INTO used VALUES(?)",(t.number,))
                        db.execute("UPDATE roles SET pending=?,state='pending' WHERE role=?",(t.number,role))
                    host.start_one(t,message)
            start=Start()
            start.host=start.host_name
            def launch():
                require(writer.check()==epoch)
                return record.execute(ticket,message,start)
            result=writer.apply("start",launch)
            require(result=="pending")
            return "started"

    def reconcile(self, role, observer):
        with self.lock(role):
            token=self.status(role)[role]["pending"]
            require(token)
            t=observer.decision(token)
            require(t.role==role and t.number==token and t.verb=="start")
            result=self.journal(role).confirm(t,observer)
            with self.db() as db:
                db.execute("UPDATE roles SET pending=?,state='pending' WHERE role=?",(token,role))
            return result

    def close_unstarted(self,role,token,note,*,number,review):
        """Caller supplies an independent V reader of the numbered disposition."""
        require(isinstance(note,str) and note.strip() and isinstance(number,str)
                and re.fullmatch("[1-9][0-9]*",number) and number!=token)
        require(review.verifier=="V" and review.verifier!="N")
        with self.lock(role):
            journal=self.journal(role)
            disposition=(number,role,token,journal.identity,review.verifier,note)
            require(review.disposition(number)==disposition)
            # One rollback journal transaction across both files. Neither may use WAL.
            with self.db() as db:
                db.execute("ATTACH DATABASE ? AS ledger",(journal.path.as_uri()+"?mode=rw",))
                for name in ("main","ledger"):
                    require(db.execute("PRAGMA "+name+".journal_mode").fetchone()==("delete",))
                db.execute("BEGIN IMMEDIATE")
                require(db.execute("SELECT id,path FROM ledger.identity").fetchall()
                        ==[(journal.identity,str(journal.path))])
                require(db.execute("SELECT halted FROM roles WHERE role=?",(role,)).fetchone()==(1,))
                db.execute("""CREATE TABLE IF NOT EXISTS dispositions(
                    number TEXT PRIMARY KEY, role TEXT, token TEXT, journal TEXT,
                    verifier TEXT, note TEXT, UNIQUE(role,token))""")
                previous=db.execute("SELECT * FROM dispositions WHERE number=?",(number,)).fetchone()
                row=db.execute("SELECT frozen,status FROM ledger.operations WHERE number=?",(token,)).fetchone()
                require(row and json.loads(row[0])["role"]==role)
                if previous:
                    require(previous==disposition and row[1]=="cancelled")
                    return "unchanged"
                require(row[1]=="pending")
                db.execute("INSERT INTO dispositions VALUES(?,?,?,?,?,?)",disposition)
                require(db.execute("UPDATE ledger.operations SET status='cancelled' WHERE number=? AND status='pending'",
                                   (token,)).rowcount==1)
                require(db.execute("UPDATE roles SET pending=NULL,last=?,state='stopped' "
                                   "WHERE role=? AND (pending IS NULL OR pending=?)",
                                   (token,role,token)).rowcount==1)
            return "closed"

    def run(self,role,host,stop,interval=10):
        failures=0
        while not stop.is_set():
            try:
                result=self.tick(role,host)
                if result in ("started","verify"):
                    self.reconcile(role,host.independent())
                failures=0
            except Exception as e:
                failures+=1
                print("ALERT",role,type(e).__name__,failures,file=sys.stderr,flush=True)
                with self.db() as db:
                    db.execute("UPDATE roles SET state='hold' WHERE role=?",(role,))
            stop.wait(min(300,interval*2**min(5,failures)))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("root")
    parser.add_argument("action",choices=("halt","resume","status"))
    parser.add_argument("role",nargs="?",choices=tuple("PTNVK"))
    parser.add_argument("--identity")
    args=parser.parse_args()
    watch=Watch(args.root)
    if args.action!="status":
        if not args.role:
            parser.error("name one role")
        watch.halt(args.role,args.action=="halt",args.identity)
    print(json.dumps(watch.status(),sort_keys=True))
