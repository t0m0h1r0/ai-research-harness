"""Encrypted-stream recovery rehearsal; no production controllers."""
from model_policy import policy
import shutil, sys, os, tempfile, json, io, tarfile, hashlib, fcntl, subprocess, time, signal
from pathlib import Path
from recovery import base, roles, save, compare, restore, inventory, require, exercise
from dispatch import recipe

def export(source):
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        root=Path(tmp)
        save(source,root)
        stream=io.BytesIO()
        with tarfile.open(fileobj=stream,mode='w') as t:
            for name in sorted(inventory(root)):
                data=(root/name).read_bytes()
                member=tarfile.TarInfo(name)
                member.mode=0o600
                member.size=len(data)
                t.addfile(member,io.BytesIO(data))
        sys.stdout.buffer.write(stream.getvalue())

def claude(prompt):
    exe=Path(shutil.which('claude')).resolve()
    cred=Path.home()/'.claude/.credentials.json'
    require(cred.is_file() and cred.resolve()==cred)
    cmd=[base/'.venv/bin/bwrap','--die-with-parent','--new-session','--unshare-pid',
         '--cap-drop','ALL','--ro-bind','/usr','/usr','--symlink','usr/lib','/lib',
         '--symlink','usr/lib64','/lib64','--symlink','usr/bin','/bin','--dev','/dev',
         '--proc','/proc','--tmpfs','/tmp','--dir','/tmp/home/.claude','--dir','/lab',
         '--ro-bind',exe,'/cli/claude','--ro-bind',cred,'/tmp/home/.claude/.credentials.json']
    for path in ('/etc/ssl','/etc/resolv.conf','/etc/hosts','/etc/passwd','/etc/group'):
        cmd+=['--ro-bind',path,path]
    cmd+=['--chdir','/lab','--clearenv','--setenv','HOME','/tmp/home','--setenv','PATH','/cli:/usr/bin:/bin',
          '--setenv','LANG','C.UTF-8','--setenv','CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC','1',
          '--','/cli/claude','-p','--model','claude-opus-5-6','--effort','high','--no-session-persistence','--tools','','--strict-mcp-config',
          '--setting-sources','','--max-turns','1','--output-format','text',prompt]
    res=subprocess.run(cmd,capture_output=True,text=True,timeout=100,stdin=subprocess.DEVNULL)
    require(res.returncode==0)
    return res.stdout.strip()

def put(p,d):
    tmp=p.with_suffix('.new')
    with tmp.open('w') as f:
        json.dump(d,f,sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp,p)
    fd=os.open(p.parent,os.O_RDONLY)
    try: os.fsync(fd)
    finally: os.close(fd)

def run(source,job,gate=None):
    require(job.isalnum() and len(job)<=48)
    raw=sys.stdin.buffer.read()
    require(0<len(raw)<64*1024*1024)
    key=hashlib.sha256(raw).hexdigest()
    state=base/'remote-lab/state'
    with (state/'drill.lock').open('a') as lock,tempfile.TemporaryDirectory(dir=base) as tmp:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        snap=Path(tmp)/'snapshot'
        with tarfile.open(fileobj=io.BytesIO(raw)) as t:
            require(all(x.isfile() and x.name.startswith(('home/','remote-lab/state/')) for x in t))
            t.extractall(snap,filter='data')
        require(not (snap/'home/auth.json').exists())
        info=json.loads((snap/'remote-lab/state/threads').read_text())
        require(set(info)==set(roles))
        dest=Path(tmp)/'restored'
        files=inventory(snap)
        for _ in range(2): restore(snap,dest,files)
        p=state/('online-'+job)
        d=json.loads(p.read_text()) if p.exists() else dict(key=key,owner='claude',epoch=1,done=[],pending=None)
        require(d['key']==key and not d['pending'])
        def change(owner,epoch):
            require(not d['pending'])
            if d['owner']==owner and d['epoch']==epoch+1: return
            require(epoch==d['epoch'] and owner!=d['owner'])
            d.update(owner=owner,epoch=epoch+1)
            put(p,d)
        def step(i,provider,epoch,send,want):
            if i<len(d['done']):
                require(d['done'][i]==[provider,epoch,want])
                return
            require(i==len(d['done']) and d['owner']==provider and d['epoch']==epoch and not d['pending'])
            if gate: require(gate.allowed(provider,epoch))
            d['pending']=i+1
            put(p,d)
            require(send()==want)
            d['done'].append([provider,epoch,want])
            d['pending']=None
            put(p,d)
            print(i,provider,'OK',flush=True)
        step(0,'claude',1,lambda:claude('Synthetic rehearsal. For the sum of squares 1 through 12, assign planning P, theory T, enumeration N, verification V, record K in that order. Reply only with the five concatenated capital letters.'),roles)
        if gate: gate.transfer('claude','codex',1)
        if d['epoch']<=2:
            for _ in range(2): change('codex',1)
        def online(call,results):
            compare(snap,info,results)
            require(call('account/read',refreshToken=False)['account'] is not None)
            print('account OK; verified original turns',sum(map(len,results.values())),flush=True)
            for i,(r,q,want) in enumerate(recipe(12)[:5],1):
                def send():
                    tid=info[r]['id']
                    msg='隔離復旧試験。ツール禁止。'+q+'。途中式や列挙は出力せず、answerには最終結果だけを半角で格納する。'
                    schema=dict(type='object',properties=dict(answer=dict(type='integer' if r in 'TNV' else 'string')),required=['answer'],additionalProperties=False)
                    turn=call('turn/start',threadId=tid,input=[dict(type='text',text=msg)],**policy(r),outputSchema=schema)['turn']['id']
                    for _ in range(90):
                        time.sleep(1)
                        obj=call('thread/read',threadId=tid,includeTurns=True)['thread']['turns'][-1]
                        if obj['id']==turn and obj['status']!='inProgress':
                            require(obj['status']=='completed')
                            text=''.join(x.get('text','') for x in obj['items'] if x['type']=='agentMessage').strip()
                            value=str(json.loads(text)['answer']).strip()
                            print(r,'received', 'match' if value==want else 'mismatch',flush=True)
                            return value
                    raise TimeoutError
                step(i,'codex',2,send,want)
        exercise(dest,source/'home/auth.json',info,online)
        if gate: gate.transfer('codex','claude',2)
        for _ in range(2): change('claude',2)
        evidence=json.dumps([x[2] for x in d['done'][:6]])
        step(6,'claude',3,lambda:claude('Synthetic audit. Assignment, plan, theory, enumeration, verification and record for sum of squares 1..12: '+evidence+'. If all numerical results are correct reply only PASS otherwise FAIL.'),'PASS')
        require(d['owner']=='claude' and d['epoch']==3 and len(d['done'])==7)
        print('PASS Claude -> Codex -> Claude',flush=True)

if __name__=='__main__':
    os.umask(0o077)
    signal.signal(signal.SIGALRM,lambda *_:sys.exit('timeout'))
    signal.alarm(600)
    source=Path(sys.argv[2]).resolve()
    require(source!=base)
    if sys.argv[1]=='export' and not sys.stdout.isatty(): export(source)
    elif sys.argv[1]=='restore': run(source,sys.argv[3])
    else: sys.exit(64)
