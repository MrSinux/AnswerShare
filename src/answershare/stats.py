"""Rates with honest error bars, and a test for whether a change is real.

AI answers are noisy: ask the same question three times and you can get three different
lists. So every rate comes with a 95% interval, and a change between two runs is only
called real when its interval does not include zero.

Answers to the same question tend to agree with each other, so they are not independent
coin flips. Each interval here is the wider of two:

* Wilson (or Newcombe for a difference): treats every answer as independent.
* A bootstrap that resamples whole questions: allows for answers to one question agreeing.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

Z95 = 1.959963984540054
BOOT_ITERS = 1000
MIN_GROUPS_FOR_BOOTSTRAP = 5


@dataclass(frozen=True)
class Rate:
    rate: float
    lo: float
    hi: float
    k: int
    n: int

    @property
    def margin(self) -> float:
        """Half the interval width, for "34% ±9" style labels."""
        return (self.hi - self.lo) / 2

    def as_dict(self) -> dict:
        return {"rate": self.rate, "lo": self.lo, "hi": self.hi, "k": self.k, "n": self.n}


@dataclass(frozen=True)
class Change:
    before: float
    after: float
    diff: float
    lo: float
    hi: float
    n_questions: int

    @property
    def real(self) -> bool:
        return self.lo > 0 or self.hi < 0

    def as_dict(self) -> dict:
        return {
            "before": self.before,
            "after": self.after,
            "diff": self.diff,
            "lo": self.lo,
            "hi": self.hi,
            "real": self.real,
            "n_questions": self.n_questions,
        }


def wilson(k: int, n: int, z: float = Z95) -> tuple[float, float]:
    if n <= 0:
        return 0.0, 1.0
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def _ratio(groups: list[tuple[int, int]]) -> float:
    n = sum(g[1] for g in groups)
    return sum(g[0] for g in groups) / n if n else 0.0


def _percentile(values: list[float], q: float) -> float:
    s = sorted(values)
    if not s:
        return 0.0
    pos = (len(s) - 1) * q
    lo = math.floor(pos)
    hi = math.ceil(pos)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def rate(groups: list[tuple[int, int]], seed: int = 7, iters: int = BOOT_ITERS) -> Rate:
    """Pooled rate over groups of (hits, answers), one group per question."""
    groups = [g for g in groups if g[1] > 0]
    k = sum(g[0] for g in groups)
    n = sum(g[1] for g in groups)
    if n == 0:
        return Rate(0.0, 0.0, 1.0, 0, 0)
    p = k / n
    lo, hi = wilson(k, n)
    if len(groups) >= MIN_GROUPS_FOR_BOOTSTRAP:
        rng = random.Random(seed)
        m = len(groups)
        boots = [_ratio([groups[rng.randrange(m)] for _ in range(m)]) for _ in range(iters)]
        lo = min(lo, _percentile(boots, 0.025))
        hi = max(hi, _percentile(boots, 0.975))
    return Rate(p, lo, hi, k, n)


def change(
    before: dict[str, tuple[int, int]],
    after: dict[str, tuple[int, int]],
    seed: int = 11,
    iters: int = BOOT_ITERS,
) -> Change | None:
    """Difference after - before, over the questions both runs asked."""
    common = sorted(q for q in before.keys() & after.keys() if before[q][1] and after[q][1])
    if not common:
        return None
    b = [before[q] for q in common]
    a = [after[q] for q in common]
    p1, p2 = _ratio(b), _ratio(a)
    k1, n1 = sum(x[0] for x in b), sum(x[1] for x in b)
    k2, n2 = sum(x[0] for x in a), sum(x[1] for x in a)
    l1, u1 = wilson(k1, n1)
    l2, u2 = wilson(k2, n2)
    d = p2 - p1
    # Newcombe's hybrid score interval for a difference of two proportions.
    lo = d - math.sqrt((p2 - l2) ** 2 + (u1 - p1) ** 2)
    hi = d + math.sqrt((u2 - p2) ** 2 + (p1 - l1) ** 2)
    if len(common) >= MIN_GROUPS_FOR_BOOTSTRAP:
        rng = random.Random(seed)
        m = len(common)
        diffs = []
        for _ in range(iters):
            idx = [rng.randrange(m) for _ in range(m)]
            diffs.append(_ratio([a[i] for i in idx]) - _ratio([b[i] for i in idx]))
        lo = min(lo, _percentile(diffs, 0.025))
        hi = max(hi, _percentile(diffs, 0.975))
    return Change(p1, p2, d, lo, hi, len(common))


def stability(k: int, n: int) -> str:
    """How settled one question's result is across its samples."""
    if n == 0:
        return "no data"
    if k == n:
        return "always"
    if k == 0:
        return "never"
    return "sometimes"
