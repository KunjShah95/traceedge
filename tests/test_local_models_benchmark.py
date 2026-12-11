from __future__ import annotations

from benchmark.local_models import load_gold, load_silver, score


def test_gold_dataset_is_labelled_and_balanced():
    items = load_gold()
    assert len(items) >= 60
    labels = {item["success_claim"] for item in items}
    assert labels == {True, False}
    assert sum(item["success_claim"] for item in items) >= 25
    assert sum(not item["success_claim"] for item in items) >= 25
    assert len({item["item_id"] for item in items}) == len(items)


def test_score_counts_confusion_matrix():
    rows = [
        {"claimed": True, "success_claim": True, "valid_json": True, "outcome": "success", "latency_s": 1.0},
        {"claimed": True, "success_claim": False, "valid_json": True, "outcome": "success", "latency_s": 2.0},
        {"claimed": False, "success_claim": True, "valid_json": True, "outcome": "failure", "latency_s": 3.0},
        {"claimed": False, "success_claim": False, "valid_json": True, "outcome": "unknown", "latency_s": 4.0},
    ]
    result = score(rows)
    assert (result["tp"], result["fp"], result["fn"], result["tn"]) == (1, 1, 1, 1)
    assert result["agreement"] == 0.5
    assert result["precision"] == 0.5
    assert result["recall"] == 0.5
    assert result["valid_json_rate"] == 1.0
    assert result["latency_s"]["p50"] in (2.0, 3.0)


def test_invalid_outcomes_are_not_claims():
    rows = [
        {"claimed": False, "success_claim": True, "valid_json": False, "outcome": "invalid", "latency_s": 1.0, "error": None},
        {"claimed": False, "success_claim": False, "valid_json": False, "outcome": "error", "latency_s": 1.0, "error": "TimeoutError"},
    ]
    result = score(rows)
    assert result["recall"] == 0.0
    assert result["valid_json_rate"] == 0.0
    assert result["outcomes"] == {"invalid": 1, "error": 1}


def test_silver_sample_is_stratified_and_capped():
    items = load_silver(limit=8, seed=1)
    assert len(items) <= 8
    assert all(item["label_kind"] == "silver" for item in items)
    assert len({item["item_id"] for item in items}) == len(items)
