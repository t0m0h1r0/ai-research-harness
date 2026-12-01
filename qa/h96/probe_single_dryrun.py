import os,sys,tempfile
sys.path.insert(0,os.getcwd()); sys.path.insert(0,os.path.join(os.getcwd(),"tests"))
import test_admin as TA, test_deploy_system as TD
from arh import admin as ad
a=TA.AdminTests("test_progress_marks_each_stage"); a.setUp()
def real_admin(cfg,dry,root,**kw): return ad.run_admin(a.c, dry_run=dry, sysx=a.sys, require_root=False)
tmp=tempfile.mkdtemp()
t=TD.SingleEntryTests("test_progress_marks_the_single_entry_stages"); t.setUp()
t.run_system(apply=True, admin_fn=real_admin)
pf=tmp+"/dry"; os.environ["ARH_PROGRESS_FILE"]=pf
r=t.run_system(apply=False, admin_fn=real_admin)
del os.environ["ARH_PROGRESS_FILE"]
print("single entry dry-run on a deployed tree, marks:",[" ".join(l.split()[1:]) for l in open(pf)] if os.path.exists(pf) else None)
t.tearDown(); t.doCleanups()
a.tearDown(); a.doCleanups()
