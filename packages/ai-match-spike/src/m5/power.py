"""What 12 pairs can show, and how big a fair next test would be (#208).

    uv run --with numpy python packages/ai-match-spike/src/m5/power.py

Each page has a true quality. The judges and the score see it with noise, set so that the judges agree with
each other about three times in four and the score is right as often as TRUE. Throwaway code.
"""

from math import comb

import numpy as np

TRUE = 0.75
JUDGE_NOISE = 0.62
rng = np.random.default_rng(208)


def at_least(n: int, k: int, p: float) -> float:
    return sum(comb(n, i) * p**i * (1 - p) ** (n - i) for i in range(k, n + 1))


def pairs(runs: int, keywords: int, pages: int, noise: float) -> tuple[np.ndarray, np.ndarray]:
    """For each run and keyword: pairs the score has right, and pairs the judges agree on."""
    quality = rng.normal(size=(runs, keywords, pages))
    seen = [quality + rng.normal(size=quality.shape) * n for n in (JUDGE_NOISE, JUDGE_NOISE, noise)]
    a, b = np.triu_indices(pages, 1)
    one, two, score = (np.sign(x[..., a] - x[..., b]) for x in seen)
    agreed = one == two
    return ((score == one) & agreed).sum(2), agreed.sum(2)


def rate(noise: float) -> float:
    right, agreed = pairs(10, 800, 4, noise)
    return right.sum() / agreed.sum()


print(f"guessing gets 7 or more of 12: {at_least(12, 7, 0.5):.2f}")
print(f"a score right {TRUE:.0%} of the time gets 9 or more of 12: {at_least(12, 9, TRUE):.2f}")
print(f"judges agree: {pairs(20, 2000, 4, 1)[1].mean() / 6:.2f}")
noise = min(np.arange(0.2, 3, 0.05), key=lambda n: abs(rate(n) - TRUE))
for keywords in (10, 20, 30, 40):
    right, agreed = pairs(500, keywords, 4, noise)
    lows = []
    for r, n in zip(right, agreed, strict=True):
        # Whole keywords are redrawn, as pairs on one keyword are not separate evidence.
        drawn = rng.integers(0, keywords, (400, keywords))
        lows.append(np.percentile(r[drawn].sum(1) / n[drawn].sum(1), 2.5))
    share = np.mean(np.array(lows) > 0.6)
    print(f"{keywords} keywords, {agreed.sum(1).mean():.0f} pairs: low end above 60% in {share:.0%} of runs")
