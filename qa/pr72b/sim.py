"""E: PR 72 v0.2 — the fixed rule (one-sided exact permutation of daily W1, p <= 0.05) with NO efficiency effect:
iid days; autocorrelated days (AR(1) in log); a drift; less work in the test days (ratio inside the 2/3 .. 1.5 gate)."""
import itertools, numpy as np
rng = np.random.default_rng(3); N = 40000
def rate(nb, nt, cv=0.1, rho=0.0, drift=0.0, work=1.0):
    n = nb + nt
    e = rng.standard_normal((N, n))
    x = e.copy()
    for k in range(1, n):
        x[:, k] = rho * x[:, k - 1] + np.sqrt(1 - rho ** 2) * e[:, k]
    y = np.exp(cv * x + drift * np.arange(n))
    y[:, nb:] *= work
    idx = np.array(list(itertools.combinations(range(n), nt)))
    means = y[:, idx].mean(axis=2)
    obs = y[:, nb:].mean(axis=1)
    p = (means <= obs[:, None] * (1 + 1e-12)).mean(axis=1)
    return (p <= 0.05).mean()
for nb, nt in ((4, 3), (6, 3), (8, 4)):
    print("%dx%d: iid %.3f | AR rho 0.5 %.3f | rho 0.8 %.3f | drift -5%%/day %.2f | work x0.7, cv 10%% %.2f, cv 30%% %.2f" % (
        nb, nt, rate(nb, nt), rate(nb, nt, rho=0.5), rate(nb, nt, rho=0.8), rate(nb, nt, drift=-0.05), rate(nb, nt, work=0.7), rate(nb, nt, cv=0.3, work=0.7)))
