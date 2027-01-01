"""Offline drill for an authorized five-thread lab. Never start a remote listener."""
import stat
import json, os, shutil, sqlite3, subprocess, sys, tempfile, hashlib, signal
from pathlib import Path
from contextlib import closing
from safety import credentials, scratch

base=Path(__file__).resolve().parents[1]
roles='PTNVK'

def require(ok):
    if not ok:
        raise RuntimeError('inconsistent drill; stop')

def inventory(root):
    return {str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).digest()
            for p in root.rglob('*') if p.is_file()}

def save(source, snap):
    home=source/'home'
    files=[source/'remote-lab/state/threads',home/'session_index.jsonl',
           *sorted((home/'sessions').rglob('*.jsonl'))]
    require(len(files)==7)
    for name in ('exercise','training','verify'):
        p=source/'remote-lab/state'/name
        if p.exists(): files.append(p)
    for p in files:
        require(p.resolve()==p and p.is_file())
        target=snap/p.relative_to(source)
        target.parent.mkdir(parents=True,exist_ok=True)
        with os.fdopen(os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as src:
            st=os.fstat(src.fileno())
            require(stat.S_ISREG(st.st_mode) and st.st_nlink==1)
            with target.open('xb') as dst:
                shutil.copyfileobj(src,dst)
    for db in home.glob('*.sqlite'):
        if db.name.startswith(('logs_','queue_')): continue
        require(db.resolve()==db and db.is_file() and db.stat().st_nlink==1)
        with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)) as src, closing(sqlite3.connect(snap/'home'/db.name)) as dst:
            src.backup(dst)
            require(dst.execute('pragma quick_check').fetchall()==[('ok',)])
    require(all(p.read_bytes()==(snap/p.relative_to(source)).read_bytes() for p in files))
    require(len(list((home/'sessions').rglob('*.jsonl')))==5)
    info=json.loads((snap/'remote-lab/state/threads').read_text())
    require(set(info)==set(roles) and len({x['id'] for x in info.values()})==5)
    with closing(sqlite3.connect((snap/'home/state_5.sqlite').as_uri()+'?mode=ro',uri=True)) as c:
        require(set(c.execute('select id,cwd from threads'))=={(info[r]['id'],'/roles/'+r) for r in roles})
    return info

def restore(snap,dest,expected):
    require(inventory(snap)==expected)
    if dest.exists():
        require(inventory(dest)==expected)
        return
    shutil.copytree(snap,dest)
    require(inventory(dest)==expected)

