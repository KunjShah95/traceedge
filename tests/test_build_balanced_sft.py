from __future__ import annotations

from datasets.build_balanced_sft import select_balanced


def _example(index: int, label: bool, split: str = "train") -> dict:
    return {"id": f"e{index}", "label": label, "split": split}


def test_select_balanced_hits_sixty_forty_and_keeps_all_minority():
    examples = [_example(i, True) for i in range(90)] + [_example(100 + i, False) for i in range(60)]
    selected = select_balanced(examples, pos_fraction=0.6, seed=1)
    true_count = sum(1 for e in selected if e["label"])
    assert len(selected) == 150
    assert true_count == 90
    assert {e["id"] for e in selected if not e["label"]} == {f"e{100 + i}" for i in range(60)}


def test_select_balanced_is_deterministic_and_preserves_order():
    examples = [_example(i, i % 3 != 0) for i in range(50)]
    first = select_balanced(examples, seed=7)
    second = select_balanced(examples, seed=7)
    assert first == second
    ids = [e["id"] for e in first]
    assert ids == sorted(ids, key=lambda tid: int(tid[1:]))


def test_select_balanced_caps_when_majority_insufficient():
    examples = [_example(i, True) for i in range(10)] + [_example(50 + i, False) for i in range(40)]
    selected = select_balanced(examples, pos_fraction=0.6, seed=1)
    # All 10 positives kept; negatives subsampled to 10 * 40/60 ~= 7.
    assert sum(1 for e in selected if e["label"]) == 10
    assert sum(1 for e in selected if not e["label"]) == 7
