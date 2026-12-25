"""Rates with honest error bars, and a test for whether a change is real.

AI answers are noisy: ask the same question three times and you can get three different
lists. So every rate comes with a 95% interval, and a change between two runs is only
called real when its interval does not include zero and it also passes a
Benjamini-Hochberg check across the comparisons a report makes (5% false discoveries;
see `benjamini_hochberg` here and `_call_real_changes` in report.py), because with many
comparisons a few intervals leave out zero by luck.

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
        if not self.n:  # nothing was counted, which is not the same as 0%
            return {"rate": None, "lo": None, "hi": None, "k": 0, "n": 0}
        return {"rate": self.rate, "lo": self.lo, "hi": self.hi, "k": self.k, "n": self.n}


@dataclass(frozen=True)
class Change:
    before: float
    after: float
    diff: float
    lo: float
    hi: float
    n_questions: int
    p: float = 1.0
    """Two-sided p-value: the larger of Newcombe's and the paired bootstrap's (from its
    standard error), so a small p needs both methods to agree the change is clear of zero."""

    @property
    def clear_of_zero(self) -> bool:
        return self.lo > 0 or self.hi < 0

    @property
    def real(self) -> bool:
        """Clear of zero on its own. A report with many comparisons replaces this with
        a Benjamini-Hochberg decision across all of them (see report.py)."""
        return self.clear_of_zero

    def as_dict(self) -> dict:
        return {
            "before": self.before,
            "after": self.after,
            "diff": self.diff,
            "lo": self.lo,
            "hi": self.hi,
            "p": self.p,
            "clear_of_zero": self.clear_of_zero,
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


def _phi(z: float) -> float:
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def _newcombe(k1: int, n1: int, k2: int, n2: int, z: float = Z95) -> tuple[float, float]:
    """Newcombe's hybrid score interval for p2 - p1."""
    p1, p2 = k1 / n1, k2 / n2
    l1, u1 = wilson(k1, n1, z)
    l2, u2 = wilson(k2, n2, z)
    d = p2 - p1
    return d - math.sqrt((p2 - l2) ** 2 + (u1 - p1) ** 2), d + math.sqrt((u2 - p2) ** 2 + (p1 - l1) ** 2)


def _newcombe_p(k1: int, n1: int, k2: int, n2: int) -> float:
    """The two-sided level at which Newcombe's interval just reaches zero."""
    if k2 * n1 == k1 * n2:
        return 1.0

    def clear(z: float) -> bool:
        lo, hi = _newcombe(k1, n1, k2, n2, z)
        return lo > 0 or hi < 0

    lo_z, hi_z = 0.0, 40.0
    if clear(hi_z):
        return 0.0
    for _ in range(80):
        mid = (lo_z + hi_z) / 2
        if clear(mid):
            lo_z = mid
        else:
            hi_z = mid
    return min(1.0, 2 * (1 - _phi(lo_z)))


def benjamini_hochberg(pvalues: list[float], q: float = 0.05) -> list[bool]:
    """Which of several tests to call real while keeping the expected share of false
    calls among them at or below q (Benjamini and Hochberg, 1995)."""
    m = len(pvalues)
    order = sorted(range(m), key=lambda i: pvalues[i])
    cutoff = 0
    for rank, i in enumerate(order, start=1):
        if pvalues[i] <= q * rank / m:
            cutoff = rank
    passed = set(order[:cutoff])
    return [i in passed for i in range(m)]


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
    d = p2 - p1
    # Newcombe's hybrid score interval for a difference of two proportions.
    lo, hi = _newcombe(k1, n1, k2, n2)
    p = _newcombe_p(k1, n1, k2, n2)
    if len(common) >= MIN_GROUPS_FOR_BOOTSTRAP:
        rng = random.Random(seed)
        m = len(common)
        diffs = []
        for _ in range(iters):
            idx = [rng.randrange(m) for _ in range(m)]
            diffs.append(_ratio([a[i] for i in idx]) - _ratio([b[i] for i in idx]))
        lo = min(lo, _percentile(diffs, 0.025))
        hi = max(hi, _percentile(diffs, 0.975))
        # The bootstrap's spread as a standard error, so small p-values aren't floored at
        # 1 / iters (a correction over many comparisons needs them).
        mean = sum(diffs) / iters
        se = math.sqrt(sum((x - mean) ** 2 for x in diffs) / (iters - 1))
        p_boot = 2 * (1 - _phi(abs(d) / se)) if se > 0 else (0.0 if d else 1.0)
        p = max(p, p_boot)
    return Change(p1, p2, d, lo, hi, len(common), p)


def stability(k: int, n: int) -> str:
    """How settled one question's result is across its samples."""
    if n == 0:
        return "no data"
    if k == n:
        return "always"
    if k == 0:
        return "never"
    return "sometimes"
