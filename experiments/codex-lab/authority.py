"""Exercise real harness writer checks, local fixture GitHub and temporary stores only."""
import sys, tempfile, subprocess, sqlite3, os, json
from pathlib import Path
repo=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(repo/'tests'))
import test_ops_envmark as fixture
from writer_guard import Writer

def check(x):
    if not x: raise RuntimeError('authority invariant')

class Gate:
    def __init__(self,root):
        self.root=root
        self.fixture=f=fixture.EnvmarkTests()
        f.setUp()
        self.places={name:root/name for name in ('claude','codex')}
        self.ids={}
        for owner,place in self.places.items():
            place.mkdir()
            f.work=str(place)
            check(f.main('init')[0]==0)
            self.ids[owner]=f.name()
        self.db=sqlite3.connect(root/'lab.sqlite')
        self.db.execute('create table receipts(epoch int,role text,kind text,owner text,primary key(epoch,role,kind))')
        self.git('init','-q','-b','lab')
        self.claim('claude','none')
        self.audit('claude',1)

    def git(self,*args):
        return subprocess.check_output(['git','-c','user.name=Lab','-c','user.email=lab-backup@localhost',
            '-c','core.hooksPath=/dev/null',*args],cwd=self.root,env={'PATH':'/usr/bin:/bin','HOME':str(self.root),'GIT_CONFIG_NOSYSTEM':'1'})

    def claim(self,name,old):
        f=self.fixture
        f.work=str(self.places[name])
        check(f.main('claim','--from',old,'--old-stopped')[0]==0)

        place=self.places[name]
        (place/'.arh-engine').write_text(json.dumps(dict(engine=name,env=self.ids[name],generation=f.mark['gen'])))
        self.writer=Writer(place,name,f.run_)

    def allowed(self,name,epoch):
        f=self.fixture
        return fixture.role.writer_state(str(self.places[name]),f.run_)[0]=='this' and f.mark['gen']==epoch

    def audit(self,owner,epoch):
        for name in self.places:
            check(self.allowed(name,epoch)==(name==owner))
            check(not self.allowed(name,epoch-1))
        if owner is None:return
        for r in 'PTNVK':
            for kind in ('assignment','queue','compute-reservation','result','review','handoff'):
                check(self.allowed(owner,epoch))
                def record():
                    self.db.execute('insert or ignore into receipts values(?,?,?,?)',(epoch,r,kind,owner))
                    self.db.commit()
                self.writer.apply('ledger' if kind=='compute-reservation' and r=='N' else 'post',record,actor=r)
        self.db.commit()
        check(self.db.execute('select count(*) from receipts').fetchone()[0]==epoch*30)
        receipt=self.root/'receipts.json'
        receipt.write_text(json.dumps(self.db.execute('select * from receipts order by epoch,role,kind').fetchall()))
        self.git('add','receipts.json')
        if self.git('diff','--cached','--name-only'):
            self.writer.apply('push',lambda:self.git('commit','-qm','synthetic receipts'))
        check(int(self.git('rev-list','--count','HEAD'))==epoch)

    def transfer(self,old,new,epoch):
        f=self.fixture
        if self.allowed(new,epoch+1):
            self.audit(new,epoch+1)
            return
        check(self.allowed(old,epoch))
        f.work=str(self.places[old])
        for _ in range(2):
            check(f.main('release','--snapshot','20261207T120000Z')[0]==0)
            self.audit(None,epoch)
        self.claim(new,self.ids[old])
        self.audit(new,epoch+1)
        check(not self.allowed(old,epoch))
        print('writer:',old,'-> no writer ->',new,'generation',epoch+1,flush=True)

    def close(self):
        self.db.close()
        self.fixture.doCleanups()

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as d:
        gate=Gate(Path(d))
        try:
            for generation,old,new in [(1,'claude','codex'),(2,'codex','claude')]:
                for _ in range(2): gate.transfer(old,new,generation)
            check(not gate.allowed('claude',1))
            print('90 fixture receipts; three Git commits; stale generation refused')
        finally: gate.close()
