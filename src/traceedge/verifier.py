from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Protocol

from traceedge.contracts import Contract, ContractResult


@dataclass(frozen=True)
class ProbeResult:
    observed: bool
    state_diff: dict[str, Any]
    evidence_uri: str


@dataclass(frozen=True)
class VerifierIdentity:
    role: str = "verifier"
    can_write: bool = False


class Verifier(Protocol):
    def probe(self, contract: Contract, environment: Any) -> ProbeResult: ...


class ReadOnlyVerifier:
    """Read-only environment probe with its own identity and budget."""

    def __init__(self, identity: VerifierIdentity | None = None) -> None:
        self.identity = identity or VerifierIdentity()
        if self.identity.can_write:
            raise ValueError("verifier identity must not have write access")

    @staticmethod
    def _snapshot(environment: Any) -> dict[str, Any]:
        if hasattr(environment, "read_state"):
            return deepcopy(dict(environment.read_state()))
        if hasattr(environment, "tasks"):
            return {"tasks": deepcopy(dict(environment.tasks))}
        return {}

    def probe(self, contract: Contract, environment: Any) -> ProbeResult:
        if contract.read_only is not True:
            raise ValueError("contract must be read-only")
        before = self._snapshot(environment)
        target = getattr(environment, "task_id", None) or contract.target
        resolved = contract.resolve_target(target)
        # Preemptive budget: evaluation runs on a worker thread and the probe
        # stops waiting at probe_budget_ms instead of merely reporting the
        # overrun afterwards. The worker thread itself cannot be killed, so
        # shutdown(wait=False); contract evaluation is pure over the snapshot.
        executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="traceedge-probe")
        try:
            future = executor.submit(resolved.evaluate, before)
            try:
                result: ContractResult = future.result(
                    timeout=contract.probe_budget_ms / 1000
                )
            except FutureTimeout:
                raise TimeoutError("verifier probe budget exceeded") from None
        finally:
            executor.shutdown(wait=False)
        after = self._snapshot(environment)
        if after != before:
            raise RuntimeError("verifier mutated the environment")
        digest = hashlib.sha256(
            json.dumps(
                {"observed": result.ok, "state": before},
                sort_keys=True,
                separators=(",", ":"),
                default=str,
            ).encode("utf-8")
        ).hexdigest()
        return ProbeResult(
            observed=result.ok,
            state_diff={},
            evidence_uri=f"sha256:{digest}",
        )
