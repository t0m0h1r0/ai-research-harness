"""E: PR 63 c1f4acd — the DEFAULT wiring: the command line on the real "/" (read-only here) with a state-keeping fake
systemctl bound over the real one. sandbox2.sh only."""
import json, os, subprocess, sys
assert os.statvfs("/").f_flag & os.ST_RDONLY
sys.path.insert(0, ".")
import tests.test_admin as T
def fake(disable_works=True, hang=False):
    open("/mnt/state", "w").write("enabled\n"); open("/mnt/calls", "w").close()
    body = ['#!/bin/sh', 'echo "$*" >> /mnt/calls']
    if hang: body.append('[ "$1" = disable ] && exec sleep 600')
    body += ['case "$1" in', ' disable) ' + ('echo disabled > /mnt/state' if disable_works else 'exit 1') + ' ;;',
             ' is-enabled) cat /mnt/state ;;', ' is-active) grep -q ^enabled /mnt/state && echo active || echo inactive ;;', 'esac', 'exit 0']
    open("/mnt/fake", "w").write("\n".join(body) + "\n")
def run(label, argv, timeout=60, **w):
    fake(**w)
    try:
        p = subprocess.run([sys.executable, "-m", "arh", "deploy", "--profile", T.PROFILE, "--system"] + argv, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        print("%-52s does not return within %ss (timer %s)" % (label, timeout, open("/mnt/state").read().strip())); return
    try: d = json.loads(p.stdout)
    except ValueError: d = {}; print(p.stderr[-300:])
    print("%-52s exit %s step %-9s report timer %s | fake timer %-8s calls %s" % (label, p.returncode, d.get("failed_step"),
        {k: (d.get("timer") or {}).get(k) for k in ("ok", "state", "active")}, open("/mnt/state").read().strip(), len(open("/mnt/calls").read().split("\n")) - 1))
run("--apply, doctor on (fails here)", ["--apply", "--offline"] if False else ["--apply"])
run("--apply --skip-doctor (write fails: read-only /)", ["--apply", "--skip-doctor"])
run("--apply, disable fails", ["--apply", "--skip-doctor"], disable_works=False)
run("without --apply (dry-run)", ["--skip-doctor"])
run("--apply --dry-run", ["--apply", "--dry-run", "--skip-doctor"])
run("--apply --local <missing file>", ["--apply", "--skip-doctor", "--local", "/mnt/none.toml"])
run("--apply, disable hangs", ["--apply", "--skip-doctor"], hang=True, timeout=20)
