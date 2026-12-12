"""Gold-derived contracts for tau2 airline tasks.

Reuses ``benchmark/tau2_contracts.py`` (proven to agree with tau2's own
db_match checker) for the authoritative field-level verdict, and
``src/traceedge/contracts.py`` (``Contract``) for a declarative
postcondition object built from the same gold required-effects.

For each task we replay the gold actions on a fresh airline environment
(the same procedure as ``tau2_contracts.run``) to obtain the expected
final state, snapshot the initial state, and derive:

- ``initial`` / ``expected``: flattened snapshots (``tau2_contracts.flatten``)
- required effects: flattened keys where ``expected != initial``
- a TraceEdge ``Contract`` whose postconditions are the required effects
  with contract-literal-friendly scalar values (str/int/bool). Effects
  with float/list/dict/None values, or expressions the TraceEdge parser
  rejects, are skipped in the ``Contract`` object (counted in the return
  dict) but remain covered by the authoritative ``check_contract`` verdict.
"""
from __future__ import annotations

from typing import Any

from benchmark.tau2_contracts import _db_snapshot, _environment_factory, check_contract, flatten

#: Every contract/feedback row in this harness is gold-derived (expected
#: state from replaying gold actions); runner records stamp this on
#: every episode so the leakage-by-design is machine-readable, not prose.
ORACLE_GOLD_DERIVED = "gold-derived"


def expected_snapshots(task) -> tuple[dict, dict]:
    """(initial, expected) flattened snapshots for a task (no LLM calls)."""
    get_environment = _environment_factory("airline")
    init = task.initial_state
    init_data = init.initialization_data if init else None
    init_actions = init.initialization_actions if init else None
    history = (init.message_history or []) if init else []

    base = get_environment()
    base.set_state(
        initialization_data=init_data,
        initialization_actions=init_actions,
        message_history=history,
        strict=False,
    )
    gold = get_environment()
    gold.set_state(
        initialization_data=init_data,
        initialization_actions=init_actions,
        message_history=history,
        strict=False,
    )
    for action in (task.evaluation_criteria.actions or []) if task.evaluation_criteria else []:
        try:
            gold.make_tool_call(
                tool_name=action.name, requestor=action.requestor, **action.arguments
            )
        except Exception:  # benchmark tolerates failing gold actions
            pass
    return _db_snapshot(base), _db_snapshot(gold)


def required_effects(initial: dict, expected: dict) -> dict[str, Any]:
    """Flattened keys whose expected value differs from the initial value."""
    out = {}
    for key in sorted(set(initial) | set(expected)):
        want = expected.get(key)
        if want != initial.get(key):
            out[key] = want
    return out


def _contract_literal(value: Any) -> str | None:
    """Format a scalar as a TraceEdge contract literal, or None if unsupported."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str) and '"' not in value and "\n" not in value:
        return f'"{value}"'
    return None  # floats, None, lists, dicts: not contract-literal friendly


def build_traceedge_contract(task_id: str, required: dict[str, Any]):
    """Build a TraceEdge Contract from required effects.

    Returns (contract_or_None, n_postconditions, n_skipped).
    ``Contract._parse`` raises on unsafe tokens (e.g. "(" appears inside
    some string values), so each candidate expression is validated first.
    """
    from traceedge.contracts import Contract

    expressions: list[str] = []
    skipped = 0
    for key in sorted(required):
        lit = _contract_literal(required[key])
        if lit is None:
            skipped += 1
            continue
        expr = f"equals {key} == {lit}"
        try:
            Contract._parse(expr)
        except Exception:
            skipped += 1
            continue
        expressions.append(expr)
    if not expressions:
        return None, 0, skipped
    contract = Contract(
        name=f"tau2-airline-task-{task_id}",
        target=str(task_id),
        postconditions=expressions,
    )
    return contract, len(expressions), skipped


def evaluate_traceedge(contract, nested_state: dict) -> dict | None:
    """Evaluate a TraceEdge Contract on a nested (model_dump) state."""
    if contract is None:
        return None
    result = contract.evaluate(nested_state)
    return {
        "ok": result.ok,
        "n_postconditions": len(result.observations),
        "failed": [
            {"expression": o.expression, "observed": repr(o.observed)[:200]}
            for o in result.observations
            if not o.passed
        ][:20],
    }


def nested_snapshot(environment) -> dict:
    """Nested (non-flattened) DB state for TraceEdge Contract evaluation."""
    return environment.tools.db.model_dump()


def feedback_lines(verdict: dict, initial: dict, expected: dict, actual: dict,
                   max_lines: int = 10) -> list[str]:
    """Human/agent-readable failed-postcondition lines from a verdict."""
    def fmt(v) -> str:
        return repr(v)[:120]

    lines: list[str] = []
    for key in verdict.get("missing_effect", []):
        lines.append(
            f"state check failed: {key} != {fmt(expected.get(key))} "
            f"(required effect missing; still {fmt(initial.get(key))})"
        )
    for key in verdict.get("wrong_value", []):
        lines.append(
            f"state check failed: {key} != {fmt(expected.get(key))} "
            f"(currently {fmt(actual.get(key))})"
        )
    for key in verdict.get("unexpected_change", []):
        lines.append(
            f"state check failed: {key} changed unexpectedly to "
            f"{fmt(actual.get(key))} (should remain {fmt(initial.get(key))})"
        )
    extra = len(lines) - max_lines
    lines = lines[:max_lines]
    if extra > 0:
        lines.append(f"... and {extra} more failed state checks")
    return lines


def build_feedback_message(lines: list[str]) -> str:
    """The single feedback message sent to the agent in the repair arm."""
    body = "\n".join(f"- {line}" for line in lines)
    return (
        "[Automated verification check] Your previous work has finished, but "
        "the final state does not match the required outcome. Please fix the "
        "following using tool calls now (do not only reply with text):\n"
        f"{body}\n"
        "Correct the state with tool calls, then confirm when done."
    )
