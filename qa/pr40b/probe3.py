import os, subprocess, sys, tempfile, shutil
sys.path.insert(0, ".")
from arh import deploy as dp
import tests.test_admin as T
assert os.path.getsize("/usr/sbin/useradd") < 200
c = T.cfg()
t = tempfile.mkdtemp(dir="/mnt"); os.chmod(t, 0o755); os.chmod("/mnt", 0o755)
os.makedirs(t + "/rt"); os.chmod(t + "/rt", 0o755)
old = os.umask(0o077)
dp.deploy(T.PROFILE, None, t + "/rt", claude_home=t + "/c", home=t + "/h", run_doctor=False)
os.umask(old)
conf = t + "/rt" + c["deploy"]["config"]
for n in ("local.toml", "profile.toml"):
    p = subprocess.run(["setpriv", "--reuid=65534", "--regid=65534", "--clear-groups", "cat", conf + "/" + n], capture_output=True)
    print("   %s mode %o, read by another user: exit %d" % (n, os.stat(conf + "/" + n).st_mode & 0o777, p.returncode))
