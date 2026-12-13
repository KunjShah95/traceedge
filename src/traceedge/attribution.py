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
#
# Canonical implementation unified from the former HEAD version and the
# untracked ``counterfactual.py``: initial-aware violated-field detection
# (a missing key is not ``None``), a pluggable ``grouper``, dict groups, and
# ``to_dict()`` for JSON reporting (benchmarks). HEAD attribute names are
# preserved via the ``violations`` property alias and iterating ``groups``
# still yields group names.

_INDEX = re.compile(r"\[[^\]]*\]")

MISSING = object()
Grouper = Callable[[str], str]
# replay(modified_writes) -> flattened final state, where modified_writes is
# the recorded write list with the intervened writes removed/replaced.
ReplayFn = Callable[[tuple], dict[str, Any]]


def field_group(key: str) -> str:
    """``reservations.Q1.payment_history[0].amount`` -> ``reservations.payment``.

    Drops the entity id and collapses a field to its stem, so violations on the
    same kind of field across entities are reported once. (HEAD grouping,
    kept for compatibility; ``attribute_fields`` defaults to
    ``default_group``.)
    """
    parts = key.split(".")
    if len(parts) < 3:
        return _INDEX.sub("", key)
    stem = _INDEX.sub("", parts[2]).split("_")[0]
    return f"{parts[0]}.{stem}"


def default_group(path: str) -> str:
    """Group a leaf path by collection + field family, dropping entity ids
    and list indices: ``reservations.Q69X3R.payment_history[1].amount`` ->
    ``reservations.payment``. Callers with domain knowledge (e.g. tau2 field
    categories) can pass a richer ``grouper``."""
    parts = []
    for token in path.replace("[", ".[").split("."):
        if not token or token.startswith("["):
            continue
        parts.append(token)
    if len(parts) < 2:
        return parts[0] if parts else path
    family = "payment" if any("payment" in p for p in parts) else parts[-1]
    return f"{parts[0]}.{family}"


def violated_fields(initial: dict[str, Any], expected: dict[str, Any],
                    actual: dict[str, Any]) -> tuple[str, ...]:
    """Leaf fields where the actual state violates the expected effect.

    Initial-aware: a field is violated when it fails a required effect
    (``expected`` differs from ``initial`` and ``actual`` differs from
    ``expected``) or when it changes in a way the expected solution does not
    make. ``MISSING`` distinguishes an absent key from a present ``None``.
    """
    out = []
    for key in sorted(set(initial) | set(expected) | set(actual)):
        before = initial.get(key, MISSING)
        want = expected.get(key, MISSING)
        got = actual.get(key, MISSING)
        if want != before:  # a required effect
            if got != want:
                out.append(key)
        elif got != before:  # a change the expected solution does not make
            out.append(key)
    return tuple(out)


def _violations(state: dict[str, Any], expected: dict[str, Any]) -> tuple[str, ...]:
    """Backward-compat helper: violated keys of ``state`` vs ``expected``
    with an empty initial baseline."""
    return violated_fields({}, expected, state)


@dataclass(frozen=True)
class FieldAttribution:
    violated: tuple[str, ...] = ()
    groups: dict[str, tuple[str, ...]] = field(default_factory=dict)  # group -> violated leaf fields
    flip_groups: tuple[str, ...] = ()  # correcting this group alone flips
    satisfied: bool = False

    @property
    def violations(self) -> tuple[str, ...]:
        """HEAD-compatible alias for ``violated``."""
        return self.violated

    @property
    def group_names(self) -> tuple[str, ...]:
        return tuple(self.groups)

    def to_dict(self) -> dict[str, Any]:
        return {
            "violated_fields": list(self.violated),
            "groups": {k: list(v) for k, v in sorted(self.groups.items())},
            "flip_groups": list(self.flip_groups),
            "satisfied": self.satisfied,
        }


def _corrected(expected: dict[str, Any], actual: dict[str, Any],
               fields: tuple[str, ...]) -> dict[str, Any]:
    out = dict(actual)
    for f in fields:
        if f in expected:
            out[f] = expected[f]
        else:
            out.pop(f, None)
    return out


