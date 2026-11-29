"""E (QA) of PR #33 (6e49c87): the document's own one-liners (section 3 and 4), with /opt replaced by a scratch copy of
the tool and a fake gh that only records that it was called. Synthetic values only.
Usage: python3 -I doclines.py <harness clone> <commit> <scratch>"""
import os, re, shutil, subprocess, sys
src, commit, d = sys.argv[1], sys.argv[2], sys.argv[3]
shutil.rmtree(d, ignore_errors=True); os.makedirs(d)
TOK = "gh" + "p_" + "A1b2" * 9
env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
env.update(GIT_CONFIG_SYSTEM=os.devnull, GIT_CONFIG_GLOBAL=os.path.join(d, "gitconfig"))
open(os.path.join(d, "gitconfig"), "w").write("")
tool, local = os.path.join(d, "arh-tool"), os.path.join(d, "arh-tool-local"); os.makedirs(local)
def run(cwd, *a): return subprocess.run(a, cwd=cwd, capture_output=True, text=True, env=env)
run(d, "git", "clone", "-q", src, tool); run(tool, "git", "fetch", "-q", "origin", commit); run(tool, "git", "checkout", "-q", "--detach", commit)
open(os.path.join(local, "leak-local.toml"), "w").write('forbidden = ["zz-secret-root"]\n')
doc = open(os.path.join(tool, "docs", "adoption-current-host.md"), encoding="utf-8").read()
blocks = lambda sec, end: re.findall(r"```sh\n(.*?)\n```", doc[doc.index(sec):doc.index(end)], re.S)
sub = lambda s: s.replace("/opt/arh-tool-local/", local + "/").replace("/opt/arh-tool/", tool + "/")
install = sub(blocks("## 3.", "## 4.")[0])
post = [sub(b) for b in blocks("## 4.", "## 5.")]
bindir = os.path.join(d, "bin"); os.makedirs(bindir)
open(os.path.join(bindir, "gh"), "w").write('#!/bin/sh\necho called >> "%s/gh.log"\n' % d); os.chmod(os.path.join(bindir, "gh"), 0o755)
env["PATH"] = bindir + os.pathsep + env["PATH"]
print("== section 3: the install line")
def clone(name):
    r = os.path.join(d, name); run(d, "git", "init", "-q", r); return r
def inst(label, setup, cwd=None):
    r = clone("r%d" % len(os.listdir(d))); setup(r); out = run(cwd(r) if cwd else r, "sh", "-c", install).stdout.strip()
    print("%-44s installed=%-5s %s" % (label, os.path.exists(os.path.join(r, ".git", "hooks", "pre-push")), out[:40]))
    open(os.path.join(d, "gitconfig"), "w").write("")
inst("no core.hooksPath (control)", lambda r: None)
inst("core.hooksPath in the clone", lambda r: run(r, "git", "config", "core.hooksPath", "/nowhere"))
inst("core.hooksPath in the global config", lambda r: run(r, "git", "config", "--global", "core.hooksPath", "/nowhere"))
inst("core.hooksPath set to an empty string", lambda r: run(r, "git", "config", "core.hooksPath", ""))
def sd(r): os.makedirs(os.path.join(r, "x", "y")); return os.path.join(r, "x", "y")
inst("run from a subdirectory", lambda r: None, cwd=sd)
print("== section 4: the posting lines (gh is a fake)")
work = clone("post"); log = os.path.join(d, "gh.log")
def post_case(label, line, title, body):
    open(os.path.join(work, "本文.md"), "w", encoding="utf-8").write(body + "\n")
    if os.path.exists(log): os.remove(log)
    line = line.replace('T="題名"', "T='%s'" % title).replace("<番号>", "1")
    p = run(work, "sh", "-c", line)
    print("%-52s gh called=%-5s exit %d" % (label, os.path.exists(log), p.returncode))
create = next(b for b in post if "gh pr create --title" in b); comment = next(b for b in post if "gh issue comment" in b)
post_case("create: clean title and body (control)", create, "ordinary title", "ordinary body")
post_case("create: synthetic token in the title", create, "t " + TOK, "ordinary body")
post_case("create: synthetic token in the body", create, "ordinary title", TOK)
post_case("create: forbidden local value in the title", create, "see zz-secret-root", "ordinary body")
post_case("create: title that starts with '-'", create, "-n", "ordinary body")
post_case("comment: synthetic token in the body", comment, "-", TOK)
os.remove(os.path.join(local, "leak-local.toml"))
post_case("comment: the local list is missing", comment, "-", "ordinary body")
