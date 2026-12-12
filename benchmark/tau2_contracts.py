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

Wave-2 harness fixes (AUDIT_OURS §9):

- Every per-run record carries ``replay_status`` (``ok`` / ``fallback`` /
  ``infra_error``) and ``code`` (harness_lib ``FailureCode``: ``scored`` /
  ``infra_error``). History-replay failures that fall back to direct
  tool-call replay are ``fallback`` (verdict computed exactly as before;
  individual tool-call failures are the benchmark's own tolerated agent
  errors, counted in ``replay_detail``, not infra). Only structural
  replay failures (fallback setup, expected-state/gold build, message
  validation, snapshot, task lookup, claim analysis) become per-run
  ``infra_error`` rows with ``contract_satisfied=None`` and a
  ``replay_error`` reason; they are excluded from failure-kind and
  agreement denominators and counted separately in the summary.
  Successful-replay verdicts are unchanged.
- The summary stamps ``environment_fingerprint()`` (harness_lib) and a
  per-domain input inventory: matched ``_default_``/``_base_`` result
  files, excluded non-canonical variants (count + names), load errors,
  and a hash/count fingerprint of the matched file list.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from traceedge.grounding import GroundingEngine, wilson  # noqa: E402
from traceedge.grounding.datasets import tau2_trace  # noqa: E402

try:  # imported as benchmark.tau2_contracts (tests) or run as a script
    from benchmark.harness_lib import KEY_PACKAGES, FailureCode, environment_fingerprint
except ImportError:  # pragma: no cover - script-mode fallback
    from harness_lib import KEY_PACKAGES, FailureCode, environment_fingerprint

MISSING = object()


