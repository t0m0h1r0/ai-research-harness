# E: M5 draft 0.5 (issue 23 comment 7274916105) — size of the evidence bundle and behaviour of the redaction step.
# Run in an empty directory; TOOL = a checkout of the harness; M5C = region C's bash saved to a file.
git clone -q https://github.com/t0m0h1r0/basilisk-cupy.git srv/research && git clone -q https://github.com/t0m0h1r0/ai-research-harness.git srv/harness
{ find srv -xdev -printf '%p %u %g %m %s\n'; find srv -xdev -type f ! -name record.json -exec sha256sum {} +; } | sed 's#^\(.* \)\?srv#&#' | sort > one.txt; wc -lc one.txt   # one role's two clones
# 7 roles x 5 snapshots (p2-before/after are empty on a fresh host: 3 x 7 is the lower figure) are concatenated and printed.
# The redaction script is the heredoc of region C ("<<'PY' || abort redact"), fed synthetic identifiers.
