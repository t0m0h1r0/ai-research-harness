"""Local-only pairing transport. The manual code is never logged or put on disk."""
import os,socket,sys,json,stat
from pathlib import Path
os.chdir(Path(__file__).resolve().parent)
SOCK='state/client.sock'
def listen():
    if os.path.lexists(SOCK):
        if not stat.S_ISSOCK(os.lstat(SOCK).st_mode):raise RuntimeError('unexpected socket path')
        os.unlink(SOCK)
    srv=socket.socket(socket.AF_UNIX)
    srv.bind(SOCK);srv.listen(2);srv.settimeout(3)
    return srv
def receive(srv,api):
    try:conn,_=srv.accept()
    except TimeoutError:return
    with conn:
        conn.settimeout(3)
        try:
            cmd=conn.recv(32)
            info=api.call('remoteControl/status/read')
            if info['status']!='connected':value='not connected'
            elif cmd==b'pair':
                data=api.call('remoteControl/pairing/start',{'manualCode':True})
                code=data.get('manualPairingCode')
                value=('crest-lab   '+code) if code else 'manual pairing unavailable'
            elif cmd==b'status':
                clients=api.call('remoteControl/client/list',dict(environmentId=info['environmentId'],limit=50))
                value='connected; paired clients: '+str(len(clients['data']))
            else:value='unknown'
            conn.sendall(value.encode())
        except Exception:
            try:conn.sendall(b'request failed')
            except OSError:pass
if __name__=='__main__':
    if sys.argv[1]=='pair' and not sys.stdout.isatty():raise SystemExit('interactive terminal required')
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(50);sock.connect(SOCK)
        sock.sendall(sys.argv[1].encode());print(sock.recv(512).decode())
