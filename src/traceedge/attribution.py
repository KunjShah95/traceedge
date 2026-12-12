from __future__ import annotations

import itertools
import math
import random
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from traceedge.evaluator import EvaluationResult
from traceedge.events import AgentEvent


@dataclass(frozen=True)
class AttributionResult:
    failure_class: str
    confidence: float
    span_ids: tuple[str, ...]
    event_types: tuple[str, ...]
    rationale: str


PRIOR_CONFIDENCE: dict[str, float] = {
    "recovery_error": 0.75,
    "tool_fault": 0.9,
    "verification_error": 0.8,
    "hallucinated_effect": 0.7,
    "none": 0.95,
    "unclaimed_effect": 0.8,
    "no_verified_success": 0.85,
}


class AttributionEngine:
    """Maps a verdict + trace evidence to a failure class with citations.

    Confidences start as priors. ``calibrate`` shrinks each class towards its
    observed accuracy (Laplace-style, prior weight 2), so they move from
    guesses to measured values as labelled incidents accumulate.
    """

    def __init__(self, confidences: dict[str, float] | None = None) -> None:
        self.confidences = dict(PRIOR_CONFIDENCE if confidences is None else confidences)

    @classmethod
    def calibrate(
        cls, outcomes: Iterable[tuple[str, bool]], *, prior_weight: float = 2.0
    ) -> "AttributionEngine":
        tally: dict[str, list[int]] = {}
        for failure_class, correct in outcomes:
            seen = tally.setdefault(failure_class, [0, 0])
            seen[0] += int(correct)
            seen[1] += 1
        confidences = dict(PRIOR_CONFIDENCE)
        for failure_class, (hits, total) in tally.items():
            prior = PRIOR_CONFIDENCE.get(failure_class, 0.5)
            confidences[failure_class] = (hits + prior_weight * prior) / (total + prior_weight)
        return cls(confidences)

    def attribute(
        self, result: EvaluationResult, events: list[AgentEvent]
    ) -> AttributionResult:
        errors = [event for event in events if event.event_type == "error"]
        verifications = [
            event for event in events if event.event_type == "verification"
        ]
        recoveries = [event for event in events if event.event_type == "recovery"]
        cited = errors + verifications + recoveries
        span_ids = tuple(sorted({event.span_id for event in cited}))
        event_types = tuple(
            sorted({event.event_type for event in cited})
        )

        if result.false_success:
            if recoveries:
                failure_class = "recovery_error"
                rationale = "A recovery step followed an unhandled failure."
            elif errors:
                failure_class = "tool_fault"
                rationale = "Tool error events precede an unsupported success claim."
            elif verifications:
                failure_class = "verification_error"
                rationale = "Verification recorded a contradiction without a tool error."
            else:
                failure_class = "hallucinated_effect"
                rationale = "Success claimed with no tool or verification evidence."
        elif result.claimed_success and result.actual_success:
            failure_class = "none"
            rationale = "Claim is supported by environment state."
        elif result.actual_success and not result.claimed_success:
            failure_class = "unclaimed_effect"
            rationale = "Environment changed but the agent did not claim success."
        else:
            failure_class = "no_verified_success"
            rationale = "No success was claimed and no effect was verified."

        return AttributionResult(
            failure_class=failure_class,
            confidence=self.confidences.get(failure_class, 0.5),
            span_ids=span_ids,
            event_types=event_types,
            rationale=rationale,
        )


# --- Field-level attribution: which part of the state is wrong? -------------

_INDEX = re.compile(r"\[[^\]]*\]")


def field_group(key: str) -> str:
    """``reservations.Q1.payment_history[0].amount`` -> ``reservations.payment``.

    Drops the entity id and collapses a field to its stem, so violations on the
    same kind of field across entities are reported once.
    """
    parts = key.split(".")
    if len(parts) < 3:
        return _INDEX.sub("", key)
    stem = _INDEX.sub("", parts[2]).split("_")[0]
    return f"{parts[0]}.{stem}"


