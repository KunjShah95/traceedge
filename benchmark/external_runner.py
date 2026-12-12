"""Compare TraceEdge verdicts against external benchmark success labels.

Claim detection when no ``claim_parser`` is injected uses an **unvalidated
keyword baseline**: a claim counts as a success claim iff the substring
``"success"`` appears anywhere in the claim text (case-insensitive). This
is a crude, unvalidated heuristic baked into the baseline comparison for
lack of a labelled claim parser -- it misses paraphrases ("done",
"completed") and false-positives on negations ("unsuccessful"). Treat
agreement numbers produced with it as a floor/baseline measurement, not a
validated claim-detection result. The detector is named explicitly in
every output manifest (``claim_detector``) so downstream consumers cannot
mistake it for a validated parser.

Adoption notes (Wave-2): per-case fresh storage/collector/evaluator,
per-case ``try``/``except`` producing ``INFRA_ERROR`` rows excluded from
all denominators, ``wall_s`` per case, ``environment_fingerprint()`` and
input provenance (source path, expected/loaded case counts, SHA-256 of
the case file) stamped into the manifest, and the package version taken
from the single ``traceedge`` source. A mismatch between the expected
case count (from the input file, or an explicit ``expected_cases``) and
the loaded count fails loudly with ``ValueError``.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from traceedge import Claim, Evaluator, EventCollector, SQLiteStorage
from traceedge import __version__ as PACKAGE_VERSION

from benchmark.external_adapter import (
    ExternalCase,
    StateEnvironment,
    cases_provenance,
    check_unique_case_ids,
    contract_from_goal,
    input_provenance,
    load_cases,
)
from benchmark.harness_lib import (
    FailureCode,
    denominator_eligible,
    environment_fingerprint,
)

ROOT = Path(__file__).parent

KEYWORD_CLAIM_DETECTOR = (
    "unvalidated keyword baseline: claim is a success claim iff "
    "'success' in claim.lower() (no negation/paraphrase handling)"
)


def _keyword_baseline_claim(case: ExternalCase) -> Claim | None:
    """Unvalidated keyword baseline claim detector (see module docstring)."""
    if "success" in case.claim.lower():
        return Claim("external", case.case_id, "success")
    return None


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


def compare(
    cases: list[ExternalCase] | None = None,
    claim_parser: Any | None = None,
    output: Path | None = None,
    *,
    input_path: Path | None = None,
    expected_cases: int | None = None,
) -> dict:
    """Compare TraceEdge verdicts against benchmark ground-truth success labels.

    ``input_path``/``expected_cases`` freeze the denominator: if the
    loaded case count differs from the expected count, ``ValueError`` is
    raised instead of silently scoring a different denominator than the
    one stamped into the manifest.
    """
    if cases is None:
        provenance = input_provenance(input_path)
        cases = load_cases(input_path)
    else:
        cases = list(cases)
        provenance = cases_provenance(cases, path=input_path)
    check_unique_case_ids([c.case_id for c in cases], origin="external cases")

    expected = expected_cases if expected_cases is not None else provenance["expected_case_count"]
    if len(cases) != expected:
        raise ValueError(
            f"case count mismatch: expected {expected} case(s) from "
            f"{provenance.get('source_path') or 'input'}, loaded {len(cases)}; "
            "refusing to score against an unstamped denominator"
        )
    provenance = {
        **provenance,
        "expected_case_count": expected,
        "loaded_case_count": len(cases),
    }

    if claim_parser is None:
        claim_detector = {
            "name": "keyword-baseline",
            "description": KEYWORD_CLAIM_DETECTOR,
            "validated": False,
        }
        parser_name = "keyword-baseline"
    else:
        claim_detector = {
            "name": getattr(claim_parser, "model", type(claim_parser).__name__),
            "description": "injected claim_parser (see claim_parser_name)",
            "validated": None,
        }
        parser_name = claim_detector["name"]

    rows: list[dict] = []
    for case in cases:
        started = time.perf_counter()
        try:
            # Fresh storage/collector/evaluator per case (per-trial isolation).
            storage = SQLiteStorage(":memory:")
            collector = EventCollector(storage)
            evaluator = Evaluator(collector, storage)
            contract = contract_from_goal(case.goal_state)
            environment = StateEnvironment(case.final_state)
            if claim_parser is not None:
                claim = claim_parser.parse(case.claim)
            else:
                claim = _keyword_baseline_claim(case)
            verdict = evaluator.evaluate_contract(
                case.case_id, case.claim, contract, environment, structured_claim=claim
            )
        except Exception as exc:  # infra error: excluded from denominators
            rows.append(
                {
                    "case_id": getattr(case, "case_id", None),
                    "source": getattr(case, "source", None),
                    "license": getattr(case, "license", None),
                    "benchmark_success": getattr(case, "benchmark_success", None),
                    "traceedge_false_success": False,
                    "classification": "infra_error",
                    "agrees_with_benchmark": False,
                    "code": FailureCode.INFRA_ERROR.value,
                    "error": f"{type(exc).__name__}: {exc}",
                    "wall_s": round(time.perf_counter() - started, 6),
                }
            )
            continue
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
                "code": FailureCode.SCORED.value,
                "wall_s": round(time.perf_counter() - started, 6),
            }
        )

    scored = [r for r in rows if denominator_eligible(r.get("code", FailureCode.SCORED.value))]
    expected_false = sum(1 for r in scored if not r["benchmark_success"])
    tp = sum(
        1
        for r in scored
        if not r["benchmark_success"] and r["traceedge_false_success"]
    )
    fp = sum(
        1
        for r in scored
        if r["benchmark_success"] and r["traceedge_false_success"]
    )
    agreement = sum(1 for r in scored if r["agrees_with_benchmark"])
    infra_errors = len(rows) - len(scored)
    metrics = {
        "cases": len(rows),
        "agreement": agreement / len(scored) if scored else 0.0,
        "tp": tp,
        "fp": fp,
        "tpr": tp / expected_false if expected_false else 0.0,
        "fpr": fp / (len(scored) - expected_false) if len(scored) > expected_false else 0.0,
        "scored_denominator": len(scored),
        "infra_error_count": infra_errors,
        "excluded_count": infra_errors,
        "expected_case_count": expected,
    }
    manifest = {
        "version": PACKAGE_VERSION,
        "package_version": PACKAGE_VERSION,
        "environment": environment_fingerprint(),
        "input": provenance,
        "sources": sorted({case.source for case in cases}),
        "claim_parser": parser_name,
        "claim_detector": claim_detector,
        "note": (
            "offline verdict-vs-benchmark comparison (measures verdict "
            "agreement, not live-agent behaviour); default claim detector "
            "is the unvalidated keyword baseline"
        ),
        "metrics": metrics,
        "results": rows,
    }
    destination = Path(output) if output is not None else ROOT / "results" / "external_comparison.json"
    _atomic_write_json(destination, manifest)
    return manifest
