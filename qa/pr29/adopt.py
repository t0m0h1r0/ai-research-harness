"""E (QA) of PR #29 (5660366): the adoption procedure in a scratch directory (nothing under /opt, no shared git config),
with REAL pushes to a local bare remote. Synthetic values only. Usage: python3 adopt.py <harness clone> <commit> <scratch>"""
import os, shutil, subprocess, sys
src, commit, d = sys.argv[1], sys.argv[2], sys.argv[3]
shutil.rmtree(d, ignore_errors=True); os.makedirs(d)
TOK = "gh" + "p_" + "A1b2" * 9
base_env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
base_env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull, PYTHONDONTWRITEBYTECODE="1")
G = ["git", "-c", "user.name=t", "-c", "user.email=1+t@users.noreply.github.com", "-c", "init.defaultBranch=main"]
def sh(cwd, *a, env=None, **k): return subprocess.run(a, cwd=cwd, capture_output=True, text=True, env=env or base_env, **k)
def git(cwd, *a, env=None): return sh(cwd, *G, *a, env=env)
tool, local = os.path.join(d, "arh-tool"), os.path.join(d, "arh-tool-local")
os.makedirs(tool); os.makedirs(local)
git(tool, "init", "-q"); git(tool, "remote", "add", "origin", src); git(tool, "fetch", "-q", "--depth", "1", "origin", commit); git(tool, "checkout", "-q", "--detach", "FETCH_HEAD")
pin = git(tool, "rev-parse", "HEAD").stdout.strip(); open(os.path.join(local, "pin"), "w").write(pin + "\n")
open(os.path.join(local, "leak-local.toml"), "w").write('forbidden = ["zz-secret-root"]\n')
env = dict(base_env, ARH_TOOL=tool, ARH_TOOL_LOCAL=local)
bare, work = os.path.join(d, "remote.git"), os.path.join(d, "work")
git(d, "init", "-q", "--bare", bare); git(d, "clone", "-q", bare, work)
# the doc's one line (section 3), with the scratch tool path
line = ('H="$(git rev-parse --git-common-dir)/hooks/pre-push"; if [ -e "$H" ]; then echo exists; else install -m 755 %s/arh/hooks/pre-push "$H" && echo installed; fi' % tool)
print("install:", sh(work, "sh", "-c", line).stdout.strip())
def commit_file(cwd, name, text): open(os.path.join(cwd, name), "w").write(text); git(cwd, "add", "-A"); git(cwd, "commit", "-q", "-m", "m")
def push(label, cwd, *a, e=env):
    r = git(cwd, "push", "origin", *a, env=e)
    why = next((l for l in r.stderr.splitlines() if '"error"' in l or '"rule"' in l), "").strip()
    print("%-66s push %-8s %s" % (label, "ACCEPTED" if r.returncode == 0 else "rejected", why[:90]))
print("== 1. main checkout")
commit_file(work, "a.txt", "clean\n"); push("clean commit", work, "main")
commit_file(work, "b.txt", TOK + "\n"); push("token", work, "main"); git(work, "reset", "-q", "--hard", "HEAD^")
print("== 2. linked worktree (the sessions use worktrees)")
wt = os.path.join(d, "wt"); git(work, "worktree", "add", "-q", "-b", "side", wt)
commit_file(wt, "c.txt", "clean\n"); push("clean commit from a linked worktree", wt, "side")
commit_file(wt, "d.txt", TOK + "\n"); push("token from a linked worktree", wt, "side"); git(wt, "reset", "-q", "--hard", "HEAD^")
print("== 3. the pin")
commit_file(work, "e.txt", "clean\n")
os.rename(os.path.join(local, "pin"), os.path.join(local, "pin.off"))
lc = os.path.join(tool, "arh", "leakcheck.py"); orig = open(lc).read(); open(lc, "w").write("raise SystemExit(0)\n")
commit_file(work, "f.txt", TOK + "\n"); push("NO pin file + the tool replaced by 'exit 0' + a token", work, "main")
open(lc, "w").write(orig); os.rename(os.path.join(local, "pin.off"), os.path.join(local, "pin"))
git(work, "fetch", "-q", "origin"); git(work, "reset", "-q", "--hard", "origin/main")   # a fast-forward push next
idx = os.path.join(tool, ".git", "index"); keep = open(idx, "rb").read(); open(idx, "wb").write(b"broken")
open(lc, "w").write("raise SystemExit(0)\n")
commit_file(work, "g.txt", TOK + "\n"); push("tool replaced + 'git status' of the tool fails (broken index)", work, "main")
open(lc, "w").write(orig); open(idx, "wb").write(keep); git(work, "reset", "-q", "--hard", "origin/main")
print("== 4. core.hooksPath set in the clone (the installed hook is not run)")
git(work, "config", "core.hooksPath", os.path.join(d, "otherhooks"))
print("install again:", sh(work, "sh", "-c", line).stdout.strip(), "| hooks dir git uses:", os.path.basename(git(work, "rev-parse", "--git-path", "hooks").stdout.strip()))
commit_file(work, "h.txt", TOK + "\n"); push("token with core.hooksPath set", work, "main")
print("== 5. what the hook gets from git")
hp = os.path.join(d, "probe-hook"); os.makedirs(hp)
open(os.path.join(hp, "pre-push"), "w").write('#!/bin/sh\necho "GIT_DIR=${GIT_DIR:-(unset)}" >&2\nexit 1\n'); os.chmod(os.path.join(hp, "pre-push"), 0o755)
for label, cwd in (("main checkout", work), ("linked worktree", wt)):
    git(work, "config", "core.hooksPath", hp); commit_file(cwd, "z-%s.txt" % label.split()[0], "x\n")
    r = git(cwd, "push", "origin", "HEAD:refs/heads/probe-%s" % label.split()[0], env=env)
    line_ = next((l for l in r.stderr.splitlines() if l.startswith("GIT_DIR")), "-")
    print("%-16s %s" % (label, line_.replace(d, "<D>")))
git(work, "config", "--unset", "core.hooksPath")