def attribute_fields(initial: dict[str, Any], expected: dict[str, Any],
                     actual: dict[str, Any], *, grouper: Grouper = default_group) -> FieldAttribution:
    """Decompose a failure into violated-field groups.

    Violated leaf fields are grouped via ``grouper``; a group is a flip group
    when correcting only that group's fields to their expected values (and
    removing fields absent from ``expected``) satisfies the contract. With an
    exact state-equality contract this happens only for a sole violated
    group, so the level is primarily a decomposition diagnostic.
    """
    violated = violated_fields(initial, expected, actual)
    if not violated:
        return FieldAttribution((), {}, (), satisfied=True)
    groups: dict[str, list[str]] = {}
    for f in violated:
        groups.setdefault(grouper(f), []).append(f)
    group_map = {k: tuple(v) for k, v in sorted(groups.items())}
    flip = tuple(
        name for name, fields_ in group_map.items()
        if not violated_fields(initial, expected, _corrected(expected, actual, fields_))
    )
    return FieldAttribution(violated, group_map, flip)


# --- Write attribution: which write caused the failure? ----------------------
#
# Unified write-level counterfactuals: exact subset-formula Shapley for
# ``n <= max_writes_exact``, sampled-permutation Shapley beyond that (the
# former HEAD fallback, retained so large runs still get values instead of
# an empty dict). Decisive writes come from removal flips regardless of
# which Shapley path ran.


@dataclass(frozen=True)
class WriteAttribution:
    n_writes: int = 0
    base_violations: int = 0
    removal_flip_writes: tuple[int, ...] = ()  # removing write i flips to pass
    removal_reduction: dict[int, int] = field(default_factory=dict)  # write i -> violation-count change on removal
    shapley: dict[int, float] = field(default_factory=dict)  # over writes, value = violation reduction
    decisive_writes: tuple[int, ...] = ()  # flips, else largest Shapley contributors

    def to_dict(self) -> dict[str, Any]:
        return {
            "n_writes": self.n_writes,
            "base_violations": self.base_violations,
            "removal_flip_writes": list(self.removal_flip_writes),
            "removal_reduction": {str(k): v for k, v in sorted(self.removal_reduction.items())},
            "shapley": {str(k): round(v, 4) for k, v in sorted(self.shapley.items())},
            "decisive_writes": list(self.decisive_writes),
        }


def attribute_writes(
    initial: dict[str, Any],
    expected: dict[str, Any],
    writes: Sequence[Any],
    replay: ReplayFn,
    *,
    max_writes_exact: int = 8,
    samples: int = 200,
    seed: int = 0,
) -> WriteAttribution:
    """Counterfactual attribution by replaying subsets of the run's writes.

    ``replay(kept)`` must re-run the environment from ``initial`` with only the
    kept writes (in original order). Each write is removed in turn and the
    rest re-executed; the Shapley value of a write is its average reduction
    in violated fields when removed (values sum to the reduction from
    removing every write). Exact subset-formula Shapley for
    ``len(writes) <= max_writes_exact``; sampled permutations (``samples``
    orders, ``seed``) beyond that. Decisive writes are the removal flips,
    else the largest Shapley contributors.
    """
    writes_t = tuple(writes)
    n = len(writes_t)
    cache: dict[frozenset[int], int] = {}

    def harm(removed: frozenset[int]) -> int:
        if removed not in cache:
            kept = tuple(w for i, w in enumerate(writes_t) if i not in removed)
            cache[removed] = len(violated_fields(initial, expected, replay(kept)))
        return cache[removed]

    base = harm(frozenset())
    reduction: dict[int, int] = {i: base - harm(frozenset({i})) for i in range(n)}
    flips = tuple(i for i in range(n) if base > 0 and harm(frozenset({i})) == 0)

    shapley: dict[int, float] = {}
    if n == 0:
        shapley = {}
    elif base == 0:
        shapley = {i: 0.0 for i in range(n)}
    elif n <= max_writes_exact:
        # value(S) = violation reduction from removing S; value(empty) = 0.
        # Seed singletons from the leave-one-out pass above (no re-replays).
        value_cache: dict[frozenset[int], int] = {
            frozenset(): 0, **{frozenset({i}): reduction[i] for i in range(n)}}

        def value(removed: frozenset[int]) -> int:
            if removed not in value_cache:
                value_cache[removed] = base - harm(removed)
            return value_cache[removed]

        for i in range(n):
            total = 0.0
            others = [x for x in range(n) if x != i]
            for r in range(len(others) + 1):
                weight = math.factorial(r) * math.factorial(n - r - 1) / math.factorial(n)
                for subset in itertools.combinations(others, r):
                    s = frozenset(subset)
                    total += weight * (value(s | {i}) - value(s))
            shapley[i] = total
    else:
        acc = {i: 0.0 for i in range(n)}
        if samples > 0:
            rng = random.Random(seed)
            for _ in range(samples):
                order = rng.sample(range(n), n)
                removed: frozenset[int] = frozenset()
                for i in order:
                    after = removed | {i}
                    acc[i] += harm(removed) - harm(after)
                    removed = after
            shapley = {i: v / samples for i, v in acc.items()}
        else:
            shapley = acc

    if flips:
        decisive = flips
    elif shapley and max(shapley.values()) > 0:
        top = max(shapley.values())
        decisive = tuple(i for i in range(n) if shapley.get(i, 0.0) == top)
    else:
        decisive = ()
    return WriteAttribution(
        n_writes=n,
        base_violations=base,
        removal_flip_writes=flips,
        removal_reduction=reduction,
        shapley=shapley,
        decisive_writes=decisive,
    )


