"""Private CREST Remote lab. No production jobs or GitHub."""
from model_policy import policy
from pathlib import Path
import sys,time,json,os,fcntl,subprocess,secrets,signal
from rpc import Server
import local,exercise
os.chdir(Path(__file__).resolve().parent)
os.umask(0o077)
D=Path('state')
from shared import TITLES as ROLES, prompt
def put(name,x):
 p=D/name
 t=p.with_suffix('.new')
 with t.open('w') as h: json.dump(x,h,ensure_ascii=False);h.flush();os.fsync(h.fileno())
 t.replace(p)
def get(name,default):
 p=D/name
 return json.loads(p.read_text()) if p.exists() else default
def log(*msg):
 print(time.strftime('%FT%TZ',time.gmtime()),*msg,flush=True)
def status(s,roles):
 remote=s.call('remoteControl/status/read')
 rc=remote['status']
 if rc=='connected' and remote.get('environmentId') and not getattr(s,'checked',False):
    s.checked=True
    try:
        clients=s.call('remoteControl/client/list',dict(environmentId=remote['environmentId'],limit=1))
        log('paired client present',bool(clients['data']))
    except RuntimeError:log('client count unavailable')
    log('remote display name matches lab',remote['serverName']=='crest-lab')
 if rc=='connected' and len(roles)==5 and not getattr(s,'confirmed',False):
    loaded=set(s.call('thread/loaded/list',dict(limit=100))['data'])
    names={x['id'] for x in get('threads',{}).values()}
    log('registered roles loaded',len(names & loaded))
    s.confirmed=True
 put('health',dict(time=int(time.time()),connection=rc,pid=s.p.pid,worker=os.getpid(),roles=roles))
 return rc
def thread(s,id):
 return s.call('thread/read',dict(threadId=id,includeTurns=True))['thread']
def answer(turn):
 return ' '.join(i.get('text','') for i in turn.get('items',[]) if i['type']=='agentMessage').strip()
def run(s,info,r,check):
 item=info[r]
 sid=item['id']
 stage='resume' if check else 'start'
 if item.get(stage)=='ok':return
 marker='CREST-LAB-'+stage+'-'+r
 message=(marker+' 前の起動時に渡した合図だけを返してください。' if check else
          marker+' 起動時の合図は '+item['word']+' です。合図だけを返してください。')
 if stage in item:
    s.writer.resume(item.get(stage+'_writer'))
    if item[stage]=='sending':
        prior=thread(s,sid)['turns']
        matches=[t for t in prior if marker in json.dumps(t['items'])]
        if not matches:raise RuntimeError('ambiguous dispatch')
        tid=matches[-1]['id']
    else:tid=item[stage]
 else:
    params=dict(threadId=sid,input=[dict(type='text',text=message)],**policy(r))
    def submit():
        item[stage+'_writer']=s.writer.identity
        item[stage]='sending';put('threads',info)
        tid=s._call('turn/start',params)['turn']['id']
        item[stage]=tid;put('threads',info)
        return tid
    tid=s.writer.apply('send',submit)
 for _ in range(120):
    time.sleep(1)
    t=next((v for v in thread(s,sid)['turns'] if v['id']==tid),None)
    if t and t['status']!='inProgress':
        if t['status']!='completed' or answer(t).strip('` 。\n')!=item['word']:
            raise RuntimeError('turn '+t['status']+' mismatch')
        def finish():
            item[stage]='ok'
            put('threads',info)
        s.writer.apply('answer',finish)
        log(r,stage,'OK')
        return
 raise RuntimeError('turn timeout')
def advance_training(s,info):
 # Pause only this exercise. Never clear or rewrite its pending delivery.
 if (D/'exercise-hold').exists():return
 try:
    exercise.advance(s,info,get,put,thread,answer,log)
 except RuntimeError as error:
    put('exercise-hold',dict(reason=type(error).__name__,writer=s.writer.identity,at=int(time.time())))
    log('exercise held for reconciliation',type(error).__name__)

def worker():
 from fence import current
 writer=current()
 info=get('threads',{})
 roles={}
 s=writer.apply('start',Server)
 s.writer=writer
 try:
    s.call('remoteControl/enable',{'ephemeral':True})
    for r in ROLES:
        cwd='/roles/'+r
        opts=dict(cwd=cwd,model=policy(r)['model'],config={'model_reasoning_effort':policy(r)['effort']},approvalPolicy='never',sandbox='read-only',developerInstructions=prompt(r))
        if r in info:
            obj=s.call('thread/resume',dict(opts,threadId=info[r]['id']))['thread']
            if obj['id']!=info[r]['id'] or obj['cwd']!=cwd: raise RuntimeError('identity mismatch')
            log(r,'restored')
        else:
            obj=s.call('thread/start',dict(opts,ephemeral=False))['thread']
            info[r]=dict(id=obj['id'],word=r+'-'+secrets.token_hex(4))
            put('threads',info)
        sid=info[r]['id']
        s.call('thread/name/set',dict(threadId=sid,name='CREST Lab 【'+r+ROLES[r]+'】'))
        roles[r]='loaded';status(s,roles)
        for check in [False,True]:
            if check and not (D/'verify').exists():break
            try:run(s,info,r,check)
            except Exception as e:
                log(r,'check failed',type(e).__name__,str(e)[:130]);roles[r]='needs-check';break
            roles[r]='verified' if check else 'ready'
        status(s,roles)
    srv=local.listen()
    bad=0
    while True:
        if (D/'halt').exists():return
        writer.check()
        rc=status(s,roles)
        bad=bad+1 if rc!='connected' else 0
        if bad>15:raise RuntimeError('remote unavailable')
        if (D/'cycle').exists():
            (D/'cycle').unlink();log('controlled restart');return
        if rc=='connected' and (D/'training').exists() and set(roles.values())=={'verified'}:
            advance_training(s,info)
        local.receive(srv,s)
 finally:s.close()
def supervise():
 lock=open(D/'manager.lock','a')
 fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 put('manager',os.getpid())
 failures=0
 while not (D/'halt').exists():
    t=time.monotonic()
    p=subprocess.Popen([sys.executable,'-B','control.py','worker'],pass_fds=[lock.fileno()])
    code=p.wait()
    if (D/'halt').exists():break
    failures=failures+1 if code and time.monotonic()-t<90 else 0
    log('worker exit',code)
    if failures>=4:log('repeated start failure');break
    time.sleep(2**(failures+1))
def report():
 h=get('health',{})
 if h:
    print('connection',h['connection'],'age',int(time.time())-h['time'],'seconds',h['roles'])
 if (D/'exercise-hold').exists():print('exercise held',get('exercise-hold',{})['reason'])
 print('saved',len(get('threads',{})), 'training passed',sum(x['ok'] for x in get('exercise',[])))
if __name__=='__main__':
 mode=sys.argv[1]
 if mode=='worker':worker()
 elif mode=='supervise':supervise()
 elif mode=='status':report()
