"""E (QA) of PR #21 (cfe262d): busy after an error, around the stale threshold and with other record shapes.
Synthetic records. cwd = the PR's tree."""
import datetime as dt, sys
sys.path.insert(0, ".")
from arh import sessionstate as ss
from tests.test_sessionstate import Home, NOW, ok, rate_limit, api_error, user
iso = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
def one(label, records, status="busy", su=NOW - 60):
    h = Home(); h.add("[A]", records, status=status, status_ts=iso(su)); r = h.one(); h.tmp.cleanup()
    print("%-58s %-12s attention=%s" % (label, r.state, r.needs_attention))
T = lambda ago: iso(NOW - ago)
for what, err in (("rate limit", lambda t: rate_limit(t, NOW - 100)), ("other API error", api_error)):
    for ago in (7200, 7201, 86400):
        one("%s, then user record %d s ago, busy" % (what, ago), [ok(T(90000)), err(T(89000)), user(T(ago))])
    one("%s, then user record with no readable time" % what, [ok(T(90000)), err(T(89000)), user("not-a-time")])
    one("%s is last, busy updated 1 min ago, error 1 day old" % what, [ok(T(90000)), err(T(89000))])
one("rate limit, user record in the future (+1 h)", [ok(T(9000)), rate_limit(T(8000), NOW - 100), user(T(-3600))])
