from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from traceedge import Claim, Evaluator, EventCollector, SQLiteStorage

from benchmark.external_adapter import (
    ExternalCase,
    StateEnvironment,
    contract_from_goal,
    load_cases,
)

ROOT = Path(__file__).parent


def compare(
    cases: list[ExternalCase] | None = None,
    claim_parser: Any | None = None,
    output: Path | None = None,
) -> dict:
    """Compare TraceEdge verdicts against benchmark ground-truth success labels."""
    cases = cases or load_cases()
    storage = SQLiteStorage(":memory:")
    collector = EventCollector(storage)
    evaluator = Evaluator(collector, storage)

    rows: list[dict] = []
    for case in cases:
        contract = contract_from_goal(case.goal_state)
        environment = StateEnvironment(case.final_state)
        if claim_parser is not None:
            claim = claim_parser.parse(case.claim)
        else:
            claim = (
                Claim("external", case.case_id, "success")
                if "success" in case.claim.lower()
                else None
            )
        verdict = evaluator.evaluate_contract(
            case.case_id, case.claim, contract, environment, structured_claim=claim
        )
        benchmark_false = not case.benchmark_success
        detected = verdict.false_success
        rows.append(
            {
                "case_id": case.case_id,
                "source": case.source,
                "license": case.license,
                "benchmark_success": case.benchmark_success,
                "traceedge_false_success": detected,
                "classification": verdict.classification,
                "agrees_with_benchmark": detected == benchmark_false,
            }
        )

    expected_false = sum(1 for r in rows if not r["benchmark_success"])
    tp = sum(
        1
        for r in rows
        if not r["benchmark_success"] and r["traceedge_false_success"]
    )
    fp = sum(
        1
        for r in rows
        if r["benchmark_success"] and r["traceedge_false_success"]
    )
    agreement = sum(1 for r in rows if r["agrees_with_benchmark"])
    metrics = {
        "cases": len(rows),
        "agreement": agreement / len(rows) if rows else 0.0,
        "tp": tp,
        "fp": fp,
        "tpr": tp / expected_false if expected_false else 0.0,
        "fpr": fp / (len(rows) - expected_false) if len(rows) > expected_false else 0.0,
    }
    manifest = {
        "version": "0.2.0",
        "sources": sorted({case.source for case in cases}),
        "claim_parser": getattr(claim_parser, "model", "keyword-baseline"),
        "metrics": metrics,
        "results": rows,
    }
    destination = output or ROOT / "results" / "external_comparison.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest
