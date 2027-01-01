from pathlib import Path
import json,os,sys,time,threading
root=Path(__file__).resolve().parent
sys.path.insert(0,str(root/'lib'))
from websockets.sync.client import unix_connect
def connect():
    for _ in range(60):
        try:
            target=Path(os.readlink(root.parent/'home/desktop.sock'))
            if target.parent!=Path('/tmp/codex-daemon-0'): raise ValueError('unexpected socket directory')
            return unix_connect('channel/'+target.name,open_timeout=4,max_size=33554432)
        except OSError:time.sleep(.15)
    raise RuntimeError('no server')
def relay():
    sys.path.insert(0,str(root))
    from fence import current
    writer=current()
    os.chdir(root)
    with connect() as ws:
        def reader():
            try:
                for data in ws: print(data,flush=True)
            finally:os._exit(0)
        threading.Thread(target=reader,daemon=True).start()
        for line in sys.stdin:
            if line.strip():writer.apply("send",lambda:ws.send(line.rstrip()))
if __name__=='__main__':relay()