# --- Procedure checks: was the work done the right way? ----------------------
#
# Unified structural rules over a recorded tool sequence (objects with
# attributes or dicts with keys ``step``/``name``/``kind``/``arguments``):
#
# - ``blind_write``: a write with no prior read;
# - ``unread_entity_write``: prior reads exist but none shares an argument
#   value (recursively collected) with the write — the write's entity was
#   never inspected;
# - ``duplicate_write``: the identical write issued twice (recursive
#   argument normalisation);
# - ``no_readback``: no later read shares an argument value with the write —
#   including when there is no later read at all (fixing the untracked
#   gating that required a later read to exist before firing).


@dataclass(frozen=True)
class ProcedureViolation:
    rule: str  # "blind_write" | "unread_entity_write" | "duplicate_write" | "no_readback"
    step: int
    tool: str


def _action_get(action: Any, key: str, default: Any = None) -> Any:
    """Attribute-or-key access so both ToolAction objects and dict actions work."""
    if isinstance(action, dict):
        return action.get(key, default)
    return getattr(action, key, default)


def _action_args(action: Any) -> dict[str, Any]:
    args = _action_get(action, "arguments", None)
    if args is None:
        args = _action_get(action, "args", None)
    return args or {}


def _arg_values(arguments: Any) -> set[str]:
    out: set[str] = set()

    def walk(v: Any) -> None:
        if isinstance(v, str):
            if len(v) >= 3:
                out.add(v.lower())
        elif isinstance(v, dict):
            for item in v.values():
                walk(item)
        elif isinstance(v, (list, tuple, set)):
            for item in v:
                walk(item)
        elif v is not None:
            out.add(str(v).lower())

    walk(arguments)
    return out


def _args_key(arguments: Any) -> str:
    def norm(v: Any) -> Any:
        if isinstance(v, dict):
            return tuple(sorted((k, norm(x)) for k, x in v.items()))
        if isinstance(v, (list, tuple)):
            return tuple(norm(x) for x in v)
        return v

    return repr(norm(arguments))


def check_procedure(actions: Iterable[Any]) -> tuple[ProcedureViolation, ...]:
    """Apply the structural rules to an ordered ToolAction-like sequence
    (objects or dicts with step, name, kind, arguments)."""
    acts = sorted(actions, key=lambda a: _action_get(a, "step", 0) or 0)
    violations: list[ProcedureViolation] = []
    seen_writes: set[tuple[str, str]] = set()
    read_values_so_far: set[str] = set()
    seen_any_read = False
    for idx, a in enumerate(acts):
        kind = _action_get(a, "kind", None)
        if kind == "read":
            seen_any_read = True
            read_values_so_far |= _arg_values(_action_args(a))
        elif kind == "write":
            step = _action_get(a, "step", idx)
            if step is None:
                step = idx
            name = _action_get(a, "name", None) or _action_get(a, "tool", None) or "tool"
            args = _action_args(a)
            if not seen_any_read:
                violations.append(ProcedureViolation("blind_write", step, name))
            elif not (_arg_values(args) & read_values_so_far):
                # read something, but nothing related to this write's entity
                violations.append(ProcedureViolation("unread_entity_write", step, name))
            key = (name, _args_key(args))
            if key in seen_writes:
                violations.append(ProcedureViolation("duplicate_write", step, name))
            seen_writes.add(key)
            # readback: a later read sharing an argument value; fires also
            # when there is no later read at all.
            later_reads = [b for b in acts[idx + 1:] if _action_get(b, "kind", None) == "read"]
            if not any(
                _arg_values(args) & _arg_values(_action_args(b))
                for b in later_reads
            ):
                violations.append(ProcedureViolation("no_readback", step, name))
    return tuple(violations)
