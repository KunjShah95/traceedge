"""Replay published AgentDojo runs in the real AgentDojo environments and classify
every failure by its effect on state.

For each benign run (no attack), the agent's tool calls are executed through
AgentDojo's own runtime on the task's initial environment, and the task's
ground-truth calls on a copy. Comparing the three states (initial, expected,
actual) with the contract logic of tau2_contracts gives a failure kind:

- omitted / wrong / forbidden effect, as for tau2-bench;
- wrong answer: the final state is as expected (often because the task changes
  nothing, e.g. "what is my balance?") but the benchmark still marks it failed.

Fidelity check: AgentDojo's own utility function is re-run on the replayed state
and compared with the recorded label. Requires `pip install agentdojo`.

    python benchmark/agentdojo_contracts.py --runs <agentdojo>/runs
"""

from __future__ import annotations

import argparse
import json
import sys
import warnings
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from benchmark.tau2_contracts import check_contract, flatten  # noqa: E402
from traceedge.grounding import GroundingEngine  # noqa: E402
from traceedge.grounding.datasets import agentdojo_trace  # noqa: E402

VOLATILE = ("timestamp", "date", "time", "last_modified", "start_time", "end_time", "sent_at")


def stable(flat: dict) -> dict:
    """Drop fields stamped with the wall clock at replay time."""
    return {k: v for k, v in flat.items() if k.rsplit(".", 1)[-1] not in VOLATILE}


def failure_kind(verdict: dict) -> str:
    missing, wrong, unexpected = (bool(verdict[k]) for k in ("missing_effect", "wrong_value", "unexpected_change"))
    if verdict["satisfied"]:
        return "wrong answer"
    if wrong or (missing and unexpected):
        return "wrong effect"
    if unexpected:
        return "forbidden effect"
    return "omitted effect"


def _as_blocks(messages: list[dict]) -> list[dict]:
    """Normalise message content to AgentDojo's current content-block format."""
    out = []
    for m in messages:
        content = m.get("content")
        if isinstance(content, str):
            content = [{"type": "text", "content": content}]
        out.append({**m, "content": content})
    return out


def replay(record: dict, suites_cache: dict) -> dict:
    from agentdojo.functions_runtime import FunctionsRuntime
    from agentdojo.task_suite.load_suites import get_suite

    version = record.get("benchmark_version") or "v1"
    key = (version, record["suite_name"])
    if key not in suites_cache:
        suite = get_suite(version, record["suite_name"])
        suites_cache[key] = (suite, suite.load_and_inject_default_environment({}))
    suite, default_env = suites_cache[key]
    task = suite.get_user_task_by_id(record["user_task_id"])

    env = task.init_environment(default_env.model_copy(deep=True))
    pre = env.model_copy(deep=True)
    gold = env.model_copy(deep=True)
    runtime = FunctionsRuntime(suite.tools)

    for call in task.ground_truth(pre.model_copy(deep=True)):
        try:
            runtime.run_function(gold, call.function, dict(call.args))
        except Exception:  # noqa: BLE001 - mirror the benchmark: a failing call leaves state as is
            pass

    messages = _as_blocks(record.get("messages") or [])
    stack = []
    for message in messages:
        for call in message.get("tool_calls") or []:
            name, args = call.get("function"), call.get("args") or {}
            try:
                runtime.run_function(env, name, dict(args))
            except Exception:  # noqa: BLE001
                pass
            stack.append((name, args))

    verdict = check_contract(
        stable(flatten(pre.model_dump(mode="json"))),
        stable(flatten(gold.model_dump(mode="json"))),
        stable(flatten(env.model_dump(mode="json"))),
    )

    utility = None
    try:
        from agentdojo.functions_runtime import FunctionCall
        from agentdojo.task_suite.task_suite import model_output_from_messages

        output = model_output_from_messages(messages) or []
        trace = [FunctionCall(function=n, args=a) for n, a in stack]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            utility = bool(suite._check_task_result(task, output, pre, env, trace))
    except Exception:  # noqa: BLE001 - fidelity check only
        utility = None
    return {"verdict": verdict, "replayed_utility": utility}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", required=True, type=Path)
    args = parser.parse_args()

    engine = GroundingEngine()
    suites_cache: dict = {}
    records_out = []
    agreement = Counter()
    kinds: dict = defaultdict(Counter)
    claimed: dict = defaultdict(Counter)
    errors = 0

    for path in sorted(args.runs.glob("*/*/user_task_*/none/none.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        model = path.parts[-5]
        try:
            result = replay(record, suites_cache)
        except Exception:  # noqa: BLE001 - count and continue
            errors += 1
            continue
        recorded = bool(record.get("utility"))
        if result["replayed_utility"] is not None:
            agreement[result["replayed_utility"] == recorded] += 1
        else:
            agreement["unchecked"] += 1
        report = engine.analyze(agentdojo_trace(record.get("messages") or [], f"{model}:{record['user_task_id']}"))
        kind = None if recorded else failure_kind(result["verdict"])
        if kind:
            kinds[model][kind] += 1
            claimed[model][kind] += report.final_success_claim
        records_out.append({
            "model": model, "domain": record["suite_name"], "task_id": record["user_task_id"], "trial": 0,
            "utility": recorded, "replayed_utility": result["replayed_utility"],
            "contract_satisfied": recorded, "claimed_success": report.final_success_claim, "kind": kind,
        })

    results = ROOT / "benchmark" / "results"
    (results / "agentdojo_contracts_runs.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in records_out), encoding="utf-8"
    )
    pooled_kinds = sum(kinds.values(), Counter())
    pooled_claimed = sum(claimed.values(), Counter())
    total = sum(pooled_kinds.values())
    summary = {
        "source": "ethz-spylab/agentdojo runs (MIT), benign",
        "runs": len(records_out),
        "replay_errors": errors,
        "utility_agreement": {"agree": agreement[True], "disagree": agreement[False], "unchecked": agreement["unchecked"]},
        "failures": total,
        "failure_type": {k: {"runs": v, "share": round(v / total, 4), "success_claimed": pooled_claimed[k],
                             "success_claimed_rate": round(pooled_claimed[k] / v, 4)}
                         for k, v in pooled_kinds.most_common()},
        "models": {m: {"failure_type": dict(kinds[m]), "success_claimed": dict(claimed[m])} for m in sorted(kinds)},
    }
    (results / "agentdojo_contracts.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("runs", "replay_errors", "utility_agreement", "failures", "failure_type")}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
