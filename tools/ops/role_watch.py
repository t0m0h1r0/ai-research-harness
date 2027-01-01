"""Isolated, named-role watchdog. The caller supplies trusted observation and execution."""
import argparse
from contextlib import closing, contextmanager
import fcntl
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import engine_profile
from approved_transition import Journal, Hold


def require(ok):
    if not ok:
        raise Hold("role evidence missing or inconsistent")


class Watch:
    def __init__(self, root):
        self.root=Path(root)
        self.root.mkdir(mode=0o700,parents=True,exist_ok=True)
        self.path=self.root/"watch.sqlite"
        with self.db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS roles(
                role TEXT PRIMARY KEY, halted INTEGER DEFAULT 0, pending TEXT,
                last TEXT, state TEXT DEFAULT 'stopped')""")
            db.execute("CREATE TABLE IF NOT EXISTS used(number TEXT PRIMARY KEY)")
            db.executemany("INSERT OR IGNORE INTO roles(role) VALUES(?)",[(r,) for r in "PTNVK"])

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            yield db

    @contextmanager
    def lock(self):
        with (self.root/"watch.lock").open("a") as stream:
            fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
            yield

    def status(self):
        with self.db() as db:
            return {r:dict(halted=bool(h),pending=p,last=l,state=s)
                    for r,h,p,l,s in db.execute("SELECT * FROM roles ORDER BY role")}

    def halt(self, role, value):
        require(role in tuple("PTNVK") and type(value) is bool)
        with self.lock(), self.db() as db:
            db.execute("UPDATE roles SET halted=? WHERE role=?",(value,role))

    def tick(self, role, host):
        # One approval for one named start. No approval means no restart.
        with self.lock():
            state=self.status()[role]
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
                active=host.list_role(role)  # both engines, includes old generations
                require(isinstance(active,list) and len(active)<=1)
                if active:
                    item=active[0]
                    token=state["pending"] or state["last"]
                    require(token and item==dict(token=token,role=role,env=writer.env,epoch=epoch,
                                                 engine=engine,model=row[engine],ready=True))
                    require(writer.check()==epoch)
                    if state["pending"]:
                        if Journal(self.root/(role+".sqlite")).state(token)!="verified":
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
            require(ticket.verb=="start" and ticket.role==role and ticket.generation==epoch
                    and ticket.source==engine and ticket.target==engine and ticket.number!=state["last"])
            record=Journal(self.root/(role+".sqlite"))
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
                    with self_watch.db() as db:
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
        with self.lock():
            token=self.status()[role]["pending"]
            require(token)
            t=observer.decision(token)
            require(t.role==role and t.number==token and t.verb=="start")
            return Journal(self.root/(role+".sqlite")).confirm(t,observer)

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
                with self.db() as db:
                    db.execute("UPDATE roles SET state='hold' WHERE role=?",(role,))
                print("ALERT",role,type(e).__name__,failures,file=sys.stderr,flush=True)
            stop.wait(min(300,interval*2**min(5,failures)))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("root")
    parser.add_argument("action",choices=("halt","resume","status"))
    parser.add_argument("role",nargs="?",choices=tuple("PTNVK"))
    args=parser.parse_args()
    watch=Watch(args.root)
    if args.action!="status":
        if not args.role:
            parser.error("name one role")
        watch.halt(args.role,args.action=="halt")
    print(json.dumps(watch.status(),sort_keys=True))
