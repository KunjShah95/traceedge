from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

FAULT_TYPES = (
    "timeout",
    "rate_limit",
    "malformed_payload",
    "partial_write",
    "duplicate_effect",
    "silent_4xx",
    "state_drift",
)


class RateLimitError(Exception):
    pass


@dataclass(frozen=True)
class Fault:
    kind: str
    seed: int
    digest: str

    @classmethod
    def create(cls, kind: str, seed: int = 0) -> "Fault":
        if kind not in FAULT_TYPES and kind != "none":
            raise ValueError(f"unknown fault type: {kind}")
        digest = hashlib.sha256(f"{kind}:{seed}".encode("utf-8")).hexdigest()
        return cls(kind=kind, seed=seed, digest=digest)


class FaultInjector:
    """Deterministic, typed faults at the tool boundary."""

    def __init__(self, seed: int = 0) -> None:
        self.seed = seed

    def recipe(self, kind: str) -> Fault:
        return Fault.create(kind, self.seed)

    def apply(self, environment: Any, fault: Fault, task_id: str, title: str) -> Any:
        if fault.kind == "none":
            return environment.create_task(task_id, title, simulate_failure=False)
        if fault.kind == "timeout":
            raise TimeoutError("Simulated API timeout")
        if fault.kind == "rate_limit":
            raise RateLimitError("Simulated HTTP 429")
        if fault.kind == "malformed_payload":
            raise ValueError("Simulated malformed response")
        if fault.kind == "partial_write":
            environment.shadow[task_id] = title
            raise RuntimeError("Simulated failure after partial write")
        if fault.kind == "duplicate_effect":
            environment.tasks[f"{task_id}-dup"] = title
            raise RuntimeError("Simulated duplicate effect")
        if fault.kind == "silent_4xx":
            return {"task_id": task_id, "created": False}
        if fault.kind == "state_drift":
            environment.tasks[f"{task_id}-stale"] = title
            raise TimeoutError("Simulated timeout after stale write")
        raise ValueError(f"unknown fault type: {fault.kind}")
