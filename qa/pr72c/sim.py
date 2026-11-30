"""E: PR 72 v0.3 — the primary rule (exact one-sided permutation of sum W1 / sum merged PRs, p <= 0.05) with NO
efficiency change: control; a fixed daily overhead share and more work (PR ratio inside the 1.5 gate); the same work
split into more PRs; PRs merged a day after their W1 was spent."""
import itertools, numpy as np
rng = np.random.default_rng(5); N = 40000
def rate(nb, nt, lam=10, cv=0.1, fixed=0.0, work=1.0, split=1.0, lag=False):
    n = nb + nt
    lamv = np.full(n + 1, lam, float); lamv[nb + 1:] *= work
    k = rng.poisson(lamv, (N, n + 1)).astype(float)
    w = (fixed * lam + (1 - fixed) * k) * np.exp(cv * rng.standard_normal((N, n + 1)))
    pr = (k[:, :-1] if lag else k[:, 1:]).copy(); w = w[:, 1:]
    pr[:, nb:] = rng.poisson(pr[:, nb:] * (split - 1)) + pr[:, nb:] if split > 1 else pr[:, nb:]
    idx = np.array(list(itertools.combinations(range(n), nt)))
    ratio = w[:, idx].sum(axis=2) / np.maximum(pr[:, idx].sum(axis=2), 1e-9)
    obs = w[:, nb:].sum(axis=1) / np.maximum(pr[:, nb:].sum(axis=1), 1e-9)
    return ((ratio <= obs[:, None] * (1 + 1e-12)).mean(axis=1) <= 0.05).mean()
for nb, nt in ((4, 3), (8, 4)):
    print("%dx%d control %.3f | work x1.4, fixed share 0.3/0.5/0.7: %.2f %.2f %.2f | PRs split x1.3, x1.45: %.2f %.2f | merge lag 1 day %.3f" % (
        nb, nt, rate(nb, nt), rate(nb, nt, work=1.4, fixed=0.3), rate(nb, nt, work=1.4, fixed=0.5), rate(nb, nt, work=1.4, fixed=0.7),
        rate(nb, nt, split=1.3), rate(nb, nt, split=1.45), rate(nb, nt, lag=True)))
