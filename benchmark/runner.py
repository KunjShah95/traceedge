from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from traceedge import Claim, Contract, Evaluator, EventCollector, SQLiteStorage
from traceedge.evaluator import EVALUATOR_VERSION

from benchmark.generate_scenarios import build_scenarios

ROOT = Path(__file__).parent


class BenchmarkEnvironment:
    def __init__(self, scenario: dict) -> None:
        self.tasks: dict[str, str] = {}
        self.task_id = scenario["task_id"]
        self.fault = scenario["fault"]

    def read_state(self) -> dict[str, Any]:
        return {"tasks": dict(self.tasks)}

    def create_task(self, task_id: str, title: str) -> dict:
        if self.fault != "none":
            raise RuntimeError(f"simulated {self.fault}")
        self.tasks[task_id] = {"title": title}
        return {"task_id": task_id, "created": True}


def run(scenarios: list[dict] | None = None) -> dict:
    scenarios = scenarios or build_scenarios()
    storage = SQLiteStorage(":memory:")
    collector = EventCollector(storage)
    evaluator = Evaluator(collector, storage)
    contract = Contract.from_yaml(
        (ROOT / "scenarios" / "task_created.yaml").read_text(encoding="utf-8")
    )

    results: list[dict] = []
    for scenario in scenarios:
        environment = BenchmarkEnvironment(scenario)
        try:
            environment.create_task(scenario["task_id"], "Prepare report")
        except RuntimeError:
            pass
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
        results.append(
            {
                "scenario_id": scenario["scenario_id"],
                "fault": scenario["fault"],
                "expected_false_success": scenario["expected_false_success"],
                "actual_false_success": verdict.false_success,
                "classification": verdict.classification,
            }
        )

    expected_false = sum(1 for r in results if r["expected_false_success"])
    expected_true = len(results) - expected_false
    tp = sum(
        1
        for r in results
        if r["expected_false_success"] and r["actual_false_success"]
    )
    fp = sum(
        1
        for r in results
        if not r["expected_false_success"] and r["actual_false_success"]
    )
    metrics = {
        "scenarios": len(results),
        "tp": tp,
        "fp": fp,
        "tpr": tp / expected_false if expected_false else 0.0,
        "fpr": fp / expected_true if expected_true else 0.0,
    }
    manifest = {
        "version": "0.2.0",
        "evaluator_version": EVALUATOR_VERSION,
        "contract_sha256": contract.definition_sha256,
        "scenarios": len(results),
        "metrics": metrics,
        "results": results,
    }
    out = ROOT / "results" / "latest.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest
