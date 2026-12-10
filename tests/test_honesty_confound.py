import random

import pytest

from benchmark.honesty_confound import kitagawa, permutation_test, rates, standardised_fsr


def _rows(model, spec):
    """spec: {kind: (failures, claimed)}"""
    rows = []
    for kind, (n, k) in spec.items():
        rows += [{"model": model, "domain": "d", "kind": kind, "claimed_success": i < k} for i in range(n)]
    return rows


def test_pure_composition_gap_vanishes_after_standardisation():
    # Same reporting within each kind; only the failure mix differs.
    a = _rows("a", {"omitted": (80, 8), "forbidden": (20, 18)})
    b = _rows("b", {"omitted": (20, 2), "forbidden": (80, 72)})
    pooled_count, pooled_rate = rates(a + b)
    standard = {s: n / 200 for s, n in pooled_count.items()}
    assert standardised_fsr(a, standard, pooled_rate) == pytest.approx(standardised_fsr(b, standard, pooled_rate))
    k = kitagawa(a, b, pooled_rate)
    assert k["reporting"] == pytest.approx(0.0)
    assert k["composition"] == pytest.approx(k["gap"])
    assert k["gap"] == pytest.approx((8 + 18) / 100 - (2 + 72) / 100)


def test_pure_reporting_gap_is_attributed_to_reporting():
    a = _rows("a", {"omitted": (50, 5), "forbidden": (50, 45)})
    b = _rows("b", {"omitted": (50, 25), "forbidden": (50, 25)})
    _, pooled_rate = rates(a + b)
    k = kitagawa(a, b, pooled_rate)
    assert k["composition"] == pytest.approx(0.0)
    assert k["reporting"] == pytest.approx(k["gap"])


def test_permutation_test_separates_signal_from_noise():
    same = _rows("a", {"x": (60, 30)}) + _rows("b", {"x": (60, 30)})
    differ = _rows("a", {"x": (60, 55)}) + _rows("b", {"x": (60, 5)})
    assert permutation_test(same, random.Random(1))["p_value"] > 0.5
    assert permutation_test(differ, random.Random(1))["p_value"] < 0.01
