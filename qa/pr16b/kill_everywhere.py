"""E (QA) of PR #16 (ba32ad7): SIGKILL at EVERY file-system call of the layout stage, then run again.
The result must equal an uninterrupted deploy (paths, types, modes, contents). Also: the same under another umask.
cwd = the PR's tree."""
import os, signal, stat, sys, tempfile
sys.path.insert(0, ".")
from arh import deploy as dp
PROFILE = "profiles/basilisk-cupy/project.toml"
CALLS = ("mkdir", "chmod", "rename", "open", "fsync", "link", "unlink", "rmdir")

def tree(root):
    out = {}
    for d, dirs, files in os.walk(root):
        for n in dirs + files:
            p = os.path.join(d, n); st = os.lstat(p)
            out[os.path.relpath(p, root)] = (stat.S_IFMT(st.st_mode), stat.S_IMODE(st.st_mode),
                                             open(p, "rb").read() if stat.S_ISREG(st.st_mode) else None)
    return out

def env():
    t = tempfile.mkdtemp(); home = os.path.join(t, "claude-home"); os.makedirs(os.path.join(home, "sessions"))
    return os.path.join(t, "p"), home, os.path.join(t, "h")

def run(e): return dp.deploy(PROFILE, None, e[0], claude_home=e[1], home=e[2], run_doctor=False)

def killed_at(e, k):
    pid = os.fork()
    if pid == 0:
        count = [0]
        def wrap(f):
            def g(path, *a, **kw):
                if not isinstance(path, str) or path.startswith(e[0]) or f is os_fsync:
                    count[0] += 1
                    if count[0] == k: os.kill(os.getpid(), signal.SIGKILL)
                return f(path, *a, **kw)
            return g
        os_fsync = os.fsync
        for n in CALLS: setattr(os, n, wrap(getattr(os, n)))
        run(e); os._exit(0)
    _, status = os.waitpid(pid, 0)
    if os.WIFSIGNALED(status): return True
    assert os.WEXITSTATUS(status) == 0, "child failed"
    return False

os.umask(0o022)
ref = env(); run(ref); want = tree(ref[0])
k, bad = 0, []
while True:
    k += 1; e = env()
    if not killed_at(e, k): break
    try:
        run(e); got = tree(e[0])
        if got != want: bad.append((k, sorted(set(got) ^ set(want))[:3] or [p for p in got if got[p] != want[p]][:3]))
    except Exception as x:
        bad.append((k, type(x).__name__ + ": " + str(x).replace(e[0], "<PREFIX>")[:120]))
print("kill points %d | rerun failed or differs from an uninterrupted deploy: %d" % (k - 1, len(bad)))
for b in bad[:6]: print("  ", b)
print("== another umask (same inputs)")
for um in (0o022, 0o077, 0o002):
    os.umask(um); e = env(); run(e); got = tree(e[0])
    diff = {p: (oct(want[p][1]), oct(got[p][1])) for p in want if want[p][1] != got[p][1]}
    print("umask %s: modes differing from the umask 022 tree: %d %s" % (oct(um), len(diff), dict(list(sorted(diff.items()))[:4])))
