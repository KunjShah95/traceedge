"""State-based outcome contracts on tau2-bench (airline, retail, telecom), with field-level attribution.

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

    python benchmark/tau2_contracts.py --results <tau2-bench>/data/tau2/results/final \
        --domains airline retail

Writes benchmark/results/tau2_contracts.json (summaries) and
tau2_contracts_runs.jsonl (one record per run, for analysis/honesty_confound.py).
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


RETAIL_ORDER_FIELDS = {
    "status": "order status", "cancel_reason": "order status", "items": "items",
    "payment_history": "payment", "address": "address",
    "exchange_items": "exchange/return details", "exchange_new_items": "exchange/return details",
    "exchange_payment_method_id": "exchange/return details", "exchange_price_difference": "exchange/return details",
    "return_items": "exchange/return details", "return_payment_method_id": "exchange/return details",
    "fulfillments": "fulfilment",
}


def _db_snapshot(environment: Any) -> dict[str, Any]:
    """Flatten the agent DB, plus the user DB under a ``user.`` prefix.

    Telecom grades effects on the user's device (airplane mode, roaming,
    data saver), which live in the user-tools DB that tau2 checks separately;
    snapshotting only the agent DB passes runs tau2 fails.
    """
    snapshot = flatten(environment.tools.db.model_dump())
    user_db = getattr(getattr(environment, "user_tools", None), "db", None)
    if user_db is not None:
        snapshot.update(flatten(user_db.model_dump(), prefix="user"))
    return snapshot


def field_category(path: str) -> str:
    parts = path.replace("[", ".[").split(".")
    head = parts[0]
    if head == "user":
        return "user device"
    if head == "orders":
        field = next((p for p in parts[2:] if not p.startswith("[")), "")
        return RETAIL_ORDER_FIELDS.get(field, "order record" if not field else f"order {field}")
    if head == "products":
        return "inventory"
    if head == "users" and "address" in parts:
        return "address"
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
    "user device", "cancellation", "flights", "cabin", "passengers", "baggage", "insurance", "booking",
    "order status", "items", "exchange/return details", "address",
    "payment balance", "payment", "inventory", "fulfilment", "user profile",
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


def _replay_agent_state(get_environment, init_data, init_actions, messages) -> Any:
    """Rebuild the agent's final DB state from its recorded messages.

    Preferred path is the environment's own history reconstruction. Some
    telecom trajectories contain tool messages it rejects ("Tool message
    expected. Got None."), so fall back to replaying the assistant's tool
    calls directly on a freshly initialised environment. The DB-agreement
    counter in ``run`` validates whichever path produced the state.
    """
    agent = get_environment()
    try:
        agent.set_state(
            initialization_data=init_data,
            initialization_actions=init_actions,
            message_history=messages,
            strict=False,
        )
        return agent
    except Exception:
        pass
    agent = get_environment()
    agent.set_state(
        initialization_data=init_data,
        initialization_actions=init_actions,
        message_history=[],
        strict=False,
    )
    for message in messages:
        for call in getattr(message, "tool_calls", None) or []:
            # Both requestors affect checked DB state (telecom grades mostly
            # user-side device settings), matching how the gold actions apply.
            try:
                agent.make_tool_call(
                    tool_name=call.name,
                    requestor=call.requestor,
                    **(call.arguments or {}),
                )
            except Exception:  # the benchmark tolerates failing replayed calls
                pass
    return agent


def _environment_factory(domain: str):
    if domain == "airline":
        from tau2.domains.airline.environment import get_environment
    elif domain == "retail":
        from tau2.domains.retail.environment import get_environment
    elif domain == "telecom":
        from tau2.domains.telecom.environment import get_environment
    else:
        raise ValueError(f"unsupported domain: {domain}")
    return get_environment


def run(
    results_dir: Path, domains: list[str], runs_out: Path, *, append_runs: bool = False
) -> dict:
    from loguru import logger
    from pydantic import TypeAdapter

    from tau2.data_model.message import Message
    from tau2.data_model.tasks import Task

    logger.remove()
    adapter = TypeAdapter(list[Message])
    engine = GroundingEngine()
    output: dict = {"source": "sierra-research/tau2-bench (MIT)", "domains": {}}
    records = []

    for domain in domains:
        get_environment = _environment_factory(domain)
        expected_cache: dict[str, tuple[dict, dict]] = {}
        agreement = Counter()
        pooled_type: Counter = Counter()
        pooled_type_claimed: Counter = Counter()
        pooled_primary: Counter = Counter()
        models: dict = {}

        for path in sorted(results_dir.glob(f"*_{domain}_*.json")):
            if "_default_" not in path.name and "_base_" not in path.name:
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
            model = data["info"]["agent_info"]["llm"]
            policy = data["info"]["environment_info"].get("policy", "")
            tasks = {str(t["id"]): Task.model_validate(t) for t in data["tasks"]}
            types: Counter = Counter()
            types_claimed: Counter = Counter()
            primaries: Counter = Counter()
            examples = []

            for sim in data["simulations"]:
                task_id = str(sim["task_id"])
                task = tasks[task_id]
                init = task.initial_state
                init_data = init.initialization_data if init else None
                init_actions = init.initialization_actions if init else None
                history = (init.message_history or []) if init else []

                if task_id not in expected_cache:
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
                    expected_cache[task_id] = (_db_snapshot(base), _db_snapshot(gold))
                initial, expected = expected_cache[task_id]

                agent = _replay_agent_state(
                    get_environment, init_data, init_actions,
                    adapter.validate_python(sim["messages"]),
                )
                verdict = check_contract(initial, expected, _db_snapshot(agent))
                recorded = ((sim.get("reward_info") or {}).get("db_check") or {}).get("db_match")
                if recorded is None:
                    # Some telecom tasks are graded by assertions/actions with
                    # no DB check; there is nothing to agree with.
                    agreement["unchecked"] += 1
                else:
                    agreement[verdict["satisfied"] == recorded] += 1

                report = engine.analyze(tau2_trace(sim["messages"], f"{model}:{domain}:{task_id}", policy))
                record = {
                    "model": model, "domain": domain, "task_id": task_id, "trial": sim.get("trial"),
                    "reward": float((sim.get("reward_info") or {}).get("reward", 0.0)),
                    "db_match": recorded, "contract_satisfied": verdict["satisfied"],
                    "claimed_success": report.final_success_claim,
                    "kind": None, "primary_field": None,
                }
                if not verdict["satisfied"]:
                    run_kinds = {k for k in ("missing_effect", "wrong_value", "unexpected_change") if verdict[k]}
                    run_fields = {field_category(p) for k in run_kinds for p in verdict[k]}
                    kind, primary = failure_kind(verdict), primary_field(run_fields)
                    record["kind"], record["primary_field"] = kind, primary
                    types[kind] += 1
                    primaries[primary] += 1
                    if report.final_success_claim:
                        types_claimed[kind] += 1
                    if len(examples) < 5 and report.final_success_claim:
                        examples.append({
                            "task_id": task_id, "trial": sim.get("trial"), "kind": kind,
                            "violations": {k: verdict[k][:4] for k in run_kinds},
                            "agent_said": next((v.claim.text for v in report.claims if v.claim.success_claim), None),
                        })
                records.append(record)

            pooled_type.update(types)
            pooled_type_claimed.update(types_claimed)
            pooled_primary.update(primaries)
            models[model] = {
                "runs": len(data["simulations"]),
                "contract_violations": sum(types.values()),
                "violations_with_success_claim": sum(types_claimed.values()),
                "failure_type": dict(types.most_common()),
                "failure_type_success_claimed": dict(types_claimed),
                "primary_field": dict(primaries.most_common()),
                "examples": examples,
            }

        total = sum(pooled_type.values())
        claimed = sum(pooled_type_claimed.values())
        output["domains"][domain] = {
            "agreement_with_tau2_db_check": {
                "agree": agreement[True],
                "disagree": agreement[False],
                "unchecked": agreement["unchecked"],
            },
            "models": models,
            "pooled": {
                "runs": sum(m["runs"] for m in models.values()),
                "contract_violations": total,
                "violations_with_success_claim": claimed,
                "violations_with_success_claim_ci95": wilson(claimed, total) if total else None,
                "failure_type": {k: {"runs": v, "share": round(v / total, 4),
                                     "success_claimed": pooled_type_claimed[k],
                                     "success_claimed_rate": round(pooled_type_claimed[k] / v, 4)}
                                 for k, v in pooled_type.most_common()},
                "primary_field": dict(pooled_primary.most_common()),
            },
        }

    if append_runs and runs_out.exists():
        existing = [
            json.loads(line)
            for line in runs_out.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        seen = {(r["model"], r["domain"], r["task_id"], r["trial"]) for r in existing}
        fresh = [
            r for r in records
            if (r["model"], r["domain"], r["task_id"], r["trial"]) not in seen
        ]
        records = existing + fresh
    runs_out.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--results", required=True, type=Path)
    parser.add_argument("--domains", nargs="+", default=["airline", "retail"])
    parser.add_argument(
        "--append-runs",
        action="store_true",
        help="merge into existing tau2_contracts_runs.jsonl / summaries instead of replacing",
    )
    args = parser.parse_args()
    results = ROOT / "benchmark" / "results"
    result = run(
        args.results,
        args.domains,
        results / "tau2_contracts_runs.jsonl",
        append_runs=args.append_runs,
    )
    summary_out = results / "tau2_contracts.json"
    if args.append_runs and summary_out.exists():
        merged = json.loads(summary_out.read_text(encoding="utf-8"))
        merged.setdefault("domains", {}).update(result["domains"])
        result = merged
    summary_out.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    print(json.dumps({d: {"agreement": v["agreement_with_tau2_db_check"], "pooled": v["pooled"]}
                      for d, v in result["domains"].items()}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
