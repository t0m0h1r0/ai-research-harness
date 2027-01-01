"""Isolated synthetic Lab only. No production switches."""
from model_policy import policy
import fcntl, hashlib, json, os, tempfile, time
from pathlib import Path

def check(ok):
    if not ok:
        raise RuntimeError("hold for reconciliation")

def digest(x):
    return hashlib.sha256(json.dumps(x, sort_keys=True).encode()).hexdigest()

def recipe(n):
    check(type(n) is int and 2 <= n <= 30)
    a = n*(n+1)*(2*n+1)//6
    b = sum(i*i for i in range(1,n+1))
    check(a == b)
    return [('P','平方和を理論T、列挙N、検証V、記録Kに割り振る順を英字で返す','TNVK'),
            ('T',f'公式で1から{n}までの整数の平方和を求める',str(a)),
            ('N',f'1から{n}までの整数の平方を列挙して合計する',str(b)),
            ('V',f'1から{n}までの平方和の候補 {b+1} と {a} を独立検算し正しい数だけ返す',str(a)),
            ('K',f'n={n}, T={a}, N={b}, V={a} の一致を確認し n/結果 の形式で記録する',f'{n}/{a}'),
            ('P',f'n={n}, T={a}, N={b}, V={a}, K={n}/{a}。一致ならPASS、不一致ならFAIL','PASS')]

class Job:
    def __init__(self, root, n):
        self.root = Path(root)
        self.root.mkdir(mode=0o700,parents=True,exist_ok=True)
        self.steps = recipe(n)
        self.key = digest(['lab-square-v1',n,self.steps])
        self.file = self.root/self.key

    def save(self,d):
        with tempfile.NamedTemporaryFile('w',dir=self.root,delete=False) as f:
            json.dump(dict(data=d, checksum=digest(d)),f,sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
        os.replace(f.name,self.file)
        fd = os.open(self.root,os.O_RDONLY)
        try: os.fsync(fd)
        finally: os.close(fd)

    def run(self, api, limit=6, switch=None):
        with (self.root/'lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            d = dict(key=self.key,owner='codex',epoch=1,results=[],pending=None)
            if self.file.exists():
                obj=json.loads(self.file.read_text())
                d=obj['data']
                check(obj['checksum']==digest(d) and d['key']==self.key)
            out=d['results']
            check(out==[s[2] for s in self.steps[:len(out)]])
            if switch:
                target,epoch=switch
                check(target in ('claude-mock','codex') and not d['pending'])
                if d['owner']==target and d['epoch']==epoch+1: return
                check(epoch==d['epoch'])
                if target!=d['owner']:
                    d.update(owner=target,epoch=epoch+1)
                    self.save(d)
                return
            check(d['owner']=='codex')
            while len(out)<min(limit,6):
                i=len(out)
                r,q,want=self.steps[i]
                tag=f'LAB-{self.key[:20]}-{i}'
                writer=api.writer
                if d['pending']:
                    writer.resume(d.get('pending_writer'))
                else:
                    history=api.read(r)
                    check(history and history[-1]['status']=='completed')
                    msg=f'{tag} 模擬試験。ツール禁止。{q}。答えだけを半角で返す。'
                    def submit():
                        d['pending']=[api.ids[r],history[-1]['id']]
                        d['pending_writer']=writer.identity
                        self.save(d)
                        if isinstance(api,Remote):
                            api._send(r,msg)
                        else:
                            api.send(r,msg)
                    writer.apply('send',submit)
                sid,last=d['pending']
                check(sid==api.ids[r])
                for _ in range(90):
                    h=api.read(r)
                    if h[-1]['id']==last:
                        time.sleep(1)
                        continue
                    check(len(h)>=2 and h[-2]['id']==last)
                    t=h[-1]
                    if t['status']=='inProgress':
                        time.sleep(1)
                        continue
                    check(t['status']=='completed')
                    check(any(x['type']=='userMessage' and any(c.get('text','').startswith(tag+' ') for c in x['content']) for x in t['items']))
                    answer=''.join(x['text'] for x in t['items'] if x['type']=='agentMessage').strip()
                    check(answer==want)
                    def finish():
                        out.append(answer)
                        d['pending']=None
                        d.pop('pending_writer',None)
                        self.save(d)
                    writer.apply('answer',finish)
                    print(i+1,r,'verified',flush=True)
                    break
                else: raise TimeoutError('pending, no automatic resend')
            return digest([self.key,out])

class Remote:
    def __init__(self):
        from fence import current
        self.writer=current()
        from bridge import connect
        self.ws=connect()
        self.seq=0
        self.call('initialize',clientInfo=dict(name='crest_lab_jobs',version='1.0'),capabilities={'experimentalApi':True})
        self.ws.send('{"method":"initialized"}')
        self.ids={r:x['id'] for r,x in json.loads(Path('state/threads').read_text()).items()}
        check(set(self.ids)==set('PTNVK') and len(set(self.ids.values()))==5)
        check(set(self.ids.values())<=set(self.call('thread/loaded/list',limit=100)['data']))

    def call(self,m,**args):
        if m in ('turn/start','thread/settings/update'):
            return self.writer.apply('send',lambda:self._call(m,**args))
        return self._call(m,**args)

    def _call(self,m,**args):
        self.seq+=1
        self.ws.send(json.dumps(dict(id=self.seq,method=m,params=args)))
        while True:
            a=json.loads(self.ws.recv(timeout=30))
            if a.get('id')==self.seq and 'method' not in a:
                check('error' not in a)
                return a['result']

    def read(self,r):
        t=self.call('thread/read',threadId=self.ids[r],includeTurns=True)['thread']
        check(t['cwd']=='/roles/'+r)
        return t['turns']

    def send(self,r,msg):
        return self.writer.apply('send',lambda:self._send(r,msg))

    def _send(self,r,msg):
        self._call('turn/start',threadId=self.ids[r],input=[dict(type='text',text=msg)],**policy(r))

if __name__=='__main__':
    os.umask(0o077)
    api=Remote()
    try:
        j=Job('state/square-v1',12)
        result=j.run(api)
        check(Job(j.root,12).run(api)==result)
        print('replay OK',result)
    finally: api.ws.close()
