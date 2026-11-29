"""E (QA): mutations of the blob-reading path and the PNG raw checks (2749e50). Usage: python mutate.py <tree> <scratch>"""
import os, shutil, subprocess, sys
L = "arh/leakcheck.py"
M = [
 ('parents = _git(["rev-list", "--parents", "-n", "1", c], cwd).split()[1:] or [EMPTY_TREE]', 'parents = _git(["rev-list", "--parents", "-n", "1", c], cwd).split()[1:2] or [EMPTY_TREE]', "merge: first parent only"),
 ('or [EMPTY_TREE]', 'or []', "root commit not read"),
 ('if all(path in seen for seen in per_parent):', 'if True:', "merge: branch contents counted again"),
 ('if all(path in seen for seen in per_parent):', 'if False:', "merge: nothing inspected"),
 ('added = cur if added is None else added & cur', 'added = cur if added is None else added | cur', "merge: lines of any parent counted"),
 ('if seen[line] > oc[line]:', 'if not oc[line]:', "extra copies of an existing line ignored"),
 ('if seen[line] > oc[line]:', 'if True:', "every line counted as added"),
 ('raise CheckError("時間の上限を超えた（検査できない。通さない）")', 'return', "time limit never raises"),
 ('if size > MAX_BLOB_BYTES:', 'if False:', "blob size limit removed"),
 ('out.append(Finding(f"commit {short}:{shown}", "too-large-not-checked"))\n', 'pass\n', "too large blob passes silently"),
 ('_DEADLINE = time.monotonic() + a.timeout', '_DEADLINE = None', "time limit not set"),
 ('return b"\\0" in data[:8192] or data.startswith(PNG_SIG)\n\n\ndef _changed', 'return b"\\0" in data[:8192]\n\n\ndef _changed', "PNG not treated as binary by signature"),
 ('olds = [None if (o is not None and _is_binary(o)) else o for o in olds]', 'olds = olds', "binary old blob diffed as text"),
 ('or set(new_sha) == {"0"} or new_mode == "160000"', 'or set(new_sha) == {"0"}', "submodule not skipped"),
 ('out += [Finding(f"{where}:png-raw", r) for r in raw_rules]', 'pass', "PNG raw bytes not scanned"),
 ('return d.unused_data if d.eof else b', 'return b""', "bytes after the zlib stream ignored"),
 ('return texts, b"".join(raw) + _after_zlib(b"".join(idat))', 'return texts, _after_zlib(b"".join(idat))', "other chunks' raw bytes ignored"),
 ('b"sBIT", b"tIME", b"hIST"}', 'b"sBIT", b"tIME", b"hIST", b"sPLT"}', "sPLT allowed again"),
 ('if d.unconsumed_tail or not d.eof:', 'if False:', "inflate limit not enforced"),
 ('shown = namer.show(path, f"commit {short}:")', 'shown = path', "file name not checked"),
 ('MAX_FILE_BYTES = 20 << 20', 'MAX_FILE_BYTES = 20 << 20  # no-op', "(control: no-op, must survive)"),
]
tree, scratch = sys.argv[1], sys.argv[2]
for i, (a, b, what) in enumerate(M):
    d = os.path.join(scratch, "k%d" % i); shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(tree, d, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    s = open(os.path.join(d, L)).read()
    if s.count(a) != 1: print("SKIP(%d) %s" % (s.count(a), what)); continue
    open(os.path.join(d, L), "w").write(s.replace(a, b))
    try:
        r = subprocess.run([sys.executable, "-m", "unittest", "tests.test_leakcheck"], cwd=d, capture_output=True, timeout=200,
                           env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        st = "killed" if r.returncode else "SURVIVED"
    except subprocess.TimeoutExpired:
        st = "TIMEOUT"
    print("%-8s %s" % (st, what), flush=True); shutil.rmtree(d)
