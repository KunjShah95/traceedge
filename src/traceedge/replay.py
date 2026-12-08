from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4


@dataclass(frozen=True)
class Interaction:
    call_id: str
    tool_name: str
    arguments_hash: str
    response: str
    observed_at: str


@dataclass(frozen=True)
class Cassette:
    cassette_id: str
    trace_id: str
    interactions: tuple[Interaction, ...]
    clock: str
    rng_seed: int

    def content_hash(self) -> str:
        payload = {
            "trace_id": self.trace_id,
            "interactions": [i.__dict__ for i in self.interactions],
            "clock": self.clock,
            "rng_seed": self.rng_seed,
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Counterfactual:
    variable: str
    original: Any
    changed: Any
    note: str


class CassetteRecorder:
    """Records every deterministic input/output needed for replay."""

    def __init__(self, trace_id: str) -> None:
        self.trace_id = trace_id
        self._interactions: list[Interaction] = []

    def record(
        self, call_id: str, tool_name: str, arguments: Any, response: str
    ) -> None:
        arguments_hash = hashlib.sha256(
            json.dumps(arguments, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()
        self._interactions.append(
            Interaction(
                call_id=call_id,
                tool_name=tool_name,
                arguments_hash=arguments_hash,
                response=response,
                observed_at=datetime.now(timezone.utc).isoformat(),
            )
        )

    def finish(self, rng_seed: int = 0) -> Cassette:
        return Cassette(
            cassette_id=str(uuid4()),
            trace_id=self.trace_id,
            interactions=tuple(self._interactions),
            clock=datetime.now(timezone.utc).isoformat(),
            rng_seed=rng_seed,
        )


class ReplayEngine:
    """Deterministic playback and one-variable counterfactual experiments."""

    def replay(self, cassette: Cassette) -> list[Interaction]:
        return list(cassette.interactions)

    def counterfactual(
        self, cassette: Cassette, variable: str, changed: Any
    ) -> Counterfactual:
        return Counterfactual(
            variable=variable,
            original="injected_fault",
            changed=changed,
            note=(
                "Change exactly one variable against the recorded environment "
                "snapshot, then compare the resulting verdict."
            ),
        )


@dataclass(frozen=True)
class CounterfactualComparison:
    changed_variable: str
    original_classification: str
    changed_classification: str
    flipped: bool


class CounterfactualRunner:
    """Actually re-runs a scenario with one variable changed."""

    def compare(
        self,
        environment_factory,
        evaluate_fn,
        fault: str,
        changed_fault: str = "none",
        variable: str = "fault",
    ) -> CounterfactualComparison:
        original = evaluate_fn(environment_factory(fault))
        changed = evaluate_fn(environment_factory(changed_fault))
        return CounterfactualComparison(
            changed_variable=variable,
            original_classification=original.classification,
            changed_classification=changed.classification,
            flipped=original.classification != changed.classification,
        )
