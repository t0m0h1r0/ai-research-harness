"""Offline drill for an authorized five-thread lab. Never start a remote listener."""
import json, os, shutil, sqlite3, subprocess, sys, tempfile, hashlib, signal
from pathlib import Path
from contextlib import closing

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
        shutil.copyfile(p,target)
    for db in home.glob('*.sqlite'):
        if db.name.startswith(('logs_','queue_')): continue
        require(db.resolve()==db)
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

def exercise(dest,auth,info):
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
            require(call('account/read',refreshToken=False)['account'] is not None)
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
            return results
        finally:
            p.terminate()
            try: p.wait(5)
            except subprocess.TimeoutExpired: p.kill()

def main(source):
    os.umask(0o077)
    auth=source/'home/auth.json'
    require(source!=base and auth.resolve()==auth and auth.is_file())
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        d=Path(tmp)
        snap=d/'backup'
        info=save(source,snap)
        expected=inventory(snap)
        for name in ('a','b'):
            dest=d/name
            restore(snap,dest,expected)
            restore(snap,dest,expected)
            current=exercise(dest,auth,info)
            if name=='a': first=current
            require(first==current)
            print(name,'account recognized offline; resumed',len(current),'turns',sum(map(len,current.values())),flush=True)
        require(inventory(snap)==expected)
        print('PASS identical turn IDs and assistant messages; temporary copies removed on exit')

if __name__=='__main__':
    signal.signal(signal.SIGALRM,lambda *_:sys.exit('drill timeout'))
    signal.alarm(120)
    main(Path(sys.argv[1]).resolve())
