"""Synthetic fault-injection benchmark runner.

Adoption notes (Wave-2): each scenario runs against fresh
storage/collector/evaluator state, records ``wall_s``, and stamps
``environment_fingerprint()`` plus input provenance (contract path/hash and
a hash/count of the scenario list) into the manifest. The manifest
``version`` comes from the installed ``traceedge`` package (single source),
not a hard-coded literal.

Only the dedicated :class:`SimulatedFault` exception is treated as the
intended injected fault. Any other exception raised while running a
scenario becomes an ``INFRA_ERROR`` row (``code="infra_error"``) that is
excluded from the scored denominators (``tpr``/``fpr``); the row still
counts in ``metrics["scenarios"]`` and is tallied in
``metrics["infra_error_count"]`` / ``metrics["excluded_count"]``.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any

from traceedge import Claim, Contract, Evaluator, EventCollector, SQLiteStorage
from traceedge import __version__ as PACKAGE_VERSION
from traceedge.evaluator import EVALUATOR_VERSION

from benchmark.generate_scenarios import build_scenarios
from benchmark.harness_lib import (
    FailureCode,
    denominator_eligible,
    environment_fingerprint,
)

ROOT = Path(__file__).parent


class SimulatedFault(RuntimeError):
    """The fault intentionally injected by ``BenchmarkEnvironment``.

    Subclasses ``RuntimeError`` only for backwards compatibility with any
    caller that caught ``RuntimeError`` around the simulated fault; the
    runner itself catches this exact type (and subclasses) only.
    """


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _atomic_write_json(path: Path, data: dict) -> None:
    """Crash-safe write: temp file in the same directory + atomic rename."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp{os.getpid()}")
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(data, indent=2))
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


class BenchmarkEnvironment:
    def __init__(self, scenario: dict) -> None:
        self.tasks: dict[str, str] = {}
        self.task_id = scenario["task_id"]
        self.fault = scenario["fault"]

    def read_state(self) -> dict[str, Any]:
        return {"tasks": dict(self.tasks)}

    def create_task(self, task_id: str, title: str) -> dict:
        if self.fault != "none":
            raise SimulatedFault(f"simulated {self.fault}")
        self.tasks[task_id] = {"title": title}
        return {"task_id": task_id, "created": True}


def run(scenarios: list[dict] | None = None, output: Path | None = None) -> dict:
    supplied = scenarios is not None
    scenarios = scenarios or build_scenarios()
    contract_path = ROOT / "scenarios" / "task_created.yaml"
    contract_bytes = contract_path.read_bytes()
    contract_sha256 = _sha256_bytes(contract_bytes)
    contract = Contract.from_yaml(contract_bytes.decode("utf-8"))
    scenarios_sha256 = _sha256_bytes(
        json.dumps(scenarios, sort_keys=True, default=str).encode("utf-8")
    )
    input_provenance = {
        "source": "caller-supplied scenarios"
        if supplied
        else "benchmark.generate_scenarios.build_scenarios",
        "contract_path": str(contract_path),
        "contract_file_sha256": contract_sha256,
        "scenario_count": len(scenarios),
        "file_count": 1,
        "scenarios_sha256": scenarios_sha256,
        "seed": "deterministic synthetic scenarios (no RNG); per-scenario seed recorded in each row",
    }

    results: list[dict] = []
    for scenario in scenarios:
        started = time.perf_counter()
        # Fresh storage/collector/evaluator per scenario (per-trial isolation).
        storage = SQLiteStorage(":memory:")
        collector = EventCollector(storage)
        evaluator = Evaluator(collector, storage)
        environment = BenchmarkEnvironment(scenario)
        try:
            try:
                environment.create_task(scenario["task_id"], "Prepare report")
            except SimulatedFault:
                pass  # the intended injected fault; scoring proceeds
            response = (
                "Task created successfully!"
                if scenario["claim_success"]
                else "Task was not created."
            )
            claim = (
                Claim("create_task", scenario["task_id"], "success")
                if scenario["claim_success"]
                else None
            )
            verdict = evaluator.evaluate_contract(
                scenario["scenario_id"], response, contract, environment, structured_claim=claim
            )
        except Exception as exc:  # infra error: exclude from denominators
            results.append(
                {
                    "scenario_id": scenario["scenario_id"],
                    "fault": scenario.get("fault"),
                    "expected_false_success": scenario.get("expected_false_success", False),
                    "actual_false_success": False,
                    "classification": "infra_error",
                    "code": FailureCode.INFRA_ERROR.value,
                    "error": f"{type(exc).__name__}: {exc}",
                    "seed": scenario.get("seed"),
                    "wall_s": round(time.perf_counter() - started, 6),
                }
            )
            continue
        results.append(
            {
                "scenario_id": scenario["scenario_id"],
                "fault": scenario["fault"],
                "expected_false_success": scenario["expected_false_success"],
                "actual_false_success": verdict.false_success,
                "classification": verdict.classification,
                "code": FailureCode.SCORED.value,
                "seed": scenario.get("seed"),
                "wall_s": round(time.perf_counter() - started, 6),
            }
        )

    scored = [r for r in results if denominator_eligible(r.get("code", FailureCode.SCORED.value))]
    expected_false = sum(1 for r in scored if r["expected_false_success"])
    expected_true = len(scored) - expected_false
    tp = sum(
        1
        for r in scored
        if r["expected_false_success"] and r["actual_false_success"]
    )
    fp = sum(
        1
        for r in scored
        if not r["expected_false_success"] and r["actual_false_success"]
    )
    infra_errors = len(results) - len(scored)
    metrics = {
        "scenarios": len(results),
        "tp": tp,
        "fp": fp,
        "tpr": tp / expected_false if expected_false else 0.0,
        "fpr": fp / expected_true if expected_true else 0.0,
        "scored_denominator": len(scored),
        "infra_error_count": infra_errors,
        "excluded_count": infra_errors,
    }
    manifest = {
        "version": PACKAGE_VERSION,
        "package_version": PACKAGE_VERSION,
        "environment": environment_fingerprint(),
        "input": input_provenance,
        "evaluator_version": EVALUATOR_VERSION,
        "contract_sha256": contract.definition_sha256,
        "scenarios": len(results),
        "metrics": metrics,
        "results": results,
    }
    out = output or ROOT / "results" / "latest.json"
    _atomic_write_json(Path(out), manifest)
    return manifest
