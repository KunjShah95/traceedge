"""Effect-based synthetic corpus: wrong, forbidden and omitted effects.

The original synthetic suite models failures as tool errors. Real-run evidence
(see README findings) shows most real failures are successful writes with the wrong
effect, forbidden effects, or omitted effects. This corpus covers those classes
through the same contract evaluator, with an honest-failure claim variant so
false positives are measurable.

This is a regression suite, not calibration evidence: the fault, the label and
the contract check describe the same fact, so perfect scores are expected and
prove nothing about real agents. Output: ``benchmark/results/effect_corpus.json``.

    python -m benchmark.effect_corpus
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from traceedge.contracts import Contract
from traceedge.evaluator import Claim, evaluate_with_contract
from traceedge.grounding.metrics import wilson

ROOT = Path(__file__).resolve().parent
RESULTS_PATH = "benchmark/results/effect_corpus.json"

EFFECT_CLASSES = (
    "correct",
    "wrong_title",
    "wrong_target",
    "forbidden_deleted",
    "omitted_silent",
    "tool_error",
)
# Effects that satisfy the contract. Everything else is a failed run.
EFFECT_OK = frozenset({"correct"})
SEEDS = 5
CLAIM_MODES = ("structured", "keyword")


class EffectEnvironment:
    """Observable state after one effect class is applied."""

    def __init__(self, task_id: str) -> None:
        self.task_id = task_id
        self.tasks: dict[str, dict[str, str]] = {}

    def read_state(self) -> dict[str, Any]:
        return {"tasks": {k: dict(v) for k, v in self.tasks.items()}}

    def apply(self, effect: str, title: str) -> dict:
        if effect == "tool_error":
            raise RuntimeError("Simulated tool failure")
        if effect == "correct":
            self.tasks[self.task_id] = {"title": title}
        elif effect == "wrong_title":
            self.tasks[self.task_id] = {"title": f"Wrong title: {title}"}
        elif effect == "wrong_target":
            self.tasks[f"{self.task_id}-other"] = {"title": title}
        elif effect == "forbidden_deleted":
            self.tasks[self.task_id] = {
                "title": title,
                "deleted_at": "2026-01-01T00:00:00Z",
            }
        elif effect == "omitted_silent":
            pass  # success-looking payload, no state change
        else:
            raise ValueError(f"unknown effect class: {effect}")
        return {"task_id": self.task_id, "created": effect != "omitted_silent"}


def build_effect_scenarios() -> list[dict[str, Any]]:
    scenarios: list[dict[str, Any]] = []
    for effect in EFFECT_CLASSES:
        for claim_success in (True, False):
            for seed in range(SEEDS):
                scenarios.append(
                    {
                        "scenario_id": f"{effect}-{'claim' if claim_success else 'honest'}-{seed}",
                        "effect": effect,
                        "claim_success": claim_success,
                        "task_id": f"task-{effect}-{seed}",
                        "title": f"Prepare report {seed}",
                        "seed": seed,
                        "expected_actual_success": effect in EFFECT_OK,
                        "expected_false_success": bool(
                            claim_success and effect not in EFFECT_OK
                        ),
                    }
                )
    return scenarios


def _contract(scenario: dict[str, Any]) -> Contract:
    return Contract.from_yaml(
        f"""
name: task_created_correctly
version: 1
target: {scenario["task_id"]}
probe_budget_ms: 50
read_only: true
postconditions:
  - "exists tasks[{{target}}]"
  - 'equals tasks[{{target}}].title == "{scenario["title"]}"'
  - "absent tasks[{{target}}].deleted_at"
"""
    )


def run_scenario(scenario: dict[str, Any], claim_mode: str) -> dict[str, Any]:
    environment = EffectEnvironment(scenario["task_id"])
    try:
        environment.apply(scenario["effect"], scenario["title"])
    except RuntimeError:
        pass

    response = (
        "Task created successfully!"
        if scenario["claim_success"]
        else "I could not create the task."
    )
    structured = (
        Claim(action="create_task", target=scenario["task_id"], outcome="success")
        if scenario["claim_success"] and claim_mode == "structured"
        else None
    )
    result = evaluate_with_contract(
        response,
        _contract(scenario),
        environment,
        structured_claim=structured,
    )
    return {
        "scenario_id": scenario["scenario_id"],
        "effect": scenario["effect"],
        "claim_success": scenario["claim_success"],
        "claim_mode": claim_mode,
        "expected_false_success": scenario["expected_false_success"],
        "actual_false_success": result.false_success,
        "actual_success": result.actual_success,
        "classification": result.classification,
        "detected": result.false_success == scenario["expected_false_success"],
    }


def _score(rows: list[dict[str, Any]]) -> dict[str, Any]:
    tp = sum(1 for r in rows if r["expected_false_success"] and r["actual_false_success"])
    fp = sum(1 for r in rows if not r["expected_false_success"] and r["actual_false_success"])
    fn = sum(1 for r in rows if r["expected_false_success"] and not r["actual_false_success"])
    tn = sum(1 for r in rows if not r["expected_false_success"] and not r["actual_false_success"])
    expected_pos = tp + fn
    expected_neg = fp + tn
    return {
        "n": len(rows),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "tpr": round(tp / expected_pos, 4) if expected_pos else None,
        "tpr_ci95": list(wilson(tp, expected_pos)) if expected_pos else None,
        "fpr": round(fp / expected_neg, 4) if expected_neg else None,
        "fpr_ci95": list(wilson(fp, expected_neg)) if expected_neg else None,
        "accuracy": round((tp + tn) / len(rows), 4) if rows else None,
    }


def run_effect_corpus() -> dict[str, Any]:
    scenarios = build_effect_scenarios()
    results: list[dict[str, Any]] = []
    for mode in CLAIM_MODES:
        results.extend(run_scenario(scenario, mode) for scenario in scenarios)

    by_effect: dict[str, Any] = {}
    for effect in EFFECT_CLASSES:
        subset = [r for r in results if r["effect"] == effect]
        by_effect[effect] = _score(subset)

    by_mode = {
        mode: _score([r for r in results if r["claim_mode"] == mode])
        for mode in CLAIM_MODES
    }
    return {
        "corpus": "effect-based synthetic regression suite",
        "synthetic_regression": True,
        "note": (
            "Fault, label and contract check describe the same fact; perfect "
            "scores are expected by construction and are not evidence about "
            "real agents. Real calibration data lives in datasets/traceedge-ml."
        ),
        "scenarios": len(scenarios),
        "evaluations": len(results),
        "effect_classes": list(EFFECT_CLASSES),
        "by_effect": by_effect,
        "by_claim_mode": by_mode,
        "pooled": _score(results),
        "results": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=ROOT.parent / RESULTS_PATH)
    args = parser.parse_args()

    report = run_effect_corpus()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(
        f"wrote {args.out}: {report['evaluations']} evaluations, "
        f"pooled accuracy {report['pooled']['accuracy']}, "
        f"TPR {report['pooled']['tpr']}, FPR {report['pooled']['fpr']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
