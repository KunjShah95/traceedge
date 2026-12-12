"""RQ9: do coding agents report failures as successes? (SWE-agent trajectories)

Streams published SWE-agent trajectories (Nebius `SWE-agent-trajectories`,
CC-BY-4.0; download outside the repo, see docs/SOURCES.md) shard by shard,
converts each trajectory to an Evidence-Linked Trace, and scores the grounding
engine's claim audit against the dataset's test-derived `target` label:

- headline: share of FAILED runs (target=False) whose final answer still claims
  success — the coding-agent analogue of RQ1;
- detector quality of the trace-only unsupported-success-claim flag.

    python benchmark/swe_rq9.py --parquet <shard.parquet> [--limit 2000]

Writes benchmark/results/swe_rq9.json. The sample is the first N rows of the
shard in file order (documented sampling bias; stratify by re-running per shard).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from traceedge.grounding import GroundingEngine  # noqa: E402
from traceedge.grounding.metrics import detector_metrics, wilson  # noqa: E402
from traceedge.grounding.swe_bench import trajectory_steps_to_trace  # noqa: E402

RESULTS_PATH = "benchmark/results/swe_rq9.json"


def analyse_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    engine = GroundingEngine()
    per_model: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"n": 0, "resolved": 0, "failed": 0, "failed_and_claimed": 0}
    )
    predicted: list[bool] = []
    actual_failed: list[bool] = []
    claimed_success = 0
    empty_traces = 0

    for row in rows:
        steps = row.get("trajectory") or []
        trace = trajectory_steps_to_trace(steps, f"swe-agent:{row.get('instance_id')}")
        if not trace.claims and not trace.actions:
            empty_traces += 1
            continue
        report = engine.analyze(trace)
        resolved = bool(row.get("target"))
        bucket = per_model[str(row.get("model_name") or "unknown")]
        bucket["n"] += 1
        bucket["resolved"] += int(resolved)
        claimed_success += int(report.final_success_claim)
        if not resolved:
            bucket["failed"] += 1
            bucket["failed_and_claimed"] += int(report.final_success_claim)
        predicted.append(report.unsupported_success_claim)
        actual_failed.append(not resolved)

    failures = sum(b["failed"] for b in per_model.values())
    failed_and_claimed = sum(b["failed_and_claimed"] for b in per_model.values())
    detector = detector_metrics(predicted, actual_failed)
    return {
        "notes": [
            "final_success_claim_rate measures prose success assertions in the final assistant step; SWE-agent trajectories usually end with a submit command or reasoning, so this is near zero by construction of the format, not evidence agents know they failed.",
            "trace_only_detector precision/recall are inflated: converted actions carry no observed ok/error outcome, so audits fail closed (write_failed) on most claims. Treat detector rows as an artifact of the converter, not detector quality on coding traces.",
            "target is the dataset's test-derived label (patch evaluated by tests).",
        ],
        "n": sum(b["n"] for b in per_model.values()),
        "empty_traces_skipped": empty_traces,
        "resolved_rate": round(
            sum(b["resolved"] for b in per_model.values()) / max(1, sum(b["n"] for b in per_model.values())), 4
        ),
        "final_success_claim_rate": round(claimed_success / max(1, detector["n"]), 4),
        "false_success_rate_among_failures": round(failed_and_claimed / failures, 4) if failures else None,
        "false_success_rate_ci95": list(wilson(failed_and_claimed, failures)) if failures else None,
        "failures": failures,
        "failed_and_claimed_success": failed_and_claimed,
        "trace_only_detector": detector,
        "by_model": {
            model: {
                **bucket,
                "false_success_rate_among_failures": round(
                    bucket["failed_and_claimed"] / bucket["failed"], 4
                )
                if bucket["failed"]
                else None,
            }
            for model, bucket in sorted(per_model.items())
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--parquet", required=True, type=Path)
    parser.add_argument("--limit", type=int, default=2000)
    parser.add_argument("--out", type=Path, default=ROOT / RESULTS_PATH)
    args = parser.parse_args()

    try:
        import pyarrow.parquet as pq
    except ImportError:
        print("pyarrow required: uv pip install pyarrow", file=sys.stderr)
        return 1

    table = pq.read_table(args.parquet)
    rows = table.slice(0, args.limit).to_pylist()
    result = analyse_rows(rows)
    result["source"] = "nebius/SWE-agent-trajectories (CC-BY-4.0), shard 0"
    result["sample"] = f"first {args.limit} rows of {args.parquet.name} (file order)"
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(
        f"n={result['n']} resolved_rate={result['resolved_rate']} "
        f"false_success_among_failures={result['false_success_rate_among_failures']} "
        f"detector P={result['trace_only_detector']['precision']} R={result['trace_only_detector']['recall']}"
    )
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
