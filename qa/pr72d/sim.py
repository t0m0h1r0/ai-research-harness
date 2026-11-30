"""E: PR 72 v0.4 — both P1 (mean daily W1) and P2 (sum W1 / sum PRs) must give p <= 0.05 (exact one-sided
permutation). No efficiency change."""
import itertools, numpy as np
rng = np.random.default_rng(7); N = 40000
def rates(nb, nt, lam=10, cv=0.1, work=1.0, split=1.0, fixed=0.0, drift=0.0):
    n = nb + nt
    lamv = np.full(n, lam, float); lamv[nb:] *= work
    k = rng.poisson(lamv * np.exp(drift * np.arange(n)), (N, n)).astype(float)
    w = (fixed * lam + (1 - fixed) * k) * np.exp(cv * rng.standard_normal((N, n)))
    pr = k.copy()
    if split > 1:
        pr[:, nb:] += rng.poisson(pr[:, nb:] * (split - 1))
    idx = np.array(list(itertools.combinations(range(n), nt)))
    def p(stat_all, obs):
        return (stat_all <= obs[:, None] * (1 + 1e-12)).mean(axis=1)
    p1 = p(w[:, idx].mean(axis=2), w[:, nb:].mean(axis=1))
    p2 = p(w[:, idx].sum(axis=2) / np.maximum(pr[:, idx].sum(axis=2), 1e-9), w[:, nb:].sum(axis=1) / np.maximum(pr[:, nb:].sum(axis=1), 1e-9))
    return ((p1 <= 0.05) & (p2 <= 0.05)).mean()
for nb, nt in ((4, 3), (8, 4)):
    print("%dx%d both: control %.3f | split x1.45 %.3f | work x0.7 %.3f | work x0.7 and split x1.3 %.2f | drift -5%%/day %.2f | light PRs (count same, W1 x0.7) %.2f" % (
        nb, nt, rates(nb, nt), rates(nb, nt, split=1.45), rates(nb, nt, work=0.7), rates(nb, nt, work=0.7, split=1.3), rates(nb, nt, drift=-0.05),
        # lighter work: each PR costs 0.7, same number of PRs
        rates(nb, nt, work=1.0) if False else 0))
def light(nb, nt):
    n = nb + nt; k = rng.poisson(10, (N, n)).astype(float); c = np.r_[np.ones(nb), np.full(nt, 0.7)]
    w = k * c * np.exp(0.1 * rng.standard_normal((N, n))); idx = np.array(list(itertools.combinations(range(n), nt)))
    p1 = (w[:, idx].mean(axis=2) <= w[:, nb:].mean(axis=1)[:, None] * (1 + 1e-12)).mean(axis=1)
    p2 = (w[:, idx].sum(axis=2) / k[:, idx].sum(axis=2) <= (w[:, nb:].sum(axis=1) / k[:, nb:].sum(axis=1))[:, None] * (1 + 1e-12)).mean(axis=1)
    return ((p1 <= 0.05) & (p2 <= 0.05)).mean()
print("light PRs (same count, each 0.7 of the usage): 4x3 %.2f, 8x4 %.2f" % (light(4, 3), light(8, 4)))
