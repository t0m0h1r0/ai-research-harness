"""E (QA): remove each validation rule of arh/config.py (2e7f69b) one at a time and run the tests.
Usage: python mutate.py <tree> <scratch>"""
import os, re, shutil, subprocess, sys
F = "arh/config.py"
src = open(os.path.join(sys.argv[1], F)).read()
M = []
for line in src.splitlines():                       # every leak pattern
    m = re.match(r'\s+\(re\.compile\(r".*"\), "(.*)"\),$', line)
    if m: M.append((line + "\n", "", "leak pattern removed: " + m.group(1) + (" (" + str(sum(1 for x in M if m.group(1) in x[2]) + 1) + ")")))
def err(sub, what):
    hits = [l for l in src.splitlines() if sub in l]
    assert len(hits) == 1, (sub, len(hits))
    l = hits[0]; M.append((l, l[:len(l) - len(l.lstrip())] + "pass", what))
err('errors.append(f"{k}: 未知の項目")' if src.count('errors.append(f"{k}: 未知の項目")') == 1 else 'errors.append(f"{path}.{k}: 未知の項目")', "unknown key in a table allowed")
err('errors.append(f"{path}.{k}: 必須の項目が無い")', "missing required key allowed")
err('errors.append(f"{k}: 必須の表が無い")', "missing required table allowed")
err('errors.append(f"{k}: 1 つ以上の項目の表が要る")', "empty map table allowed")
err('errors.append(f"schema_version:', "other schema version allowed")
err('errors.append("project.rules_repo: repositories に無い")', "unknown rules_repo allowed")
err('errors.append(f"roles.{r}: 役割のキーは英小文字 1 字")', "long role key allowed")
err('errors.append(f"roles.{r}.runtime: runtimes に無い")', "unknown runtime allowed")
err('errors.append(f"roles.{r}: wake に heartbeat があるのに', "heartbeat wake without period allowed")
err('errors.append(f"roles.{r}.heartbeat: wake に heartbeat が無い")', "heartbeat period without wake allowed")
err('errors.append(f"roles.{r}.queue: 空', "empty queue allowed")
err('errors.append(f"roles.{r}.queue[{i}].repo: repositories に無い")', "unknown queue repo allowed")
err('errors.append(f"roles.{r}.gpu: resources.gpus が 0")', "gpu role without gpu allowed")
err('errors.append(f"audits.{a}.role: roles に無い")', "unknown audit role allowed")
err('errors += leak_findings(d, allow_home_paths=not public)', "no leak check at all")
for a, b, what in (('if f.type is int and isinstance(v, bool) or not', 'if not', "bool accepted as int"),
                   ('if v.lower() in MODEL_ALIASES or "[" in v:', 'if False:', "model alias check removed"),
                   ('_enum({"none"})),        # 代替', 'None),        # 代替', "any fallback allowed"),
                   ('yield from _walk_strings(k, f"{path}.<key>")', 'pass', "keys not leak-checked"),
                   ('errs = validate(merged, public=False)', 'errs = []', "merged config not validated"),
                   ('errs = validate(prof, public=True)', 'errs = validate(prof, public=False)', "profile validated as local"),
                   ('if "secrets" in local and any(', 'if False and any(', "secret values in local allowed"),
                   ('SCHEMA_VERSION = 1', 'SCHEMA_VERSION = 1  # no-op', "(control: no-op, must survive)")):
    M.append((a, b, what))
tree, scratch = sys.argv[1], sys.argv[2]
for i, (a, b, what) in enumerate(M):
    d = os.path.join(scratch, "k%d" % i); shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(tree, d, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    if src.count(a) != 1: print("SKIP(%d) %s" % (src.count(a), what)); continue
    open(os.path.join(d, F), "w").write(src.replace(a, b))
    r = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], cwd=d, capture_output=True, timeout=200)
    print("%-8s %s" % ("killed" if r.returncode else "SURVIVED", what), flush=True); shutil.rmtree(d)
