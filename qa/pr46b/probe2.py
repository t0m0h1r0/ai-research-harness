"""E: PR 46 — the parts of an own interpreter tree that the trust stage does not look at. sandbox2.sh only."""
import os, shutil, subprocess, sys, tempfile
sys.path.insert(0, ".")
from arh import admin as ad, deploy as dp
import tests.test_admin as T
assert os.statvfs("/").f_flag & os.ST_RDONLY
c = T.cfg(); t = tempfile.mkdtemp(); os.chmod(t, 0o755); os.makedirs(t + "/ch/sessions")
exe = ad.real_python("/usr/bin/python3"); v = "python%d.%d" % sys.version_info[:2]
def tree():
    o = tempfile.mkdtemp(dir=t); os.chmod(o, 0o755); os.makedirs(o + "/bin"); shutil.copy2(exe, o + "/bin/" + v)
    os.makedirs(o + "/lib/" + v); os.chmod(o + "/lib", 0o755); open(o + "/lib/%s/os.py" % v, "w").write("x=1\n"); return o
def trust(label, o):
    r = tempfile.mkdtemp(dir=t); os.chmod(r, 0o755)
    dp.deploy(T.PROFILE, None, None, claude_home=t + "/ch", run_doctor=False, system=True, apply=True, system_root=r, homes_fn=lambda: [])
    rep = ad.run_admin(c, sysx=T.FakeSys(r), require_root=False, python=o + "/bin/" + v)
    st = [x for x in rep["stages"] if x["stage"] == "trust"][0]
    print("   %-72s trust %s" % (label, st["status"]))
trust("own tree, all root-owned (control)", tree())
o = tree(); os.chmod(o + "/lib", 0o777); trust("<prefix>/lib every user can write (rename the library; add pythonXY.zip)", o)
o = tree(); w = tempfile.mkdtemp(dir=t); os.chmod(w, 0o755); open(w + "/m.py", "w").write(""); os.chmod(w + "/m.py", 0o666); os.symlink(w, o + "/lib/%s/pkg" % v)
trust("a directory link in the library to a place holding a writable module", o)
o = tree(); open(o + "/lib/python%d%d.zip" % sys.version_info[:2], "w").write(""); os.chmod(o + "/lib/python%d%d.zip" % sys.version_info[:2], 0o666)
trust("a writable <prefix>/lib/pythonXY.zip (first on sys.path)", o)
shutil.rmtree(t)
t = tempfile.mkdtemp(); os.chmod(t, 0o755); os.makedirs(t + "/ch/sessions")
o = tree(); r1 = tempfile.mkdtemp(dir=t); os.chmod(r1, 0o755); w = tempfile.mkdtemp(dir=t); os.chmod(w, 0o777)
real = r1 + "/real.py"; open(real, "w").write(""); os.symlink(real, w + "/mid.py"); os.symlink(w + "/mid.py", o + "/lib/%s/m.py" % v)
trust("a two-step link in the library whose middle link is in a writable place (C)", o)
shutil.rmtree(t)
