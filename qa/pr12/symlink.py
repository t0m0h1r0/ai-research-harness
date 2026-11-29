"""E (QA): design 8.1 puts <state>/<r>/ under the judge user's ownership, and the privileged steps (unit '+') write
there. What the implementation (PR #30, 669b91d) does when that directory's owner has put symlinks in it. Temp dirs
only, run as one user. cwd = a tree of PR #30."""
import json, os, stat, sys, tempfile
sys.path.insert(0, ".")
from arh import dispatch as dp
t = tempfile.mkdtemp(); p = dp.Paths(os.path.join(t, "state")); victim = os.path.join(t, "victim"); os.makedirs(victim); os.chmod(victim, 0o755)
open(os.path.join(victim, "stream.jsonl"), "w").write("important\n")
dp.record_init(p, "a", 1e9)
out = os.path.join(p.state, "a", "out"); os.rmdir(out); os.symlink(victim, out)       # done by the directory's owner
dp.record_start(p, "a", "inv", 1e9)                                                  # the privileged step
print("1. 'out' replaced by a symlink: victim dir mode 0755 -> %s, victim/stream.jsonl now %d bytes"
      % (oct(stat.S_IMODE(os.stat(victim).st_mode)), os.path.getsize(os.path.join(victim, "stream.jsonl"))))
target = os.path.join(t, "other-file"); open(target, "w").write("important\n")
os.symlink(target, "%s.tmp-%d" % (p.role_record("a"), os.getpid()))
dp.write_json(p.role_record("a"), {"x": 1})
print("2. a symlink at the temporary name of record.json: the other file now begins with %r" % open(target).read()[:12])
