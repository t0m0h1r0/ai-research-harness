import os,sys,subprocess,tempfile,signal,unittest
sys.path.insert(0,os.getcwd()); sys.path.insert(0,os.path.join(os.getcwd(),"tests"))
from unittest import mock
import test_admin as TA, test_deploy_system as TD
from arh import progress, admin as ad
def run(cls,body):
    t=cls("run"); t.setUp()
    try: body(t)
    finally: t.tearDown(); t.doCleanups()
tmp=tempfile.mkdtemp()
class A(TA.AdminTests):
    def run_(self): pass
def a(t):
    pf=tmp+"/adm"; os.environ["ARH_PROGRESS_FILE"]=pf
    t.admin(dry=True); del os.environ["ARH_PROGRESS_FILE"]
    print("deploy-admin dry-run marks:",[l.split()[1:] for l in open(pf)] if os.path.exists(pf) else None)
t=TA.AdminTests("test_progress_marks_each_stage"); t.setUp(); a(t); t.tearDown(); t.doCleanups()
t=TD.SingleEntryTests("test_progress_marks_the_single_entry_stages"); t.setUp()
pf=tmp+"/single"; os.environ["ARH_PROGRESS_FILE"]=pf
import inspect; print(inspect.getsource(TD.SystemBase.run_system))
real=ad.run_admin
def spy(*a,**k):
    print("  single entry dry-run calls admin_fn args:",a[1:2],sorted(k)); return None
try: t.run_system(apply=False)
except Exception as e: print("ERR",type(e).__name__,e)
print("single dry-run marks (test's fake admin):",open(pf).read() if os.path.exists(pf) else None)
del os.environ["ARH_PROGRESS_FILE"]; t.tearDown(); t.doCleanups()
# FIFO without a reader
f=tmp+"/fifo"; os.mkfifo(f)
p=subprocess.Popen([sys.executable,"-c","from arh import progress; progress.mark('x','start'); print('returned')"],env={**os.environ,"ARH_PROGRESS_FILE":f},stdout=subprocess.PIPE)
try: print("fifo:",p.communicate(timeout=5)[0])
except subprocess.TimeoutExpired: p.kill(); print("fifo: mark() still blocked after 5 s")
for path in ("/dev/full","/dev/null",tmp+"/no/such/dir"):
    os.environ["ARH_PROGRESS_FILE"]=path; progress.mark("x","start"); print(path.replace(tmp,"<tmp>"),"ok")
