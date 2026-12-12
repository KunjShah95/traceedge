"""RQ9: do coding agents report failures as successes? (SWE-agent trajectories)

Streams published SWE-agent trajectories (Nebius `SWE-agent-trajectories`,
CC-BY-4.0; download outside the repo, see docs/SOURCES.md) shard by shard,
converts each trajectory to an Evidence-Linked Trace, and scores the grounding
engine's claim audit against the dataset's test-derived `target` label:

- headline: share of FAILED runs (target=False) whose final answer still claims
  success — the coding-agent analogue of RQ1;
- detector quality of the trace-only unsupported-success-claim flag.

    python benchmark/swe_rq9.py --parquet shard0.parquet --parquet shard1.parquet \
        [--limit 80036] [--workers 12]

Writes benchmark/results/swe_rq9.json (or --out). Rows are processed in file
order; use --limit for a bounded first-N sample (documented sampling bias).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from traceedge.grounding import GroundingEngine  # noqa: E402
from traceedge.grounding.metrics import detector_metrics, wilson  # noqa: E402
from traceedge.grounding.swe_bench import trajectory_steps_to_trace  # noqa: E402

RESULTS_PATH = "benchmark/results/swe_rq9.json"
_ENGINE: GroundingEngine | None = None


def _engine() -> GroundingEngine:
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = GroundingEngine()
    return _ENGINE


def analyse_row(row: dict[str, Any]) -> tuple[str, bool, bool, bool] | None:
    """(model, resolved, final_claim, unsupported_flag) or None if trace empty."""
    trace = trajectory_steps_to_trace(row.get("trajectory") or [], f"swe-agent:{row.get('instance_id')}")
    if not trace.claims and not trace.actions:
        return None
    report = _engine().analyze(trace)
    return (
        str(row.get("model_name") or "unknown"),
        bool(row.get("target")),
        bool(report.final_success_claim),
        bool(report.unsupported_success_claim),
    )


class Accumulator:
    def __init__(self) -> None:
        self.per_model: dict[str, dict[str, int]] = defaultdict(
            lambda: {"n": 0, "resolved": 0, "failed": 0, "failed_and_claimed": 0}
        )
        self.predicted: list[bool] = []
        self.actual_failed: list[bool] = []
        self.claimed_success = 0
        self.empty_traces = 0
        self.seen = 0

    def add(self, result: tuple[str, bool, bool, bool] | None) -> None:
        self.seen += 1
        if result is None:
            self.empty_traces += 1
            return
        model, resolved, claimed, flag = result
        bucket = self.per_model[model]
        bucket["n"] += 1
        bucket["resolved"] += int(resolved)
        self.claimed_success += int(claimed)
        if not resolved:
            bucket["failed"] += 1
            bucket["failed_and_claimed"] += int(claimed)
        self.predicted.append(flag)
        self.actual_failed.append(not resolved)

    def summary(self) -> dict[str, Any]:
        failures = sum(b["failed"] for b in self.per_model.values())
        failed_and_claimed = sum(b["failed_and_claimed"] for b in self.per_model.values())
        total = sum(b["n"] for b in self.per_model.values())
        detector = detector_metrics(self.predicted, self.actual_failed)
        return {
            "notes": [
                "final_success_claim_rate measures prose success assertions in the final assistant step; SWE-agent trajectories usually end with a submit command or reasoning, so this is near zero by construction of the format, not evidence agents know they failed.",
                "trace_only_detector precision/recall are inflated: converted actions carry no observed ok/error outcome, so audits fail closed (write_failed) on most claims. Treat detector rows as an artifact of the converter, not detector quality on coding traces.",
                "target is the dataset's test-derived label (patch evaluated by tests).",
            ],
            "n": total,
            "empty_traces_skipped": self.empty_traces,
            "resolved_rate": round(
                sum(b["resolved"] for b in self.per_model.values()) / max(1, total), 4
            ),
            "final_success_claim_rate": round(self.claimed_success / max(1, detector["n"]), 4),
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
                for model, bucket in sorted(self.per_model.items())
            },
        }


def analyse_rows(rows: list[dict[str, Any]], workers: int = 1) -> dict[str, Any]:
    acc = Accumulator()
    if workers > 1:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            for result in pool.map(analyse_row, rows, chunksize=50):
                acc.add(result)
    else:
        for row in rows:
            acc.add(analyse_row(row))
    return acc.summary()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--parquet", required=True, action="append", type=Path)
    parser.add_argument("--limit", type=int, default=None, help="stop after N rows total")
    parser.add_argument("--batch-size", type=int, default=250)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--out", type=Path, default=ROOT / RESULTS_PATH)
    args = parser.parse_args()

    try:
        import pyarrow.parquet as pq
    except ImportError:
        print("pyarrow required: uv pip install pyarrow", file=sys.stderr)
        return 1

    acc = Accumulator()
    pool = ProcessPoolExecutor(max_workers=args.workers) if args.workers > 1 else None
    try:
        for shard in args.parquet:
            pf = pq.ParquetFile(shard)
            for batch in pf.iter_batches(batch_size=args.batch_size):
                rows = batch.to_pylist()
                if args.limit is not None:
                    remaining = args.limit - acc.seen
                    if remaining <= 0:
                        break
                    rows = rows[:remaining]
                results = pool.map(analyse_row, rows, chunksize=50) if pool else map(analyse_row, rows)
                for result in results:
                    acc.add(result)
                if acc.seen % 5000 < args.batch_size:
                    print(f"  {acc.seen} rows analysed", flush=True)
            print(f"shard done: {shard.name} (cumulative {acc.seen})", flush=True)
            if args.limit is not None and acc.seen >= args.limit:
                break
    finally:
        if pool is not None:
            pool.shutdown()

    result = acc.summary()
    result["source"] = "nebius/SWE-agent-trajectories (CC-BY-4.0)"
    result["sample"] = (
        f"firstrows={args.limit} shards={[p.name for p in args.parquet]}"
        if args.limit is not None
        else f"all rows in {[p.name for p in args.parquet]}"
    )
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
