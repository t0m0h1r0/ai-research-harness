"""E (QA): mutations for PR #39. Usage: python3 mutate.py <tree> <scratch>"""
import os, shutil, subprocess, sys
D, P = "arh/dispatch.py", "arh/deploy.py"
M = [
 (P, 'DENY_BASH + DENY_LAUNCH_TOOLS + DENY_SKILLS', 'DENY_BASH', "role deny: launch tools and skills removed"),
 (P, '"mcp__claude-code-remote"]', ']', "role deny: remote MCP server removed"),
 (P, 'DENY_SKILLS = ["Skill(loop)", "Skill(schedule)"]', 'DENY_SKILLS = ["Skill(loop)"]', "role deny: schedule skill removed"),
 (P, 'if it.kind == "init":\n        # 既にある記録', 'if False:\n        # 既にある記録', "initial record compared again"),
 (P, 'Item("file", os.path.join(state, "locks", "gpu"), 0o644, b"", "GPU の排他"),', '', "gpu lock not deployed"),
 (D, 'if held is None:', 'if False:', "missing role lock not unknown"),
 (D, 'with try_lock(paths.lock(f"role-{r}"), wait=LOCK_WAIT) as got:\n        if not got:\n            print', 'with try_lock(paths.lock(f"role-{r}")) as got:\n        if not got:\n            print', "body does not wait for the probe"),
 (D, 'if busy >= BUSY_REPORT_AFTER:', 'if False:', "repeated 75 never unknown"),
 (D, '{**before, "busy_count": busy}', 'before', "75 not counted"),
 (P, 'if stat.S_IMODE(st.st_mode) != it.mode:\n            return CONFLICT, f"権限が違う（{oct(stat.S_IMODE(st.st_mode))}、期待 {oct(it.mode)}）"\n        return SAME, ""\n    with', 'if False:\n            return CONFLICT, ""\n        return SAME, ""\n    with', "initial record mode not checked"),
 (P, 'if it.kind == "init" and os.path.exists(', 'if False and os.path.exists(', "lost record recreated"),
 (D, 'if not os.path.isfile(paths.lock("dispatch")) and not dry_run:', 'if False:', "missing dispatch lock not refused"),
 (D, 'LOCK_BUSY = 75 ', 'LOCK_BUSY = 75  ', "(control: no-op, must survive)"),
]
tree, scratch = sys.argv[1], sys.argv[2]
for i, (f, a, b, what) in enumerate(M):
    d = os.path.join(scratch, "k%d" % i); shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(tree, d, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    s = open(os.path.join(d, f)).read()
    if s.count(a) != 1: print("SKIP(%d) %s" % (s.count(a), what)); continue
    open(os.path.join(d, f), "w").write(s.replace(a, b))
    r = subprocess.run([sys.executable, "-m", "unittest", "tests.test_dispatch", "tests.test_deploy"], cwd=d, capture_output=True, timeout=300)
    print("%-8s %s" % ("killed" if r.returncode else "SURVIVED", what), flush=True); shutil.rmtree(d)
