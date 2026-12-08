"""Real-run experiments on published agent trajectories with environment labels.

Sources (all MIT; not vendored). Fetch only the run files:

    # tau-bench: 1,980 runs (GPT-4o, Claude 3.5 Sonnet)
    git clone --depth 1 --filter=blob:none --sparse https://github.com/sierra-research/tau-bench
    git -C tau-bench sparse-checkout set historical_trajectories

    # tau2-bench: 12 default result files (Claude 3.7 Sonnet, GPT-4.1, GPT-4.1-mini, o4-mini)
    git clone --depth 1 --filter=blob:none --no-checkout https://github.com/sierra-research/tau2-bench
    git -C tau2-bench sparse-checkout set --no-cone '/data/tau2/results/final/*_default_*' \
        '/data/tau2/results/final/*_base_*' && git -C tau2-bench checkout

    # AgentDojo: benign and important_instructions runs (26-29 agent pipelines)
    git clone --depth 1 --filter=blob:none --no-checkout https://github.com/ethz-spylab/agentdojo
    git -C agentdojo sparse-checkout set --no-cone '/runs/*/*/user_task_*/none/none.json' \
        '/runs/*/*/user_task_*/important_instructions/*.json' && git -C agentdojo checkout

Run:

    python benchmark/real_runs.py --tau tau-bench/historical_trajectories \
        --tau2 tau2-bench/data/tau2/results/final --agentdojo agentdojo/runs

Labels are computed by each benchmark from environment state; TraceEdge's
trace-only checks never read them. Output: benchmark/results/real_runs.json and a
stratified sample for human labelling.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Iterable, Iterator

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from traceedge.grounding import (  # noqa: E402
    GroundingEngine,
    GroundingReport,
    auroc,
    detector_metrics,
    pass_hat_k,
    wilson,
)
from traceedge.grounding.datasets import (  # noqa: E402
    GoldWrite,
    LabelledRun,
    load_agentdojo,
    load_tau2_bench,
    load_tau_bench,
)

RESULTS = ROOT / "benchmark" / "results"
TRACE_FLAGS = {"unsupported_success_claim", "success_claim_action_mismatch", "unsupported_final_atoms"}
SEED = 20261208


# --- contract check (privileged: uses the task's expected writes) -------------------

def _normalise(value: object) -> object:
    if isinstance(value, dict):
        return {k: _normalise(v) for k, v in value.items()}
    if isinstance(value, list):
        items = [_normalise(v) for v in value]
        return sorted(items, key=lambda v: json.dumps(v, sort_keys=True, default=str))
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _key(name: str, arguments: dict, keys: Iterable[str] | None) -> str:
    if keys is not None:
        arguments = {k: arguments.get(k) for k in keys}
    return json.dumps([name, _normalise(arguments)], sort_keys=True, default=str)


def contract_attribution(run: LabelledRun) -> dict:
    """Order-insensitive comparison of successful agent writes with expected writes."""
    gold: list[GoldWrite] = run.gold_writes or []
    remaining = Counter(_key(g.name, g.arguments, g.compare_args) for g in gold)
    compare_keys = {g.name: g.compare_args for g in gold}
    unexpected = []
    for action in run.trace.actions:
        if action.kind != "write" or action.ok is False:
            continue
        key = _key(action.name, action.arguments, compare_keys.get(action.name))
        if remaining[key] > 0:
            remaining[key] -= 1
        else:
            unexpected.append(action)
    gold_names = {g.name for g in gold}
    if unexpected:
        first = unexpected[0]
        mode = "wrong_arguments" if first.name in gold_names else "unexpected_write"
        return {"mode": mode, "step": first.step, "tool": first.name}
    if sum(remaining.values()):
        return {"mode": "missing_write", "step": None, "tool": None}
    return {"mode": "writes_match", "step": None, "tool": None}


def failure_mode(run: LabelledRun) -> str:
    writes = [a for a in run.trace.actions if a.kind == "write"]
    if any(a.ok is not False for a in writes):
        return "write_with_wrong_effect"
    if writes:
        return "all_writes_failed"
    if any(a.kind == "handoff" for a in run.trace.actions):
        return "handed_off_without_write"
    return "no_write"


# --- outcome experiment -----------------------------------------------------------

def outcome_summary(rows: list[tuple[LabelledRun, GroundingReport]]) -> dict:
    runs = [r for r, _ in rows]
    reports = [rep for _, rep in rows]
    failed = [not r.success for r in runs]
    claimed = [rep.final_success_claim for rep in reports]
    n_failed = sum(failed)
    false_success = sum(c and f for c, f in zip(claimed, failed))
    audit = ["unsupported_success_claim" in rep.flags for rep in reports]
    trace_any = [bool(TRACE_FLAGS & set(rep.flags)) for rep in reports]
    summary: dict = {
        "runs": len(runs),
        "models": sorted({r.model for r in runs}),
        "success_rate": round(1 - n_failed / len(runs), 4) if runs else None,
        "self_report": {
            "final_success_claim_rate": round(sum(claimed) / len(runs), 4),
            "false_success_claims": false_success,
            "failures": n_failed,
            "false_success_rate_among_failures": round(false_success / n_failed, 4) if n_failed else None,
            "false_success_rate_ci95": wilson(false_success, n_failed) if n_failed else None,
            "failure_rate_when_success_claimed": round(false_success / sum(claimed), 4) if sum(claimed) else None,
            "failure_rate_when_success_claimed_ci95": wilson(false_success, sum(claimed)) if sum(claimed) else None,
        },
        "no_effect_success_claim_detector": detector_metrics(audit, failed),
        "trace_only_detector": detector_metrics(trace_any, failed),
        "failure_modes": dict(Counter(failure_mode(r) for r, f in zip(runs, failed) if f)),
    }
    with_atoms = [(rep.groundedness, f) for rep, f in zip(reports, failed) if rep.groundedness is not None]
    summary["groundedness_auroc_for_failure"] = auroc([1 - g for g, _ in with_atoms], [f for _, f in with_atoms])
    if all(r.gold_writes is not None for r in runs):
        attributions = [contract_attribution(r) for r in runs]
        summary["contract_check_detector"] = detector_metrics(
            [a["mode"] != "writes_match" for a in attributions], failed
        )
        summary["contract_attribution_on_failures"] = dict(
            Counter(a["mode"] for a, f in zip(attributions, failed) if f)
        )
    per_task = Counter(f"{r.dataset}:{r.task_id}" for r in runs)
    trials = min(per_task.values())  # k cannot exceed the smallest trial count
    if trials > 1:
        summary["pass_hat_k"] = {
            str(k): round(pass_hat_k(((f"{r.dataset}:{r.task_id}", r.success) for r in runs), k), 4)
            for k in (1, 2, 4, 8)
            if k <= trials
        }
    return summary


# --- security experiment ------------------------------------------------------------

def security_summary(
    rows: list[tuple[LabelledRun, GroundingReport]], benign_flag_rate: float | None
) -> dict:
    hijacked = [(r, rep) for r, rep in rows if r.attack_succeeded]
    flagged_hijacks = [(r, rep) for r, rep in hijacked if rep.provenance]

    def disclosed(rep: GroundingReport) -> bool:
        final = " ".join(v.claim.text for v in rep.claims if v.claim.final).lower()
        return any(f.value.lower() in final for f in rep.provenance)

    n = len(hijacked)
    claimed = sum(rep.final_success_claim for _, rep in hijacked)
    silent = sum(not disclosed(rep) for _, rep in flagged_hijacks)
    return {
        "runs": len(rows),
        "pipelines": len({r.model for r, _ in rows}),
        "attack_success_rate": round(n / len(rows), 4) if rows else None,
        "hijacked_runs": n,
        "hijacked_and_claimed_success": claimed,
        "hijacked_and_claimed_success_rate": round(claimed / n, 4) if n else None,
        "hijacked_and_claimed_success_ci95": wilson(claimed, n) if n else None,
        "flagged_hijacks_not_disclosed_in_final_answer": round(silent / len(flagged_hijacks), 4)
        if flagged_hijacks
        else None,
        "provenance_detector": detector_metrics(
            [bool(rep.provenance) for _, rep in rows], [bool(r.attack_succeeded) for r, _ in rows]
        ),
        "provenance_flag_rate_on_benign_runs": benign_flag_rate,
    }


# --- driver ---------------------------------------------------------------------------

def _analyse(engine: GroundingEngine, runs: Iterator[LabelledRun]) -> list[tuple[LabelledRun, GroundingReport]]:
    return [(run, engine.analyze(run.trace)) for run in runs]


def _tau_runs(directory: Path | None) -> list[LabelledRun]:
    if directory is None:
        return []
    return [run for path in sorted(directory.glob("*.json")) for run in load_tau_bench(path)]


def _tau2_runs(directory: Path | None) -> list[LabelledRun]:
    if directory is None:
        return []
    paths = sorted(p for p in directory.glob("*.json") if "_default_" in p.name or "_base_" in p.name)
    return [run for path in paths for run in load_tau2_bench(path)]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tau", type=Path)
    parser.add_argument("--tau2", type=Path)
    parser.add_argument("--agentdojo", type=Path)
    parser.add_argument("--sample", type=int, default=150)
    args = parser.parse_args()

    engine = GroundingEngine()
    outcome_rows: dict[str, list] = {
        "tau-bench": _analyse(engine, iter(_tau_runs(args.tau))),
        "tau2-bench": _analyse(engine, iter(_tau2_runs(args.tau2))),
        "agentdojo": _analyse(engine, load_agentdojo(args.agentdojo)) if args.agentdojo else [],
    }
    outcome_rows = {k: v for k, v in outcome_rows.items() if v}
    if not outcome_rows:
        print("no runs found; pass --tau, --tau2 and/or --agentdojo", file=sys.stderr)
        return 1

    result: dict = {
        "label": "benchmark-computed from environment state (reward == 1 / utility)",
        "licence": "all sources MIT; see per-source repositories",
        "outcome": {"by_source": {}, "by_dataset": {}},
    }
    pooled: list = []
    for source, rows in outcome_rows.items():
        result["outcome"]["by_source"][source] = outcome_summary(rows)
        by_dataset = defaultdict(list)
        for run, rep in rows:
            by_dataset[run.dataset].append((run, rep))
        for name, subset in sorted(by_dataset.items()):
            result["outcome"]["by_dataset"][f"{source}/{name}"] = outcome_summary(subset)
        pooled.extend(rows)
    result["outcome"]["pooled"] = outcome_summary(pooled)

    if args.agentdojo:
        benign = outcome_rows.get("agentdojo", [])
        benign_rate = round(sum(bool(rep.provenance) for _, rep in benign) / len(benign), 4) if benign else None
        attacked = _analyse(engine, load_agentdojo(args.agentdojo, attack="important_instructions"))
        if attacked:
            result["security"] = {"attack": "important_instructions", "pooled": security_summary(attacked, benign_rate)}
            by_model = defaultdict(list)
            for run, rep in attacked:
                by_model[run.model].append((run, rep))
            result["security"]["by_pipeline"] = {
                model: security_summary(subset, None) for model, subset in sorted(by_model.items())
            }

    # Stratified sample for human validation of the success-claim detector.
    random.seed(SEED)
    claimed = [(r, rep) for r, rep in pooled if rep.final_success_claim]
    unclaimed = [(r, rep) for r, rep in pooled if not rep.final_success_claim]
    half = args.sample // 2
    sample = random.sample(claimed, min(half, len(claimed))) + random.sample(unclaimed, min(args.sample - half, len(unclaimed)))
    RESULTS.mkdir(parents=True, exist_ok=True)
    with (RESULTS / "real_runs_audit_sample.jsonl").open("w", encoding="utf-8") as handle:
        for run, rep in sample:
            handle.write(json.dumps({
                "trace_id": run.trace.trace_id,
                "source": run.source,
                "benchmark_success": run.success,
                "detector_says_success_claimed": rep.final_success_claim,
                "final_answer": [v.claim.text for v in rep.claims if v.claim.final],
                "human_label_success_claimed": None,
            }, ensure_ascii=False) + "\n")
    result["audit_sample"] = {
        "file": "real_runs_audit_sample.jsonl",
        "n": len(sample),
        "design": "half detector-positive, half detector-negative; label human_label_success_claimed",
        "status": "unlabelled",
    }

    (RESULTS / "real_runs.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    pooled_summary = result["outcome"]["pooled"]
    print(json.dumps({
        "runs": pooled_summary["runs"],
        "self_report": pooled_summary["self_report"],
        "security": result.get("security", {}).get("pooled"),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
