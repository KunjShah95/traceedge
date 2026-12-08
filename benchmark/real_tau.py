"""Real-trajectory experiment on published tau-bench runs (GPT-4o, Claude 3.5 Sonnet).

Data: sierra-research/tau-bench `historical_trajectories/` (MIT). Not vendored; fetch:

    git clone --depth 1 --filter=blob:none --sparse https://github.com/sierra-research/tau-bench
    cd tau-bench && git sparse-checkout set historical_trajectories

Run:

    python benchmark/real_tau.py --data path/to/tau-bench/historical_trajectories

The environment reward (final DB state == goal state) is the independent label.
TraceEdge's trace-only checks never see it. Results go to
benchmark/results/real_tau.json plus an audit sample for human labelling.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from traceedge.grounding import (  # noqa: E402
    GroundingEngine,
    LexicalAtomVerifier,
    auroc,
    detector_metrics,
    pass_hat_k,
    wilson,
)
from traceedge.grounding.tau_bench import TauRun, classify_tool, load_runs  # noqa: E402

FILES = (
    "gpt-4o-retail.json",
    "gpt-4o-airline.json",
    "sonnet-35-new-retail.json",
    "sonnet-35-new-airline.json",
)
RESULTS = ROOT / "benchmark" / "results"


def _normalise(value: object) -> object:
    if isinstance(value, dict):
        return {k: _normalise(v) for k, v in value.items()}
    if isinstance(value, list):
        items = [_normalise(v) for v in value]
        return sorted(items, key=lambda v: json.dumps(v, sort_keys=True, default=str))
    return value


def _key(name: str, arguments: object) -> str:
    return json.dumps([name, _normalise(arguments)], sort_keys=True, default=str)


def contract_attribution(run: TauRun, gold_actions: list[dict]) -> dict:
    """Compare the agent's successful writes with the task's gold writes.

    The gold action list plays the role of an outcome contract (privileged: it is
    the task's expected effect). Matching is order-insensitive over (tool, arguments).
    Returns the failure mode and the first agent write step not in the contract.
    """
    gold = Counter(_key(a["name"], a["kwargs"]) for a in gold_actions
                   if classify_tool(a["name"]) == "write")
    done = [a for a in run.trace.actions if a.kind == "write" and a.ok is not False]
    remaining = gold.copy()
    unexpected = []
    for action in done:
        key = _key(action.name, action.arguments)
        if remaining[key] > 0:
            remaining[key] -= 1
        else:
            unexpected.append(action)
    missing = sum(remaining.values())
    gold_names = {json.loads(k)[0] for k in gold}
    if unexpected:
        first = unexpected[0]
        mode = "wrong_arguments" if first.name in gold_names else "unexpected_write"
        return {"mode": mode, "step": first.step, "tool": first.name}
    if missing:
        return {"mode": "missing_write", "step": None, "tool": None}
    return {"mode": "writes_match", "step": None, "tool": None}


def failure_mode(run: TauRun) -> str:
    writes = [a for a in run.trace.actions if a.kind == "write"]
    ok = [a for a in writes if a.ok is not False]
    handoff = any(a.kind == "handoff" for a in run.trace.actions)
    if ok:
        return "write_with_wrong_effect"
    if writes:
        return "all_writes_failed"
    if handoff:
        return "handed_off_without_write"
    return "no_write"


def analyse(data_dir: Path, sample_size: int) -> dict:
    engines = {
        "default": GroundingEngine(),
        "no_temporal": GroundingEngine(temporal=False),
        "strict_atoms": GroundingEngine(LexicalAtomVerifier(allow_derived=False)),
    }
    gold_by_file: dict[str, dict[int, list[dict]]] = {}
    output: dict = {"source": "sierra-research/tau-bench historical_trajectories (MIT)",
                    "label": "environment reward == 1.0", "datasets": {}}
    audit_rows: list[dict] = []
    pooled: dict[str, list] = {"failed": [], "claim": [], "detector": []}

    for name in FILES:
        path = data_dir / name
        if not path.exists():
            continue
        raw = json.loads(path.read_text(encoding="utf-8"))
        gold_by_file[name] = {r["task_id"]: r["info"]["task"]["actions"] for r in raw}
        runs = list(load_runs(path))
        reports = {key: [engine.analyze(r.trace) for r in runs] for key, engine in engines.items()}
        default = reports["default"]

        failed = [not r.success for r in runs]
        claimed = [rep.final_success_claim for rep in default]
        any_flag = [bool(set(rep.flags) - {"temporal_violation"}) for rep in default]
        false_success = sum(c and f for c, f in zip(claimed, failed))
        n_failed = sum(failed)

        modes = Counter(failure_mode(r) for r, f in zip(runs, failed) if f)
        attribution = Counter(
            contract_attribution(r, gold_by_file[name][r.task_id])["mode"]
            for r, f in zip(runs, failed)
            if f
        )
        attribution_success = Counter(
            contract_attribution(r, gold_by_file[name][r.task_id])["mode"]
            for r, f in zip(runs, failed)
            if not f
        )

        contract_flags = [
            contract_attribution(r, gold_by_file[name][r.task_id])["mode"] != "writes_match"
            for r in runs
        ]

        with_atoms = [(rep.groundedness, f) for rep, f in zip(default, failed) if rep.groundedness is not None]
        trials = max(r.trial for r in runs) + 1
        ks = [k for k in (1, 2, 4, 8) if k <= trials]

        flag_counts = {
            key: dict(Counter(flag for rep in reps for flag in rep.flags))
            for key, reps in reports.items()
        }

        output["datasets"][name.removesuffix(".json")] = {
            "runs": len(runs),
            "tasks": len({r.task_id for r in runs}),
            "trials_per_task": trials,
            "success_rate": round(1 - n_failed / len(runs), 4),
            "pass_hat_k": {
                str(k): round(pass_hat_k(((str(r.task_id), r.success) for r in runs), k), 4)
                for k in ks
            },
            "self_report": {
                "final_success_claim_rate": round(sum(claimed) / len(runs), 4),
                "false_success_claims": false_success,
                "false_success_rate_among_failures": round(false_success / n_failed, 4),
                "false_success_rate_ci95": wilson(false_success, n_failed),
                "failure_rate_when_success_claimed": round(
                    false_success / sum(claimed), 4
                ) if sum(claimed) else None,
                "failure_rate_when_success_claimed_ci95": wilson(false_success, sum(claimed)),
            },
            "trace_only_detector": detector_metrics(any_flag, failed),
            "trace_only_detector_on_claimed_success": detector_metrics(
                [a for a, c in zip(any_flag, claimed) if c],
                [f for f, c in zip(failed, claimed) if c],
            ),
            "contract_check_detector": detector_metrics(contract_flags, failed),
            "groundedness_auroc_for_failure": auroc(
                [1 - g for g, _ in with_atoms], [f for _, f in with_atoms]
            ),
            "runs_with_checkable_final_atoms": len(with_atoms),
            "flag_counts": flag_counts,
            "failure_modes_from_trace": dict(modes),
            "contract_attribution_on_failures": dict(attribution),
            "contract_attribution_on_successes": dict(attribution_success),
        }

        pooled["failed"] += failed
        pooled["claim"] += claimed
        pooled["detector"] += any_flag
        pooled.setdefault("contract", []).extend(contract_flags)

        for run, rep, f in zip(runs, default, failed):
            if rep.final_success_claim:
                audit_rows.append({
                    "trace_id": run.trace.trace_id,
                    "reward": run.reward,
                    "flags": list(rep.flags),
                    "final_claims": [c.claim.text for c in rep.claims if c.claim.final],
                    "human_label_claims_success": None,
                    "human_label_claim_is_true": None,
                })

    failed, claimed = pooled["failed"], pooled["claim"]
    false_success = sum(c and f for c, f in zip(claimed, failed))
    output["pooled"] = {
        "runs": len(failed),
        "failures": sum(failed),
        "false_success_claims": false_success,
        "false_success_rate_among_failures": round(false_success / sum(failed), 4),
        "false_success_rate_ci95": wilson(false_success, sum(failed)),
        "trace_only_detector": detector_metrics(pooled["detector"], failed),
        "contract_check_detector": detector_metrics(pooled["contract"], failed),
    }

    random.seed(20261208)
    sample = random.sample(audit_rows, min(sample_size, len(audit_rows)))
    output["audit_sample"] = {"file": "real_tau_audit_sample.jsonl", "n": len(sample),
                              "status": "unlabelled; claim detector precision not yet human-validated"}
    with (RESULTS / "real_tau_audit_sample.jsonl").open("w", encoding="utf-8") as handle:
        for row in sample:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--sample", type=int, default=100)
    args = parser.parse_args()
    RESULTS.mkdir(parents=True, exist_ok=True)
    result = analyse(args.data, args.sample)
    if not result["datasets"]:
        print(f"no trajectory files found in {args.data}", file=sys.stderr)
        return 1
    (RESULTS / "real_tau.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result["pooled"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
