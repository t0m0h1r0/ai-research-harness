"""E: safety conditions of PR 44 broken one at a time; the two test files run inside sandbox2.sh (real "/" read-only).
"tried to write the real /" = the run printed a read-only file system error."""
import os, shutil, subprocess, sys
repo, here = sys.argv[1], os.path.dirname(os.path.abspath(__file__))
D, A, Ts = "arh/deploy.py", "arh/admin.py", "tests/test_deploy_system.py"
CASES = [
    ("--system writes without --apply", D, "dry_run = dry_run or not apply", "dry_run = dry_run"),
    ("no root check for the real /", D, 'if apply and system_root == "/" and os.geteuid() != 0:', "if False:"),
    ("overlap check dropped", D, '        probs = system_overlaps(items, prefix, claude_home, homes)\n', '        probs = []\n'),
    ("a protected place inside a planned item not seen", D, ' or q.startswith(real.rstrip("/") + "/"):', ":"),
    ("live sessions not protected", D, '                protected.append(("生きているセッションの作業の場所", e.cwd))', "                pass"),
    ("existing system directories taken into the plan", D, "            if system and os.path.isdir(p):\n                break", "            if False:\n                break"),
    ("role homes planned on the real machine", D, "        if not system:   #", "        if True:   #"),
    ("deploy() ignores system_root (writes the real /)", D, "        prefix = system_root\n", '        prefix = "/"\n'),
    ("interpreter resolved again in the trust stage (not once)", A, "    exe = python      # run_admin", "    exe = real_python(python)      # run_admin"),
    ("library directories not checked", A, "    for d in dirs:   # ", "    for d in []:   # "),
    (".pth files not checked", A, 'if n.endswith(".pth"):', "if False:"),
    ("workdirs not handed to the roles", A, '        out.append((os.path.join(wr, cfg["roles"][r]["workdir"]), "dir", role_user(r), 0o700))', "        pass"),
    ("deploy.root's parents not checked", A, ' + _parents_safe(sysx, cfg["deploy"]["root"])', ""),
    ("the test net's own judgment broken (_inside always true)", Ts, "    rp = os.path.realpath(os.path.dirname(p) if not os.path.exists(p) else p)\n", "    return True\n"),
    ("the net not started (setUpModule)", Ts, "        n.start()\n", "        pass\n"),
    ("homes not compared by their real path", D, "            if _real(h) != h:", "            if False:"),
    ("missing ~/.claude accepted", D, "    if not os.path.isdir(_real(claude_home)):", "    if False:"),
    ("version-less interpreter accepted", A, "    if not dirs:   #", "    if False:   #"),
    ("standard library tree not walked", A, "        bad += _stdlib_bad(dirs[0], uid)", "        pass"),
    ("link targets' place not checked", A, "                    if ps.st_uid != uid or ps.st_mode & 0o022:", "                    if False:"),
    ("library's parents not checked", A, '        bad += [f"解釈系の標準ライブラリの上の階層 {x}" for x in _parents_real(dirs[0], uid)]', "        pass"),
    ("zip before the library not checked", A, "            if stat.S_ISLNK(zs.st_mode) or zs.st_uid != uid or zs.st_mode & 0o022:", "            if False:"),
    ("directory links in the library accepted", A, "                    if stat.S_ISDIR(s_.st_mode):   #", "                    if False:   #"),
    ("control: no change", A, "ADMIN_GROUPS = {", "ADMIN_GROUPS = {"),
]
for name, f, a, b in CASES:
    d = os.path.join(here, "m"); shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(repo, d, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    p = os.path.join(d, f); s = open(p).read(); assert s.count(a) == 1, (name, s.count(a)); open(p, "w").write(s.replace(a, b))
    r = subprocess.run([os.path.join(here, "sandbox2.sh"), d, "python3", "-m", "unittest", "tests.test_admin", "tests.test_deploy_system"],
                       capture_output=True, text=True, timeout=300)
    o = r.stdout + r.stderr
    ro = sorted({l.strip()[:110] for l in o.splitlines() if ("Read-only file system" in l or "読み込み専用" in l)})
    ex = next((l for l in r.stdout.splitlines() if l.startswith("--- exit")), "?")
    print("%-9s %-60s (%s)" % ("SURVIVED" if "OK" in o.splitlines() else "killed", name, ex), flush=True)
    for l in ro[:3]:
        print("          tried to write the real / :", l)
shutil.rmtree(os.path.join(here, "m"), ignore_errors=True)
