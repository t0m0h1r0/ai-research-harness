"""Run on Mac. Plaintext only crosses memory and SSH, never a shell argument."""
import subprocess as sp
from pathlib import Path
import os,sys,re,shlex,hashlib
os.umask(0o077)
mode,host,installed,source,folder,name=sys.argv[1:]
if not re.fullmatch(r'[A-Za-z0-9]{1,48}',name) or not re.fullmatch(r'[A-Za-z0-9._]+',host):
    sys.exit(64)
vault=Path(folder).resolve()
vault.mkdir(mode=0o700,exist_ok=True)
if vault.stat().st_mode&0o077: sys.exit('private directory required')
file=vault/(name+'.gcm')
def remote(action,*args):
    return ['ssh','-T',host,shlex.join(['python3','-B',installed+'/remote-lab/drill.py',action,source,*args])]
if mode=='backup':
    data=sp.check_output(remote('export'))
    sp.run([vault/'vault','seal',file],input=data,check=True)
elif mode=='restore':
    data=sp.check_output([vault/'vault','open',file])
    sp.run(remote('restore',name),input=data,check=True)
else: sys.exit(64)
print('ciphertext SHA256',hashlib.sha256(file.read_bytes()).hexdigest())
