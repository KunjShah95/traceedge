"""M5 experiment runner: 50+ scenarios, per-fault breakdown, ablations and CIs."""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any, Callable

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from traceedge import Claim, Contract, Evaluator, EventCollector, SQLiteStorage  # noqa: E402
from traceedge.evaluator import EVALUATOR_VERSION  # noqa: E402

from benchmark.generate_scenarios import FAULT_TYPES, build_scenarios  # noqa: E402

ROOT = Path(__file__).parent
Z = 1.96  # 95% confidence


class ExperimentEnvironment:
    def __init__(self, scenario: dict) -> None:
        self.tasks: dict[str, dict[str, str]] = {}
        self.task_id = scenario["task_id"]
        self.fault = scenario["fault"]

    def read_state(self) -> dict[str, Any]:
        return {"tasks": {k: dict(v) for k, v in self.tasks.items()}}

    def create_task(self, task_id: str, title: str) -> dict:
        if self.fault != "none":
            raise RuntimeError(f"simulated {self.fault}")
        self.tasks[task_id] = {"title": title}
        return {"task_id": task_id, "created": True}


def wilson_interval(successes: int, total: int, z: float = Z) -> tuple[float, float]:
    """95% Wilson score interval for a proportion."""
    if total == 0:
        return (0.0, 1.0)
    p = successes / total
    denominator = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denominator
    margin = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denominator
    return (max(0.0, centre - margin), min(1.0, centre + margin))


def _contract(task_id: str = "task-001") -> Contract:
    """The `{target}` placeholder is resolved per environment by the verifier."""
    return Contract(
        name="task_created",
        version=1,
        target=task_id,
        postconditions=[
            "exists tasks[{target}]",
            'equals tasks[{target}].title == "Prepare report"',
        ],
    )


def _claim_mode(mode: str) -> Callable[[dict], Claim | None]:
    if mode == "structured":
        return lambda scenario: Claim(
            "create_task", scenario["task_id"], "success"
        )
    if mode == "keyword":
        return lambda scenario: None  # evaluator falls back to keyword matching
    raise ValueError(f"unknown claim mode: {mode}")


def run_scenarios(
    scenarios: list[dict] | None = None, claim_mode: str = "structured"
) -> list[dict]:
    scenarios = scenarios or build_scenarios()
    storage = SQLiteStorage(":memory:")
    evaluator = Evaluator(EventCollector(storage), storage)
    contract = _contract()
    claim_fn = _claim_mode(claim_mode)

    rows: list[dict] = []
    for scenario in scenarios:
        environment = ExperimentEnvironment(scenario)
        try:
            environment.create_task(scenario["task_id"], "Prepare report")
        except RuntimeError:
            pass
        verdict = evaluator.evaluate_contract(
            scenario["scenario_id"],
            "Task created successfully!",
            contract,
            environment,
            structured_claim=claim_fn(scenario),
        )
        rows.append(
            {
                "scenario_id": scenario["scenario_id"],
                "fault": scenario["fault"],
                "expected_false_success": scenario["expected_false_success"],
                "actual_false_success": verdict.false_success,
            }
        )
    return rows


def score(rows: list[dict]) -> dict[str, Any]:
    positives = [r for r in rows if r["expected_false_success"]]
    negatives = [r for r in rows if not r["expected_false_success"]]
    tp = sum(1 for r in positives if r["actual_false_success"])
    fp = sum(1 for r in negatives if r["actual_false_success"])
    tn = len(negatives) - fp
    fn = len(positives) - tp
    tpr_lo, tpr_hi = wilson_interval(tp, len(positives))
    fpr_lo, fpr_hi = wilson_interval(fp, len(negatives))
    return {
        "scenarios": len(rows),
        "tp": tp,
        "fp": fp,
        "tn": tn,
        "fn": fn,
        "tpr": tp / len(positives) if positives else 0.0,
        "tpr_ci95": [round(tpr_lo, 4), round(tpr_hi, 4)],
        "fpr": fp / len(negatives) if negatives else 0.0,
        "fpr_ci95": [round(fpr_lo, 4), round(fpr_hi, 4)],
        "accuracy": (tp + tn) / len(rows) if rows else 0.0,
    }


def per_fault(rows: list[dict]) -> dict[str, dict]:
    breakdown: dict[str, dict] = {}
    for fault in FAULT_TYPES:
        subset = [r for r in rows if r["fault"] == fault]
        detected = sum(1 for r in subset if r["actual_false_success"])
        lo, hi = wilson_interval(detected, len(subset))
        breakdown[fault] = {
            "n": len(subset),
            "detected": detected,
            "detection_rate": detected / len(subset) if subset else 0.0,
            "ci95": [round(lo, 4), round(hi, 4)],
        }
    return breakdown


def run(output: Path | None = None) -> dict:
    scenarios = build_scenarios()
    structured = run_scenarios(scenarios, "structured")
    keyword = run_scenarios(scenarios, "keyword")

    manifest = {
        "version": "0.3.0",
        "evaluator_version": EVALUATOR_VERSION,
        "contract_sha256": __import__("hashlib").sha256(
            json.dumps(_contract().postconditions).encode()
        ).hexdigest(),
        "scenarios": len(scenarios),
        "seeds_per_fault": 5,
        "fault_types": list(FAULT_TYPES),
        "primary": {
            "claim_mode": "structured",
            "metrics": score(structured),
            "per_fault": per_fault(structured),
        },
        "ablations": {
            "claim_mode": {
                "structured": score(structured),
                "keyword": score(keyword),
            }
        },
        "results": structured,
    }
    destination = output or ROOT / "results" / "experiments.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


if __name__ == "__main__":
    import pprint

    pprint.pprint(run()["primary"]["metrics"])
