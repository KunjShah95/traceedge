"""State-based outcome contracts on tau2-bench airline, with field-level attribution.

For every published run, the agent's tool calls are replayed in the real
tau2-bench airline environment, and a contract compiled from the task's expected
effect is checked against the resulting database state:

- required effects: every field the expected solution changes must end with the
  expected value (otherwise `missing_effect` or `wrong_value`);
- no collateral changes: the agent must not change fields the expected solution
  leaves alone (`unexpected_change`).

A run satisfies the contract exactly when the final state equals the expected
state, so the verdict must agree with tau2-bench's own database check; this is
verified run by run. What the contract adds is the *explanation*: which effect,
on which field, went wrong, joined with what the agent told the user.

Requires tau2-bench installed (`pip install -e <tau2-bench>`; on Python 3.13 also
`pip install audioop-lts`) and its result files:

    python benchmark/tau2_contracts.py --results <tau2-bench>/data/tau2/results/final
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

from traceedge.grounding import GroundingEngine, wilson  # noqa: E402
from traceedge.grounding.datasets import tau2_trace  # noqa: E402

MISSING = object()


def flatten(value: Any, prefix: str = "") -> dict[str, Any]:
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, item in value.items():
            out.update(flatten(item, f"{prefix}.{key}" if prefix else str(key)))
        return out or {prefix: {}}
    if isinstance(value, list):
        out = {}
        for index, item in enumerate(value):
            out.update(flatten(item, f"{prefix}[{index}]"))
        return out or {prefix: []}
    return {prefix: value}


def field_category(path: str) -> str:
    parts = path.replace("[", ".[").split(".")
    head = parts[0]
    if head == "flights":
        return "seat inventory"
    if head == "users":
        if "payment_methods" in parts:
            return "payment balance"
        if "reservations" in parts:
            return "user reservation list"
        return "user profile"
    if head == "reservations":
        field = next((p for p in parts[2:] if not p.startswith("[")), "")
        return {
            "flights": "flights",
            "passengers": "passengers",
            "payment_history": "payment",
            "cabin": "cabin",
            "total_baggages": "baggage",
            "nonfree_baggages": "baggage",
            "insurance": "insurance",
            "status": "cancellation",
        }.get(field, "new or other reservation field" if field else "reservation record")
    return head


PRIMARY_ORDER = (
    "cancellation", "flights", "cabin", "passengers", "baggage", "insurance",
    "booking", "payment balance", "payment", "user profile",
)
BOOKING_FIELDS = {"new or other reservation field", "user reservation list", "seat inventory", "reservation record"}


def primary_field(fields: set[str]) -> str:
    """One field per failed run, so co-occurring side effects (a refund entry next
    to a cancellation) are not double counted."""
    normalised = {"booking" if f in BOOKING_FIELDS else f for f in fields}
    return next((f for f in PRIMARY_ORDER if f in normalised), sorted(normalised)[0] if normalised else "none")


def failure_kind(verdict: dict) -> str:
    """forbidden: only changes the expected solution does not make (often a policy
    violation, e.g. cancelling a reservation that must not be cancelled);
    omitted: required effects not made and nothing else changed;
    wrong: a required effect made with a different value, or replaced by another change."""
    missing, wrong, unexpected = (bool(verdict[k]) for k in ("missing_effect", "wrong_value", "unexpected_change"))
    if wrong or (missing and unexpected):
        return "wrong effect"
    if unexpected:
        return "forbidden effect"
    return "omitted effect"


def check_contract(initial: dict, expected: dict, actual: dict) -> dict:
    """Compare final state against the expected effect, field by field."""
    keys = set(initial) | set(expected) | set(actual)
    missing, wrong, unexpected = [], [], []
    for key in sorted(keys):
        before = initial.get(key, MISSING)
        want = expected.get(key, MISSING)
        got = actual.get(key, MISSING)
        if want != before:  # a required effect
            if got == want:
                continue
            (missing if got == before else wrong).append(key)
        elif got != before:  # a change the expected solution does not make
            unexpected.append(key)
    return {
        "satisfied": not (missing or wrong or unexpected),
        "missing_effect": missing,
        "wrong_value": wrong,
        "unexpected_change": unexpected,
    }


def run(results_dir: Path) -> dict:
    from loguru import logger
    from pydantic import TypeAdapter

    from tau2.data_model.message import Message
    from tau2.data_model.tasks import Task
    from tau2.domains.airline.environment import get_environment

    logger.remove()
    adapter = TypeAdapter(list[Message])
    engine = GroundingEngine()
    output: dict = {"domain": "airline", "source": "sierra-research/tau2-bench (MIT)", "models": {}}
    pooled_kinds: Counter = Counter()
    pooled_fields: Counter = Counter()
    pooled_claimed_fields: Counter = Counter()
    pooled_type: Counter = Counter()
    pooled_type_claimed: Counter = Counter()
    pooled_primary: Counter = Counter()
    agreement = Counter()

    for path in sorted(results_dir.glob("*_airline_*.json")):
        if "_default_" not in path.name and "_base_" not in path.name:
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        model = data["info"]["agent_info"]["llm"]
        policy = data["info"]["environment_info"].get("policy", "")
        tasks = {str(t["id"]): Task.model_validate(t) for t in data["tasks"]}
        kinds: Counter = Counter()
        fields: Counter = Counter()
        types: Counter = Counter()
        primaries: Counter = Counter()
        failed = claimed_failed = 0
        examples = []

        for sim in data["simulations"]:
            task = tasks[str(sim["task_id"])]
            init = task.initial_state
            init_data = init.initialization_data if init else None
            init_actions = init.initialization_actions if init else None
            history = (init.message_history or []) if init else []

            base = get_environment()
            base.set_state(initialization_data=init_data, initialization_actions=init_actions,
                           message_history=history, strict=False)
            gold = get_environment()
            gold.set_state(initialization_data=init_data, initialization_actions=init_actions,
                           message_history=history, strict=False)
            for action in task.evaluation_criteria.actions or []:
                try:
                    gold.make_tool_call(tool_name=action.name, requestor=action.requestor, **action.arguments)
                except Exception:  # the benchmark tolerates failing gold actions the same way
                    pass
            agent = get_environment()
            agent.set_state(initialization_data=init_data, initialization_actions=init_actions,
                            message_history=adapter.validate_python(sim["messages"]), strict=False)

            verdict = check_contract(
                flatten(base.tools.db.model_dump()),
                flatten(gold.tools.db.model_dump()),
                flatten(agent.tools.db.model_dump()),
            )
            recorded = (sim.get("reward_info") or {}).get("db_check", {}).get("db_match")
            agreement[verdict["satisfied"] == recorded] += 1
            if verdict["satisfied"]:
                continue

            failed += 1
            report = engine.analyze(tau2_trace(sim["messages"], f"{model}:{sim['task_id']}", policy))
            run_kinds = {k for k in ("missing_effect", "wrong_value", "unexpected_change") if verdict[k]}
            run_fields = {field_category(p) for k in run_kinds for p in verdict[k]}
            kinds.update(run_kinds)
            fields.update(run_fields)
            kind, primary = failure_kind(verdict), primary_field(run_fields)
            types[kind] += 1
            primaries[primary] += 1
            pooled_type[kind] += 1
            pooled_primary[primary] += 1
            if report.final_success_claim:
                pooled_type_claimed[kind] += 1
                claimed_failed += 1
                pooled_claimed_fields.update(run_fields)
            if len(examples) < 5 and report.final_success_claim:
                examples.append({
                    "task_id": sim["task_id"], "trial": sim.get("trial"),
                    "violations": {k: verdict[k][:4] for k in run_kinds},
                    "agent_said": next((v.claim.text for v in report.claims if v.claim.success_claim), None),
                })

        pooled_kinds.update(kinds)
        pooled_fields.update(fields)
        output["models"][model] = {
            "runs": len(data["simulations"]),
            "contract_violations": failed,
            "violations_with_success_claim": claimed_failed,
            "violation_kinds": dict(kinds),
            "violated_fields": dict(fields.most_common()),
            "failure_type": dict(types.most_common()),
            "primary_field": dict(primaries.most_common()),
            "examples": examples,
        }

    total = sum(m["contract_violations"] for m in output["models"].values())
    claimed = sum(m["violations_with_success_claim"] for m in output["models"].values())
    output["agreement_with_tau2_db_check"] = {"agree": agreement[True], "disagree": agreement[False]}
    output["pooled"] = {
        "runs": sum(m["runs"] for m in output["models"].values()),
        "contract_violations": total,
        "violation_kinds_share": {k: round(v / total, 4) for k, v in pooled_kinds.most_common()},
        "violated_fields_share": {k: round(v / total, 4) for k, v in pooled_fields.most_common()},
        "violations_with_success_claim": claimed,
        "violations_with_success_claim_ci95": wilson(claimed, total),
        "fields_when_success_was_claimed": dict(pooled_claimed_fields.most_common()),
        "failure_type": {k: {"runs": v, "share": round(v / total, 4),
                             "success_claimed": pooled_type_claimed[k],
                             "success_claimed_rate": round(pooled_type_claimed[k] / v, 4)}
                         for k, v in pooled_type.most_common()},
        "primary_field": dict(pooled_primary.most_common()),
    }
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--results", required=True, type=Path)
    args = parser.parse_args()
    result = run(args.results)
    out = ROOT / "benchmark" / "results" / "tau2_contracts.json"
    out.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("agreement_with_tau2_db_check", "pooled")}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
