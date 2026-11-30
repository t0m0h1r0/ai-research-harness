"""E: PR 72 — the decision rule of docs/usage/t2-evaluation-method.md section 3 with NO true effect: spread = |relative
difference of two 2-day baselines|, "effect" if the change after is larger than 2 x spread. Daily values iid with
relative noise cv. Also the seeded-error check with n items. usage: rule.py"""
import numpy as np, math
rng = np.random.default_rng(1); N = 400000
for cv in (0.1, 0.3):
    for law in ("normal", "lognormal"):
        draw = (lambda: 1 + cv * rng.standard_normal((N, 2))) if law == "normal" else (lambda: np.exp(cv * rng.standard_normal((N, 2))))
        b1, b2, a = draw().mean(1), draw().mean(1), draw().mean(1)
        for name, base in (("against the 2nd baseline", b2), ("against the mean of both", (b1 + b2) / 2)):
            spread = np.abs(b2 - b1) / b1
            ch = (a - base) / base
            p2 = (np.abs(ch) > 2 * spread).mean(); p1 = (ch < -2 * spread).mean()
            print("cv %.1f %-9s %-25s 'effect' either way %.2f, 'reduced' %.2f | reduced in at least one of 7 independent roles %.2f" % (cv, law, name, p2, p1, 1 - (1 - p1) ** 7))
print("seeded errors: probability that ALL n are found when the true detection rate fell")
for p in (0.9, 0.7, 0.5):
    print("  rate %.1f: n=2 %.2f, n=3 %.2f, n=10 %.2f" % (p, p ** 2, p ** 3, p ** 10))