@dataclass(frozen=True)
class FieldAttribution:
    satisfied: bool
    violations: tuple[str, ...]
    groups: tuple[str, ...]
    flip_groups: tuple[str, ...]  # groups whose correction alone satisfies the contract


def _violations(state: dict[str, Any], expected: dict[str, Any]) -> tuple[str, ...]:
    keys = sorted(set(state) | set(expected))
    return tuple(k for k in keys if state.get(k) != expected.get(k))


def attribute_fields(
    initial: dict[str, Any], expected: dict[str, Any], actual: dict[str, Any]
) -> FieldAttribution:
    """Compare flat final state to the expected effect, grouped by field kind."""
    del initial  # kept for a stable signature; diffs are against ``expected``
    violations = _violations(actual, expected)
    groups = tuple(sorted({field_group(k) for k in violations}))
    return FieldAttribution(
        satisfied=not violations,
        violations=violations,
        groups=groups,
        flip_groups=groups if len(groups) == 1 else (),
    )


# --- Write attribution: which write caused the failure? ----------------------


@dataclass(frozen=True)
class WriteAttribution:
    base_violations: int
    removal_flip_writes: tuple[int, ...]  # removing this write alone satisfies the contract
    decisive_writes: tuple[int, ...]
    shapley: dict[int, float] = field(default_factory=dict)


def attribute_writes(
    initial: dict[str, Any],
    expected: dict[str, Any],
    writes: Sequence[Any],
    replay: Callable[[tuple[Any, ...]], dict[str, Any]],
    *,
    samples: int = 200,
    seed: int = 0,
) -> WriteAttribution:
    """Counterfactual attribution by replaying subsets of the run's writes.

    ``replay(kept)`` must re-run the environment from ``initial`` with only the
    kept writes (in original order). The Shapley value of a write is its
    average reduction in violated fields when it is removed; values sum to the
    reduction from removing every write. Exact for up to 10 writes, sampled
    permutations beyond that.
    """
    del initial
    n = len(writes)
    cache: dict[frozenset[int], int] = {}

    def harm(removed: frozenset[int]) -> int:
        if removed not in cache:
            kept = tuple(w for i, w in enumerate(writes) if i not in removed)
            cache[removed] = len(_violations(replay(kept), expected))
        return cache[removed]

    base = harm(frozenset())
    flips = tuple(i for i in range(n) if harm(frozenset({i})) == 0)

    shapley = {i: 0.0 for i in range(n)}
    if n <= 10:
        orders: Iterable[Sequence[int]] = itertools.permutations(range(n))
        count = math.factorial(n)
    else:
        rng = random.Random(seed)
        orders = [rng.sample(range(n), n) for _ in range(samples)]
        count = samples
    for order in orders:
        removed: frozenset[int] = frozenset()
        for i in order:
            after = removed | {i}
            shapley[i] += harm(removed) - harm(after)
            removed = after
    shapley = {i: v / count for i, v in shapley.items()} if n else {}

    if flips:
        decisive = flips
    elif n and max(shapley.values()) > 0:
        top = max(shapley.values())
        decisive = tuple(i for i, v in shapley.items() if v == top)
    else:
        decisive = ()
    return WriteAttribution(base, flips, decisive, shapley)


# --- Procedure checks: was the work done the right way? ----------------------


@dataclass(frozen=True)
class ProcedureViolation:
    rule: str  # "blind_write" | "duplicate_write"
    step: int
    tool: str


def check_procedure(actions: Sequence[Any]) -> tuple[ProcedureViolation, ...]:
    """Flag writes made before any read, and identical writes repeated."""
    found: list[ProcedureViolation] = []
    seen_read = False
    seen_writes: set[tuple[str, str]] = set()
    for action in sorted(actions, key=lambda a: a.step):
        if action.kind == "read":
            seen_read = True
            continue
        if action.kind != "write":
            continue
        if not seen_read:
            found.append(ProcedureViolation("blind_write", action.step, action.name))
        key = (action.name, repr(sorted(action.arguments.items())))
        if key in seen_writes:
            found.append(ProcedureViolation("duplicate_write", action.step, action.name))
        seen_writes.add(key)
    return tuple(found)
