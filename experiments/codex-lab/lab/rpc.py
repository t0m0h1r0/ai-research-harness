from bridge import unix_connect
from websockets.exceptions import ConnectionClosed
import json,os,subprocess,time,queue,threading
class Server:
 def __init__(self):
    self.q=queue.Queue()
    self.i=0
    self.p=subprocess.Popen(['./isolated-us'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
    from bridge import connect
    self.ws=connect()
    threading.Thread(target=self.receive,daemon=True).start()
    self.call('initialize',dict(clientInfo=dict(name='crest_remote_lab',title='CREST Lab',version='1.0'),capabilities={'experimentalApi':True}))
    self.send(dict(method='initialized'))
 def receive(self):
    try:
        for line in self.ws:self.q.put(json.loads(line))
    except (OSError,RuntimeError,ConnectionClosed): pass
    finally:self.q.put(None)
 def send(self,p):
    self.ws.send(json.dumps(p))
 def call(self,name,params=None):
    if name in ('thread/start','thread/resume','turn/start','remoteControl/enable','remoteControl/pairing/start','thread/name/set'):
        return self.writer.apply('send',lambda:self._call(name,params))
    return self._call(name,params)
 def _call(self,name,params=None):
    self.i+=1
    self.send(dict(id=self.i,method=name,params=params))
    end=time.monotonic()+45
    while True:
        a=self.q.get(timeout=max(.1,end-time.monotonic()))
        if a is None:raise RuntimeError('stream closed')
        if 'method' in a:
            if 'id' in a:self.send(dict(id=a['id'],error=dict(code=-32601,message='not supported in lab')))
            continue
        if a.get('id')==self.i:
            if 'error' in a:raise RuntimeError(name+' '+str(a['error']['code'])+' '+a['error']['message'][:130])
            return a['result']
 def close(self):
    self.ws.close()
    if self.p.poll() is None:
        self.p.terminate()
        try:self.p.wait(5)
        except subprocess.TimeoutExpired:self.p.kill();self.p.wait()
