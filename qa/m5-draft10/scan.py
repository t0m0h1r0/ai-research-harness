"""E: M5 draft 0.10 — regions A1-A4: syntax, and every variable / function a region uses is defined in it or carried over."""
import re, subprocess, sys
t = open(sys.argv[1]).read()
blocks = re.findall(r"```bash\n(.*?)```", t, re.S); A = blocks[:4]
print("bash blocks", len(blocks))
for i, b in enumerate(blocks):
    open("b%d.sh" % i, "w").write(b.replace("K=<番号>", "K=1"))
    r = subprocess.run(["bash", "-n", "b%d.sh" % i], capture_output=True, text=True)
    if r.returncode: print("block", i, "syntax", r.stderr[:200])
funcdef = lambda s: set(re.findall(r"^\s*([A-Za-z_]\w*)\(\)\s*\{", s, re.M)) | set(re.findall(r";\s*([A-Za-z_]\w*)\(\)\s*\{", s))
allf = set().union(*(funcdef(b) for b in A))
carried_v, carried_f = set(), set()
for i, b in enumerate(A, 1):
    nc = "\n".join(l for l in b.splitlines() if not l.lstrip().startswith("#"))
    # strings handed to python are not shell
    sh = re.sub(r"<<'(\w+)'.*?\n\1\n", "\n", nc, flags=re.S)
    assigned = set(re.findall(r"(?:^|[;&|(]\s*|\s)([A-Za-z_]\w*)=", sh, re.M)) | set(re.findall(r"\bfor\s+(\w+)\s+in\b", sh)) | set(re.findall(r"\bread\s+(?:-r\s+)?(\w+)", sh))
    assigned |= {v for m in re.findall(r"\blocal\s+([^;\n]+)", sh) for v in re.findall(r"\b([A-Za-z_]\w*)\b", m)}
    used = set(re.findall(r"(?<!\\)\$\{?!?([A-Za-z_]\w*)", sh))
    missing = sorted(used - assigned - (carried_v if i > 1 else set()) - {"SECONDS", "PATH", "HOME", "PIPESTATUS", "ARH_JOB_OUTPUT", "ID", "VERSION_ID", "BASH_REMATCH"})
    here_f = funcdef(b); calls = {f for f in allf if re.search(r"(?:^|[;&|(]\s*|\$\(\s*|\bdo\s+|\bthen\s+|\bif\s+|\"\$\()%s(?:\s|\)|$)" % f, sh, re.M) or re.search(r"\$%s\b" % f, "")}
    calls |= {f for f in allf if re.search(r"wait_end\s+%s\b|jst\s+%s\b" % (f, f), sh)}
    missf = sorted(calls - here_f - (carried_f if i > 1 else set()))
    print("A%d: lines %d | variables used but neither set here nor carried: %s | functions called but neither defined here nor carried: %s" % (i, len(b.splitlines()), missing, missf))
    m = re.search(r"for v in ([^;]+); do if \[ -n", b)
    if m: carried_v = set(m.group(1).split()) | {"WORK", "OBS", "ST", "RT", "CF"}
    m = re.search(r"for f in ([^;]+); do if declare -F", b)
    if m: carried_f = set(m.group(1).split()) | {"abort"}
