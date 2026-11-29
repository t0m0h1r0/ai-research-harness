"""E: PR 43 — the shipped default, venv reached through links, the interpreter's own site-packages. sandbox.sh only."""
import os, shutil, subprocess, sys, tempfile
sys.path.insert(0, ".")
from arh import admin as ad, deploy as dp
import tests.test_admin as T
assert os.path.getsize("/usr/sbin/useradd") < 200
c = T.cfg(); t = tempfile.mkdtemp(); os.chmod(t, 0o755)
exe = ad.real_python("/usr/bin/python3")
print("default: real path %s | parents: %s | venv: %s" % (exe, ad._parents_real(exe, 0), ad._is_venv_python("/usr/bin/python3")))
def run(label, python):
    r = t + "/r%d" % len(os.listdir(t)); os.makedirs(r)
    dp.deploy(T.PROFILE, None, r + "/rt", claude_home=r + "/c", home=r + "/h", run_doctor=False)
    s = T.FakeSys(r + "/rt"); rep = ad.run_admin(c, sysx=s, require_root=False, python=python)
    st = [x for x in rep["stages"] if x["stage"] == "trust"][0]
    unit = s.path(ad.UNIT_DIR + "/arh-role@.service")
    line = [l.split("=", 1)[1].split()[0] for l in open(unit) if l.startswith("ExecStart=")] if os.path.exists(unit) else []
    d = s.path(ad.UNIT_DIR + "/arh-dispatch.service")
    dl = [l.split("=", 1)[1].split()[0] for l in open(d) if l.startswith("ExecStart=")] if os.path.exists(d) else []
    print("  %-62s trust %-6s role unit: %s | dispatch unit: %s" % (label, st["status"], [x.replace(t, "<T>") for x in line], [x.replace(t, "<T>") for x in dl]))
run("default /usr/bin/python3", "/usr/bin/python3")
v = t + "/venv"; subprocess.run([sys.executable, "-m", "venv", "--without-pip", v], check=True)
run("venv python", v + "/bin/python")
os.symlink(v + "/bin/python", t + "/link-to-venv")
run("link outside the venv -> venv python", t + "/link-to-venv")
os.symlink(v, t + "/venvlink")
run("directory link to the venv", t + "/venvlink/bin/python")
# an interpreter of its own (no pyvenv.cfg) whose site-packages every user can write
own = t + "/own"; os.makedirs(own + "/bin"); shutil.copy2(exe, own + "/bin/python3")
sp = own + "/lib/python%d.%d/site-packages" % sys.version_info[:2]; os.makedirs(sp); os.chmod(sp, 0o777)
run("own interpreter tree with a writable site-packages", own + "/bin/python3")
shutil.rmtree(t)
