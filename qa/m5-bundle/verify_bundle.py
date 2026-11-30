"""E: M5 — join the evidence parts and check both sha256 (plan 1.5, route b).
usage: verify_bundle.py FILE... (texts that contain the region C output and the region D outputs, e.g. issue comments).
Reads the lines between '=== M5 EVIDENCE PART k/n BEGIN ===' and '... END ==='; checks part_sha256, evidence_b64_sha256
(one line, newlines removed) and evidence_redacted_sha256 (after base64 -d | gunzip); writes the decoded bundle."""
import base64, gzip, hashlib, re, sys
text = "\n".join(open(f, encoding="utf-8").read().replace("\r", "") for f in sys.argv[1:])
want_b64 = set(re.findall(r"evidence_b64_sha256=([0-9a-f]{64})", text)); want_red = set(re.findall(r"evidence_redacted_sha256=([0-9a-f]{64})", text))
nparts = set(re.findall(r"parts=(\d+)", text))
parts = {}
for m in re.finditer(r"=== M5 EVIDENCE PART (\d+)/(\d+) BEGIN ===\n(.*?)\n=== M5 EVIDENCE PART \1/\2 END ===(?:\n+part_sha256=([0-9a-f]{64}))?", text, re.S):
    k, n, body, ps = int(m.group(1)), int(m.group(2)), "".join(m.group(3).split()), m.group(4)
    ok = ps is not None and hashlib.sha256(body.encode()).hexdigest() == ps
    print("part %d/%d: %d chars, part_sha256 %s" % (k, n, len(body), "match" if ok else ("MISMATCH" if ps else "absent")))
    if k in parts and parts[k] != body: print("part %d appears twice with different contents" % k); sys.exit(1)
    parts[k] = body
print("region C announced: b64 sha %d value(s), redacted sha %d, parts=%s" % (len(want_b64), len(want_red), sorted(nparts)))
if len(want_b64) != 1 or len(want_red) != 1 or len(nparts) != 1: print("RESULT: cannot verify (region C lines missing or ambiguous)"); sys.exit(1)
n = int(next(iter(nparts)))
if sorted(parts) != list(range(1, n + 1)): print("RESULT: parts missing", sorted(set(range(1, n + 1)) - set(parts))); sys.exit(1)
b64 = "".join(parts[k] for k in range(1, n + 1))
h1 = hashlib.sha256(b64.encode()).hexdigest(); print("evidence_b64_sha256:", "MATCH" if h1 in want_b64 else "MISMATCH")
if h1 not in want_b64: sys.exit(1)
red = gzip.decompress(base64.b64decode(b64, validate=True))
h2 = hashlib.sha256(red).hexdigest(); print("evidence_redacted_sha256:", "MATCH" if h2 in want_red else "MISMATCH", "| bytes", len(red))
open("bundle.txt", "wb").write(red)
sys.exit(0 if h2 in want_red else 1)
