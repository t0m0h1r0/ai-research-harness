"""Read only repository templates or the verified, pinned installation."""
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent


def profile():
    compiled = HERE.parent / "shared/profile.json"
    if (HERE.parent / "REVISION").exists():
        hashes = (compiled.parent/"SHA256SUMS").read_text().splitlines()
        digest, = [line.split()[0] for line in hashes if line.endswith("  profile.json")]
        raw = compiled.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=digest:
            raise ValueError("profile drift")
        return json.loads(raw)
    sys.path.insert(0,str(HERE.parents[2]/"tools/ops"))
    from engine_profile import compile_team
    return compile_team()


TEAM = profile()
ROWS = TEAM["roles"]
TITLES = {r:row["title"].split(" ",1)[1] for r,row in ROWS.items()}
VERSION = hashlib.sha256(json.dumps(TEAM,sort_keys=True).encode()).hexdigest()


def prompt(role, task=""):
    # Lab receives no host files, credentials or unredacted project documents.
    return ROWS[role]["lab"]+"\n"+task
