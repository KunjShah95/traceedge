"""RQ5: measure the latency overhead of tracing and verification."""

from __future__ import annotations

import json
import statistics
import tempfile
import time
from pathlib import Path
from typing import Callable

from traceedge import (
    Claim,
    Contract,
    Evaluator,
    EventCollector,
    SQLiteStorage,
    Tracer,
)
from traceedge.agents.custom import TaskEnvironment
from traceedge.evaluator import evaluate_with_contract

ROOT = Path(__file__).parent
ITERATIONS = 200


def _contract() -> Contract:
    return Contract(
        name="task_created",
        version=1,
        target="task-001",
        postconditions=[
            "exists tasks[{target}]",
            'equals tasks[{target}].title == "Prepare report"',
        ],
    )


def _stats(timings_ms: list[float]) -> dict:
    ordered = sorted(timings_ms)
    p95_index = max(0, min(len(ordered) - 1, int(round(0.95 * len(ordered))) - 1))
    return {
        "n": len(timings_ms),
        "mean_ms": round(statistics.fmean(timings_ms), 4),
        "median_ms": round(statistics.median(timings_ms), 4),
        "p95_ms": round(ordered[p95_index], 4),
        "min_ms": round(ordered[0], 4),
        "max_ms": round(ordered[-1], 4),
    }


def _measure(iteration: Callable[[int], None], n: int) -> list[float]:
    timings: list[float] = []
    for index in range(n):
        started = time.perf_counter()
        iteration(index)
        timings.append((time.perf_counter() - started) * 1000)
    return timings


def run(n: int = ITERATIONS, output: Path | None = None) -> dict:
    contract = _contract()
    claim = Claim("create_task", "task-001", "success")

    def baseline(_: int) -> None:
        environment = TaskEnvironment()
        environment.create_task("task-001", "Prepare report")

    def trace_only(_: int) -> None:
        environment = TaskEnvironment()
        storage = SQLiteStorage(":memory:")
        tracer = Tracer(EventCollector(storage))
        with tracer.start_trace("overhead"):
            with tracer.span("create_task"):
                environment.create_task("task-001", "Prepare report")
        storage.close()

    def trace_and_verify(_: int) -> None:
        environment = TaskEnvironment()
        storage = SQLiteStorage(":memory:")
        tracer = Tracer(EventCollector(storage))
        with tracer.start_trace("overhead"):
            with tracer.span("create_task"):
                environment.create_task("task-001", "Prepare report")
        evaluate_with_contract(
            "Task created successfully!",
            contract,
            environment,
            structured_claim=claim,
        )
        storage.close()

    temp_dir = tempfile.mkdtemp(prefix="traceedge-overhead-")

    def full_pipeline(index: int) -> None:
        environment = TaskEnvironment()
        storage = SQLiteStorage(str(Path(temp_dir) / f"run-{index}.db"))
        collector = EventCollector(storage)
        tracer = Tracer(collector)
        with tracer.start_trace("overhead"):
            with tracer.span("create_task"):
                environment.create_task("task-001", "Prepare report")
        Evaluator(collector, storage).evaluate_contract(
            "overhead-trace",
            "Task created successfully!",
            contract,
            environment,
            structured_claim=claim,
        )
        storage.close()

    measurements = {
        "baseline": _measure(baseline, n),
        "trace_only": _measure(trace_only, n),
        "trace_and_verify": _measure(trace_and_verify, n),
        "full_pipeline_sqlite": _measure(full_pipeline, n),
    }
    summary = {name: _stats(values) for name, values in measurements.items()}
    baseline_mean = summary["baseline"]["mean_ms"]
    overhead = {
        name: round(stats["mean_ms"] - baseline_mean, 4)
        for name, stats in summary.items()
        if name != "baseline"
    }
    events_per_run = 4  # agent_start, span start, span end, agent_end
    throughput = round(
        events_per_run * n / max(1e-9, sum(measurements["trace_only"]) / 1000), 1
    )
    manifest = {
        "version": "0.2.0",
        "iterations": n,
        "environment": "windows-laptop-rtx4060",
        "summary": summary,
        "overhead_vs_baseline_ms": overhead,
        "trace_events_per_second": throughput,
        "note": "Timings are machine-dependent wall-clock measurements, not guarantees.",
    }
    destination = output or ROOT / "results" / "overhead.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


if __name__ == "__main__":
    result = run()
    print(json.dumps(result["summary"], indent=2))
    print("overhead vs baseline (ms):", result["overhead_vs_baseline_ms"])
    print("trace events/sec:", result["trace_events_per_second"])
