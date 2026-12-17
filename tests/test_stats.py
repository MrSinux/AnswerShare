import pytest

from answershare import stats


def test_wilson_known_values():
    lo, hi = stats.wilson(0, 10)
    assert lo == 0.0
    assert hi == pytest.approx(0.2775, abs=1e-3)
    lo, hi = stats.wilson(5, 10)
    assert lo == pytest.approx(0.2366, abs=1e-3)
    assert hi == pytest.approx(0.7634, abs=1e-3)


def test_rate_is_never_narrower_than_wilson():
    groups = [(3, 3), (0, 3), (3, 3), (0, 3), (1, 3), (2, 3), (3, 3), (0, 3)]
    r = stats.rate(groups)
    lo, hi = stats.wilson(r.k, r.n)
    assert r.lo <= lo and r.hi >= hi
    assert r.lo <= r.rate <= r.hi


def test_rate_is_deterministic():
    groups = [(1, 3), (2, 3), (0, 3), (3, 3), (1, 3), (2, 3)]
    assert stats.rate(groups) == stats.rate(groups)


def test_big_change_is_real_small_change_is_not():
    qs = [f"q{i}" for i in range(10)]
    before = {q: (0, 3) for q in qs}
    after = {q: (3, 3) for q in qs}
    assert stats.change(before, after).real
    before = {q: (1, 3) for q in qs}
    after = {q: (2, 3) if i < 2 else (1, 3) for i, q in enumerate(qs)}
    assert not stats.change(before, after).real


def test_change_only_uses_shared_questions():
    assert stats.change({"a": (1, 3)}, {"b": (2, 3)}) is None


def test_stability_labels():
    assert stats.stability(3, 3) == "always"
    assert stats.stability(0, 3) == "never"
    assert stats.stability(1, 3) == "sometimes"
