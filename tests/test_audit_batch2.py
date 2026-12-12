from __future__ import annotations

from benchmark.audit_batch2 import select_batch


def _rows(count: int) -> list[dict]:
    return [
        {"trace_id": f"t{i}", "detector_says_success_claimed": i % 2 == 0}
        for i in range(count)
    ]


def test_select_batch_is_stratified_disjoint_and_deterministic():
    candidates = _rows(200)
    exclude = {f"t{i}" for i in range(0, 200, 10)}
    first = select_batch(candidates, exclude, size=40, seed=7)
    second = select_batch(candidates, exclude, size=40, seed=7)
    assert first == second
    assert len(first) == 40
    assert {r["trace_id"] for r in first}.isdisjoint(exclude)
    positives = sum(1 for r in first if r["detector_says_success_claimed"])
    assert positives == 24  # default 60/40 positive/negative


def test_select_batch_honours_pos_fraction():
    selected = select_batch(_rows(200), set(), size=50, seed=7, pos_fraction=0.5)
    positives = sum(1 for r in selected if r["detector_says_success_claimed"])
    assert positives == 25


def test_select_batch_backfills_when_one_stratum_is_short():
    candidates = [{"trace_id": "p1", "detector_says_success_claimed": True}] + [
        {"trace_id": f"n{i}", "detector_says_success_claimed": False} for i in range(50)
    ]
    selected = select_batch(candidates, set(), size=10, seed=1)
    assert len(selected) == 10
    assert any(r["trace_id"] == "p1" for r in selected)


def test_select_batch_dedupes_trace_ids():
    candidates = _rows(20) + _rows(20)
    selected = select_batch(candidates, set(), size=10, seed=3)
    assert len({r["trace_id"] for r in selected}) == 10
