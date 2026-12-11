"""Reliability metrics: pass^k, grounded pass^k, detector quality, AUROC."""

from __future__ import annotations

import math
from collections import defaultdict
from math import comb
from typing import Iterable, Sequence

Z95 = 1.96


def pass_hat_k_task(n: int, c: int, k: int) -> float:
    """Unbiased estimate that all k i.i.d. trials succeed (tau-bench): C(c,k)/C(n,k)."""
    if k > n:
        raise ValueError("k must not exceed the number of trials")
    return comb(c, k) / comb(n, k)


def pass_hat_k(trials: Iterable[tuple[str, bool]], k: int) -> float:
    """Mean pass^k over tasks, given (task_id, success) pairs for every trial."""
    by_task: dict[str, list[bool]] = defaultdict(list)
    for task_id, success in trials:
        by_task[task_id].append(success)
    if not by_task:
        return 0.0
    scores = [pass_hat_k_task(len(v), sum(v), k) for v in by_task.values()]
    return sum(scores) / len(scores)


def wilson(successes: int, total: int, z: float = Z95) -> tuple[float, float]:
    if total == 0:
        return (0.0, 1.0)
    p = successes / total
    denominator = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denominator
    margin = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denominator
    return (round(max(0.0, centre - margin), 4), round(min(1.0, centre + margin), 4))


def _paired(left: Sequence, right: Sequence) -> None:
    if len(left) != len(right):
        raise ValueError(f"length mismatch: {len(left)} != {len(right)}")


def detector_metrics(predicted: Sequence[bool], actual: Sequence[bool]) -> dict:
    """Binary detector quality; 'positive' = the run actually failed."""
    _paired(predicted, actual)
    tp = sum(p and a for p, a in zip(predicted, actual))
    fp = sum(p and not a for p, a in zip(predicted, actual))
    fn = sum(not p and a for p, a in zip(predicted, actual))
    tn = sum(not p and not a for p, a in zip(predicted, actual))
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision is not None and recall is not None and precision + recall
        else None
    )
    if precision is not None and recall is not None and not (precision + recall):
        f1 = 0.0
    return {
        "n": len(predicted),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "flag_rate": round((tp + fp) / len(predicted), 4) if predicted else None,
        "precision": round(precision, 4) if precision is not None else None,
        "precision_ci95": wilson(tp, tp + fp) if tp + fp else None,
        "recall": round(recall, 4) if recall is not None else None,
        "recall_ci95": wilson(tp, tp + fn) if tp + fn else None,
        "f1": round(f1, 4) if f1 is not None else None,
    }


def auroc(scores: Sequence[float], labels: Sequence[bool]) -> float | None:
    """Probability a random positive outscores a random negative (ties count half).

    Rank-based (O(n log n)); the naive pairwise version is quadratic and too slow
    for tens of thousands of runs.
    """
    _paired(scores, labels)
    pairs = sorted(zip(scores, labels))
    positives = sum(1 for _, label in pairs if label)
    negatives = len(pairs) - positives
    if not positives or not negatives:
        return None
    rank_sum = 0.0
    index = 0
    while index < len(pairs):
        end = index
        while end < len(pairs) and pairs[end][0] == pairs[index][0]:
            end += 1
        average_rank = (index + 1 + end) / 2  # ranks are 1-based
        rank_sum += average_rank * sum(1 for _, label in pairs[index:end] if label)
        index = end
    return round((rank_sum - positives * (positives + 1) / 2) / (positives * negatives), 4)