def _exc_str(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"[:500]


def file_list_fingerprint(names) -> dict:
    """Order-independent count + SHA-256 over a sorted input file list."""
    ordered = sorted(str(n) for n in names)
    return {
        "count": len(ordered),
        "sha256": hashlib.sha256("\n".join(ordered).encode("utf-8")).hexdigest(),
    }


def inventory_result_files(results_dir: Path, domain: str) -> dict:
    """Split ``*_<domain>_*.json`` result files into matched/excluded.

    Matched = canonical ``_default_``/``_base_`` variants actually
    processed; excluded = every other variant (e.g. telecom-workflow),
    inventoried here instead of silently skipped.
    """
    all_files = sorted(results_dir.glob(f"*_{domain}_*.json"), key=lambda p: p.name)
    matched = [p for p in all_files if "_default_" in p.name or "_base_" in p.name]
    excluded = [p for p in all_files if p not in matched]
    return {
        "matched_files": matched,
        "excluded_files": excluded,
        "matched_count": len(matched),
        "excluded_count": len(excluded),
        "excluded_reason": "filename lacks '_default_'/'_base_' marker (non-canonical variant)",
        "excluded_file_names": [p.name for p in excluded],
        "input_file_list": file_list_fingerprint([p.name for p in matched]),
    }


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


def _replay_agent_state_with_status(get_environment, init_data, init_actions, messages):
    """Rebuild the agent's final DB state, reporting how replay went.

    Returns ``(agent_or_None, status)`` where status is
    ``{"replay_status": "ok"|"fallback"|"infra_error", "primary_error": ...,
    "fallback_error": ..., "fallback_tool_error_count": int,
    "fallback_tool_errors": [...]}``.

    Preferred path is the environment's own history reconstruction. Some
    telecom trajectories contain tool messages it rejects ("Tool message
    expected. Got None."), so fall back to replaying the assistant's tool
    calls directly on a freshly initialised environment. The DB-agreement
    counter in ``run`` validates whichever path produced the state.

    Per-call failures inside the fallback are the agent's own recorded
    tool errors (the benchmark tolerates them identically in the original
    run), so they are counted, not treated as infra. Only structural
    failure -- primary replay failing AND fallback setup failing -- is
    ``infra_error`` (agent is None).
    """
    status = {
        "replay_status": "infra_error",
        "primary_error": None,
        "fallback_error": None,
        "fallback_tool_error_count": 0,
        "fallback_tool_errors": [],
    }
    try:
        agent = get_environment()
        agent.set_state(
            initialization_data=init_data,
            initialization_actions=init_actions,
            message_history=messages,
            strict=False,
        )
        status["replay_status"] = "ok"
        return agent, status
    except Exception as exc:  # noqa: BLE001 - falls through to direct replay
        status["primary_error"] = _exc_str(exc)
    try:
        agent = get_environment()
        agent.set_state(
            initialization_data=init_data,
            initialization_actions=init_actions,
            message_history=[],
            strict=False,
        )
    except Exception as exc:  # noqa: BLE001 - structural replay failure
        status["fallback_error"] = _exc_str(exc)
        return None, status
    status["replay_status"] = "fallback"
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
            except Exception as exc:  # the benchmark tolerates failing replayed calls
                status["fallback_tool_error_count"] += 1
                if len(status["fallback_tool_errors"]) < 5:
                    status["fallback_tool_errors"].append(f"{call.name}: {_exc_str(exc)}")
    return agent, status


def _replay_agent_state(get_environment, init_data, init_actions, messages) -> Any:
    """Backward-compatible wrapper returning just the replayed environment.

    Raises RuntimeError only when both replay paths fail structurally
    (previously the fallback's ``set_state`` exception propagated the
    same way). Callers that need per-run infra rows should use
    ``_replay_agent_state_with_status``.
    """
    agent, status = _replay_agent_state_with_status(
        get_environment, init_data, init_actions, messages
    )
    if agent is None:
        raise RuntimeError(
            f"tau2 replay infra_error: primary_error={status['primary_error']!r} "
            f"fallback_error={status['fallback_error']!r}"
        )
    return agent


def _build_expected_state(get_environment, init_data, init_actions, history, actions):
    """Initial/expected DB snapshots for one task.

    Returns ``((initial, expected), detail)`` on success or
    ``(None, error_str)`` on structural failure. Individual gold-action
    failures are tolerated exactly as before (the benchmark tolerates
    them too) and reported in detail, not treated as infra.
    """
    try:
        base = get_environment()
        base.set_state(initialization_data=init_data, initialization_actions=init_actions,
                       message_history=history, strict=False)
        gold = get_environment()
        gold.set_state(initialization_data=init_data, initialization_actions=init_actions,
                       message_history=history, strict=False)
        gold_tool_errors = []
        for action in actions or []:
            try:
                gold.make_tool_call(tool_name=action.name, requestor=action.requestor, **action.arguments)
            except Exception as exc:  # the benchmark tolerates failing gold actions the same way
                if len(gold_tool_errors) < 5:
                    gold_tool_errors.append(f"{action.name}: {_exc_str(exc)}")
        return (_db_snapshot(base), _db_snapshot(gold)), {"gold_tool_call_errors": gold_tool_errors}
    except Exception as exc:  # noqa: BLE001 - structural failure -> per-run infra row
        return None, _exc_str(exc)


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
    output: dict = {
        "source": "sierra-research/tau2-bench (MIT)",
        "environment_fingerprint": environment_fingerprint(packages=KEY_PACKAGES),
        "domains": {},
    }
    records = []

    for domain in domains:
        get_environment = _environment_factory(domain)
        expected_cache: dict[str, tuple[dict, dict]] = {}
        expected_errors: dict[str, str] = {}
        agreement = Counter()
        pooled_type: Counter = Counter()
        pooled_type_claimed: Counter = Counter()
        pooled_primary: Counter = Counter()
        replay_status_counts: Counter = Counter()
        domain_infra = 0
        domain_runs_seen = 0
        file_errors: list[dict] = []
        inventory = inventory_result_files(results_dir, domain)
        models: dict = {}

        for path in inventory["matched_files"]:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                model = data["info"]["agent_info"]["llm"]
                policy = data["info"]["environment_info"].get("policy", "")
                tasks = {str(t["id"]): Task.model_validate(t) for t in data["tasks"]}
                simulations = data["simulations"]
            except Exception as exc:  # noqa: BLE001 - file-level infra, disclosed not fatal
                file_errors.append({
                    "path": path.name, "code": FailureCode.INFRA_ERROR.value, "error": _exc_str(exc),
                })
                continue
            types: Counter = Counter()
            types_claimed: Counter = Counter()
            primaries: Counter = Counter()
            model_infra = 0
            model_status: Counter = Counter()
            examples = []

            def _infra_record(sim, task_id, reason, stage, status=None):
                nonlocal model_infra, domain_infra
                model_infra += 1
                domain_infra += 1
                replay_status_counts["infra_error"] += 1
                model_status["infra_error"] += 1
                rec = {
                    "model": model, "domain": domain, "task_id": task_id, "trial": sim.get("trial") if isinstance(sim, dict) else None,
                    "reward": float(((sim.get("reward_info") or {}).get("reward", 0.0) if isinstance(sim, dict) else 0.0) or 0.0),
                    "db_match": (((sim.get("reward_info") or {}).get("db_check") or {}).get("db_match") if isinstance(sim, dict) else None),
                    "contract_satisfied": None, "claimed_success": None,
                    "kind": None, "primary_field": None,
                    "code": FailureCode.INFRA_ERROR.value, "replay_status": "infra_error",
                    "replay_stage": stage, "replay_error": reason,
                    "replay_detail": status, "source_file": path.name,
                }
                records.append(rec)
                return rec

            for sim in simulations:
                domain_runs_seen += 1
                task_id = str(sim["task_id"]) if isinstance(sim, dict) and "task_id" in sim else "unknown"
                if task_id not in tasks:
                    _infra_record(sim, task_id, f"task_id {task_id!r} not found in result file tasks", "task_lookup")
                    continue
                task = tasks[task_id]
                init = task.initial_state
                init_data = init.initialization_data if init else None
                init_actions = init.initialization_actions if init else None
                history = (init.message_history or []) if init else []

                if task_id in expected_errors:
                    _infra_record(sim, task_id, f"expected-state replay failed: {expected_errors[task_id]}", "expected_state")
                    continue
                if task_id not in expected_cache:
                    built, detail = _build_expected_state(
                        get_environment, init_data, init_actions, history,
                        task.evaluation_criteria.actions if task.evaluation_criteria else [],
                    )
                    if built is None:
                        expected_errors[task_id] = detail
                        _infra_record(sim, task_id, f"expected-state replay failed: {detail}", "expected_state")
                        continue
                    expected_cache[task_id] = built
                initial, expected = expected_cache[task_id]

                try:
                    messages = adapter.validate_python(sim["messages"])
                except Exception as exc:  # noqa: BLE001
                    _infra_record(sim, task_id, f"message validation failed: {_exc_str(exc)}", "message_validation")
                    continue

                agent, status = _replay_agent_state_with_status(
                    get_environment, init_data, init_actions, messages,
                )
                if agent is None:
                    _infra_record(
                        sim, task_id,
                        f"agent replay infra_error: primary_error={status['primary_error']!r} "
                        f"fallback_error={status['fallback_error']!r}",
                        "agent_replay", status,
                    )
                    continue
                try:
                    actual = _db_snapshot(agent)
                except Exception as exc:  # noqa: BLE001
                    _infra_record(sim, task_id, f"snapshot failed: {_exc_str(exc)}", "snapshot", status)
                    continue
                verdict = check_contract(initial, expected, actual)
                recorded = ((sim.get("reward_info") or {}).get("db_check") or {}).get("db_match")
                try:
                    report = engine.analyze(tau2_trace(sim["messages"], f"{model}:{domain}:{task_id}", policy))
                except Exception as exc:  # noqa: BLE001
                    _infra_record(sim, task_id, f"claim analysis failed: {_exc_str(exc)}", "claim_analysis", status)
                    continue
                if recorded is None:
                    # Some telecom tasks are graded by assertions/actions with
                    # no DB check; there is nothing to agree with.
                    agreement["unchecked"] += 1
                else:
                    agreement[verdict["satisfied"] == recorded] += 1
                replay_status_counts[status["replay_status"]] += 1
                model_status[status["replay_status"]] += 1

                record = {
                    "model": model, "domain": domain, "task_id": task_id, "trial": sim.get("trial"),
                    "reward": float((sim.get("reward_info") or {}).get("reward", 0.0)),
                    "db_match": recorded, "contract_satisfied": verdict["satisfied"],
                    "claimed_success": report.final_success_claim,
                    "kind": None, "primary_field": None,
                    "code": FailureCode.SCORED.value, "replay_status": status["replay_status"],
                    "replay_stage": None, "replay_error": None,
                    "replay_detail": {
                        "primary_error": status["primary_error"],
                        "fallback_tool_error_count": status["fallback_tool_error_count"],
                        "fallback_tool_errors": status["fallback_tool_errors"],
                    },
                    "source_file": path.name,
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
                "runs": len(simulations),
                "scored_runs": len(simulations) - model_infra,
                "infra_errors": model_infra,
                "replay_status_counts": dict(model_status),
                "contract_violations": sum(types.values()),
                "violations_with_success_claim": sum(types_claimed.values()),
                "failure_type": dict(types.most_common()),
                "failure_type_success_claimed": dict(types_claimed),
                "primary_field": dict(primaries.most_common()),
                "examples": examples,
            }

        total = sum(pooled_type.values())
        claimed = sum(pooled_type_claimed.values())
        pooled_runs = sum(m["runs"] for m in models.values())
        output["domains"][domain] = {
            "agreement_with_tau2_db_check": {
                "agree": agreement[True],
                "disagree": agreement[False],
                "unchecked": agreement["unchecked"],
            },
            "input_inventory": {
                "matched_count": inventory["matched_count"],
                "excluded_count": inventory["excluded_count"],
                "excluded_reason": inventory["excluded_reason"],
                "excluded_file_names": inventory["excluded_file_names"],
                "input_file_list": inventory["input_file_list"],
                "file_errors": file_errors,
            },
            "replay_status_counts": dict(replay_status_counts),
            "infra_errors": domain_infra,
            "models": models,
            "pooled": {
                "runs": pooled_runs,
                "scored_runs": domain_runs_seen - domain_infra,
                "infra_errors": domain_infra,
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
        if "environment_fingerprint" in result:
            merged["environment_fingerprint"] = result["environment_fingerprint"]
        result = merged
    summary_out.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    print(json.dumps({d: {"agreement": v["agreement_with_tau2_db_check"], "pooled": v["pooled"]}
                      for d, v in result["domains"].items()}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
