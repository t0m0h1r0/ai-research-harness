"""Run from the clean integrated checkout, in an isolated test environment, Python -IB."""
import sys, tempfile, json, hashlib
from pathlib import Path
sys.path[:0]=[str(Path.cwd()/d) for d in ('tests','tools/ops')]
from test_ops_handover import Handover
from test_lab_watch import Watch, Lab
from test_lab_transition import Simulation, Observer
from approved_transition import Journal, Ticket
from writer_guard import Writer, Denied
from session_gate import Session, profile, revision
import roles

def test():
    h=Handover()
    h.setUp()
    try:
        with tempfile.TemporaryDirectory() as d:
            run(h,Path(d))
    finally:
        h.doCleanups()


def run(h,root):
    f=h.f
    roles.PROFILE=str(Path.cwd()/'profiles/basilisk-cupy/project.toml')
    team=profile.compile_team()
    shared=root/'shared'
    profile.build(shared)
    lab=Lab()
    watch=Watch.create(root/'watch')
    lab.ids={r:watch.journal(r).identity for r in "PTNVK"}
    journal=Journal.create(root/'switch.db')
    desk=Simulation()
    places={'claude':h.a,'codex':h.b}
    previous=[]
    def transfer(t):
        f.work=str(places[t.source])
        old=f.name()
        h.state["generation"]=t.generation
        h.write(places[t.source])
        assert not lab.running
        for _ in range(2):
            assert h.release()==0
        try:
            lab.writer().check()
        except Denied:
            pass
        else:
            raise AssertionError("no-writer interval violated")
        f.work=str(places[t.target])
        h.ledger['reserved']['slot'][1]+=0.05
        h.write(places[t.target])
        for _ in range(2):
            assert f.main('claim','--from',old,'--old-stopped')[0]==0
        assert f.mark["gen"]==t.generation+1
        Simulation.transfer(desk,t)
    desk.transfer=transfer
    for epoch,engine in enumerate(('claude','codex','claude'),1):
        place=places[engine]
        f.work=str(place)
        lab.engine,lab.generation=desk.owner()
        lab.env=f.name()
        assert (lab.engine,lab.generation)==(engine,epoch)
        (place/'.arh-engine').write_text(json.dumps(dict(engine=engine,env=lab.env,generation=epoch)))
        w=Writer(place,engine,f.run_)
        lab.writer=lambda:w
        for stale in previous:
            try:
                stale.check()
            except Denied:
                pass
            else:
                raise AssertionError("stale generation")
        previous.append(w)
        for boot in range(2):
            lab.boot_id=f"boot-{epoch}-{boot}"
            for r in "PTNVK":
                monitor=Watch(root/'watch')
                assert monitor.tick(r,lab)=='started'
                monitor.reconcile(r,lab.independent())
                assert Watch(root/'watch').tick(r,lab)=='running'
                current=lab.running[r][0]
                s=Session(r,engine,current['token'],lab.env,epoch,revision(team))
                def seen():
                    model,depth=current['model']
                    return dict(thread=current['token'],role=r,engine=engine,model=model,effort=depth)
                assert s.invoke(shared,seen,w,'answer',lambda:True)
            lab.running.clear()
        print(engine,epoch,'five roles, two simulated boots, no duplicate')
        if epoch==3:break
        plan=('switch' if epoch==1 else 'return').encode()
        t=Ticket(str(100+epoch),desk.commit,hashlib.sha256(plan).hexdigest(),'isolated',
                 plan.decode(),epoch,engine,('codex' if epoch==1 else 'claude'),
                 journal=journal.identity,prior='' if epoch==1 else '101')
        desk.tickets[t.number]=t
        assert journal.execute(t,plan,desk)=='pending'
        journal.confirm(t,Observer(desk))
        assert journal.execute(t,plan,desk)=='unchanged'
    assert len(lab.history)==30 and len(desk.events)==2
    print('PASS: 30 synthetic role starts, 2 approved transitions, same job/reservation')


if __name__=='__main__':
    test()
