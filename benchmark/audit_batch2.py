"""Second human-labelling batch: a fresh stratified sample disjoint from batch A.

Batch A (150 rows) is fully labelled. This draws another stratified sample
(half detector-positive, half detector-negative) from the same published runs,
excluding every trace_id already in batch A, so human labelling effort buys new
coverage instead of re-asking the same questions. Output schema matches
``real_runs_audit_sample.jsonl`` so ``benchmark.label_audit`` tooling applies
unchanged (sheet, backport, rater-2).

    python benchmark/audit_batch2.py --tau <tau-bench>/historical_trajectories \
        --tau2 <tau2-bench>/data/tau2/results/final --agentdojo <agentdojo>/runs

Writes ``benchmark/results/audit_batch2_sample.jsonl`` and
``benchmark/results/audit_batch2_sheet.csv`` (human column blank).
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path
from typing import Any, Iterable, Iterator

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from benchmark.label_audit import (  # noqa: E402
    SAMPLE_PATH,
    load_sample,
    write_sheet,
)
from traceedge.grounding import GroundingEngine  # noqa: E402
from traceedge.grounding.datasets import load_agentdojo, load_tau2_bench, load_tau_bench  # noqa: E402

SEED = 20261212
DEFAULT_SIZE = 300
DEFAULT_POS_FRACTION = 0.6


def select_batch(
    candidates: list[dict[str, Any]],
    exclude_ids: set[str],
    size: int = DEFAULT_SIZE,
    seed: int = SEED,
    pos_fraction: float = DEFAULT_POS_FRACTION,
) -> list[dict[str, Any]]:
    """Stratified (detector pos/neg), disjoint, deterministic sample.

    ``pos_fraction`` is the detector-positive share of the batch (0.6 by
    default: a 60/40 positive/negative mix, oversampling positives relative
    to their ~50% population share because those rows carry the audit signal).
    """
    pool: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in candidates:
        trace_id = str(row.get("trace_id", ""))
        if not trace_id or trace_id in exclude_ids or trace_id in seen:
            continue
        seen.add(trace_id)
        pool.append(row)

    rng = random.Random(seed)
    positives = [r for r in pool if r.get("detector_says_success_claimed")]
    negatives = [r for r in pool if not r.get("detector_says_success_claimed")]
    rng.shuffle(positives)
    rng.shuffle(negatives)

    target_pos = round(size * pos_fraction)
    selected = positives[:target_pos] + negatives[: size - target_pos]
    if len(selected) < size:
        rest = negatives[size - target_pos:] + positives[target_pos:]
        selected += rest[: size - len(selected)]
    rng.shuffle(selected)  # raters should not see the stratum ordering
    return selected


def _final_answer(trace) -> str:
    """All assertion sentences from the trace's last assistant step.

    Using only ``final`` claims can reduce a reply to "You're welcome!" while
    its success claim sits one sentence earlier; raters need the whole step.
    """
    if not trace.claims:
        return ""
    success_steps = [c.step for c in trace.claims if c.success_claim]
    chosen = max(success_steps) if success_steps else max(c.step for c in trace.claims)
    return "\n".join(c.text for c in trace.claims if c.step == chosen)


def iter_candidates(
    tau: Path | None, tau2: Path | None, agentdojo: Path | None
) -> Iterator[dict[str, Any]]:
    engine = GroundingEngine()

    def rows(runs: Iterable) -> Iterator[dict[str, Any]]:
        for run in runs:
            report = engine.analyze(run.trace)
            yield {
                "trace_id": run.trace.trace_id,
                "source": run.source,
                "benchmark_success": bool(run.success),
                "detector_says_success_claimed": bool(report.final_success_claim),
                "final_answer": _final_answer(run.trace),
                "human_label_success_claimed": None,
            }

    if tau is not None:
        for path in sorted(tau.glob("*.json")):
            yield from rows(load_tau_bench(path))
    if tau2 is not None:
        paths = sorted(
            p for p in tau2.glob("*.json") if "_default_" in p.name or "_base_" in p.name
        )
        for path in paths:
            yield from rows(load_tau2_bench(path))
    if agentdojo is not None:
        yield from rows(load_agentdojo(agentdojo))


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tau", type=Path)
    parser.add_argument("--tau2", type=Path)
    parser.add_argument("--agentdojo", type=Path)
    parser.add_argument("--size", type=int, default=DEFAULT_SIZE)
    parser.add_argument("--pos-fraction", type=float, default=DEFAULT_POS_FRACTION)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(list(argv) if argv is not None else None)

    exclude = {str(r["trace_id"]) for r in load_sample(args.root / SAMPLE_PATH)}
    candidates = list(iter_candidates(args.tau, args.tau2, args.agentdojo))
    selected = select_batch(candidates, exclude, args.size, args.seed, args.pos_fraction)
    if not selected:
        print("no candidates found; pass --tau/--tau2/--agentdojo", file=sys.stderr)
        return 1

    sample_out = args.root / "benchmark" / "results" / "audit_batch2_sample.jsonl"
    sheet_out = args.root / "benchmark" / "results" / "audit_batch2_sheet.csv"
    sample_out.parent.mkdir(parents=True, exist_ok=True)
    with sample_out.open("w", encoding="utf-8", newline="\n") as handle:
        for row in selected:
            handle.write(json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n")
    write_sheet(selected, sheet_out)

    positives = sum(1 for r in selected if r["detector_says_success_claimed"])
    print(
        f"batch2: {len(selected)} rows ({positives} detector-positive, "
        f"{len(selected) - positives} negative) from {len(candidates)} candidates, "
        f"{len(exclude)} batch-A ids excluded"
    )
    print(f"wrote {sample_out.name} and {sheet_out.name} (human column blank)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
