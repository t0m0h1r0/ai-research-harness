"""Read-only comparison with the dated decisions recorded on issue 353."""
import datetime as dt
import json
from pathlib import Path
import sys
import tomllib

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_profile

PROFILE = Path(__file__).resolve().parents[2]/"profiles/basilisk-cupy"
UNTIL = dt.datetime.fromisoformat("2027-01-07T00:00:00+09:00")


def audit(now, profile=PROFILE):
    if now.utcoffset() is None:
        raise ValueError("timezone required")
    src = tomllib.loads((profile/"project.toml").read_text())
    team = engine_profile.compile_team()
    observed = {k: src["plan"][k] for k in ("stop","five_hour")}
    observed.update({a["alias"]:a["limit"] for a in team["agents"].values()})
    if observed != dict(stop=99,five_hour=98,opus=8,sonnet=10,fable=1):
        raise ValueError("reconcile with decisions before changing the reference")
    if team["agents"]["final"]["alias"]!="fable":
        raise ValueError("final review changed")
    for name, agent in team["agents"].items():
        if sum(row["caps"].get(name,0) for row in team["roles"].values())>agent["limit"]:
            raise ValueError("oversubscribed allocation")
    active = now < UNTIL
    return dict(permanent=observed, final="fable",
                configured_heavy=src["plan"]["heavy_runs"],
                temporary=dict(until=UNTIL.isoformat(), heavy=15, core_hours=192, GB=40)
                if active else None, missing_expiry_in_planner=active,
                codex={r:v["codex"] for r,v in team["roles"].items()})


if __name__=="__main__":
    print(json.dumps(audit(dt.datetime.now(dt.timezone.utc)),sort_keys=True))