def exercise(dest,auth,info,online=None):
    if online:
        require(auth == credentials()[1])
    else:
        require(auth is None)
    bin=base/'.venv/bin'
    cmd=[bin/'bwrap','--unshare-net','--unshare-pid','--die-with-parent','--new-session',
         '--cap-drop','ALL','--ro-bind','/usr','/usr','--symlink','usr/lib','/lib',
         '--symlink','usr/lib64','/lib64','--symlink','usr/bin','/bin','--proc','/proc',
         '--dev','/dev','--tmpfs','/tmp','--ro-bind',bin,'/cli','--bind',dest/'home','/data',
         '--ro-bind',auth,'/data/auth.json','--tmpfs','/roles']
    for r in roles: cmd.extend(['--dir','/roles/'+r])
    cmd+=['--chdir','/roles','--clearenv','--setenv','HOME','/tmp','--setenv','CODEX_HOME','/data',
          '--setenv','PATH','/cli:/usr/bin:/bin','--','/cli/codex','app-server','--listen','stdio://',
          '--disable','shell_tool','--disable','unified_exec']
    if online:
        cmd.remove('--unshare-net')
        for path in ('/etc/resolv.conf','/etc/hosts','/etc/ssl'):
            cmd[1:1]=['--ro-bind',path,path]
    if auth is None:
        require(not online)
        idx=cmd.index('/data/auth.json')
        del cmd[idx-2:idx+1]
    else:
        login=subprocess.run(cmd[:cmd.index('app-server')]+['login','status'],capture_output=True,timeout=25)
        require(login.returncode==0 and b'ChatGPT' in login.stdout+login.stderr)
    with subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True) as p:
        seq=0
        def send(obj):
            p.stdin.write(json.dumps(obj)+'\n')
            p.stdin.flush()
        def call(method,**args):
            nonlocal seq
            seq+=1
            send(dict(method=method,params=args,id=seq))
            while True:
                line=p.stdout.readline()
                require(line)
                obj=json.loads(line)
                if obj.get('id')==seq and 'method' not in obj:
                    if 'error' in obj: raise RuntimeError(method+' rejected')
                    return obj['result']
        try:
            call('initialize',clientInfo=dict(name='offline_drill',version='1.0'))
            send(dict(method='initialized'))

            results={}
            for r in roles:
                item=info[r]
                tid=item['id']
                obj=call('thread/resume',threadId=tid,cwd='/roles/'+r,approvalPolicy='never',sandbox='read-only')['thread']
                require(obj['id']==tid and obj['cwd']=='/roles/'+r)
                turns=call('thread/read',threadId=tid,includeTurns=True)['thread']['turns']
                require(len(turns)>=2 and all(t['status']=='completed' for t in turns))
                require(any(x.get('text','').strip('。 \n`')==item['word'] for t in turns for x in t['items'] if x['type']=='agentMessage'))
                results[r]=[(t['id'],[x.get('text') for x in t['items'] if x['type']=='agentMessage']) for t in turns]
            require(set(call('thread/loaded/list',limit=100)['data'])=={v['id'] for v in info.values()})
            if online: online(call,results)
            return results
        finally:
            p.terminate()
            try: p.wait(5)
            except subprocess.TimeoutExpired: p.kill()

def compare(snap,info,current):
    for r,item in info.items():
        files=list((snap/'home/sessions').rglob('*'+item['id']+'.jsonl'))
        require(len(files)==1)
        events=[json.loads(line) for line in files[0].read_text().splitlines()]
        complete=[x['payload'] for x in events if x['type']=='event_msg' and x['payload'].get('type')=='task_complete']
        require([(x['turn_id'],x['last_agent_message']) for x in complete]==[(tid,msgs[-1]) for tid,msgs in current[r]])

def handoff(root):
    import runpy
    Lab=runpy.run_path(str(Path(__file__).resolve().with_name('crest-mode')))['Lab']
    lab=Lab(root)
    lab.init(False)
    lab.step('claude',1)
    for owner,epoch in [('codex',1),('claude',2)]:
        lab.switch(owner,epoch)
        before=lab.path.read_bytes()
        Lab(root).switch(owner,epoch)
        require(before==lab.path.read_bytes())
        lab.step(owner,epoch+1)
    Lab(root).run()
    data=lab.read()
    require(len(data['steps'])==6 and data['generation']==3 and data['provider']=='claude')
    return data

def main(source):
    os.umask(0o077)
    require(source!=base)
    with scratch() as tmp:
        d=Path(tmp)
        snap=d/'backup'
        info=save(source,snap)
        expected=inventory(snap)
        for name in ('a','b'):
            dest=d/name
            restore(snap,dest,expected)
            restore(snap,dest,expected)
            current=exercise(dest,None,info)
            compare(snap,info,current)
            state=handoff(d/('mode-'+name))
            if name=='a': first,initial=current,state
            require(state==initial)
            require(first==current)
            print(name,'no login; resumed',len(current),'turns',sum(map(len,current.values())),flush=True)
        require(inventory(snap)==expected)
        print('PASS identical turn IDs and assistant messages; temporary copies removed on exit')

if __name__=='__main__':
    signal.signal(signal.SIGALRM,lambda *_:sys.exit('drill timeout'))
    signal.alarm(300)
    main(Path(sys.argv[1]).resolve())
