"""Episode runner: normal tau2 run, contract check, optional repair, re-score.

Phase 1 runs a completely normal tau2 half-duplex episode through tau2's
own ``build_text_orchestrator`` + ``orchestrator.run()`` (LLM agent + LLM
user simulator, real airline tools on a live environment).

The contract verdict is then computed against the *live* environment DB
(``orchestrator.environment``) -- no replay needed for the agent state.

Repair arm only: if the contract is violated, ONE feedback ``UserMessage``
naming the failed postconditions is sent to the same agent instance
(continuing its conversation state), and the agent may make tool calls
(executed on the same live environment via ``env.get_response``, exactly
as the orchestrator does) for up to ``max_repair_steps`` generations.
The appended messages become part of the trajectory, and the episode is
re-scored with tau2's own ``evaluate_simulation`` (reward includes the
db_match check). The pre-repair reward of the repair arm's phase 1 is
also recorded for decomposition.
"""
from __future__ import annotations

import time
from typing import Any

from benchmark.live_repair.gold_contracts import (
    build_feedback_message,
    build_traceedge_contract,
    evaluate_traceedge,
    expected_snapshots,
    feedback_lines,
    nested_snapshot,
    required_effects,
)
from benchmark.tau2_contracts import _db_snapshot, check_contract

# Approximate USD per 1M tokens, used ONLY when tau2/litellm reports no
# cost for a model (e.g. unknown OpenRouter pricing). Matched by substring.
_PRICE_HINTS = [
    ("gemini-2.0-flash", 0.10, 0.40),
    ("gemini-2.5-flash", 0.30, 2.50),
    ("gpt-4o-mini", 0.15, 0.60),
    ("gpt-4.1-mini", 0.40, 1.60),
    ("deepseek", 0.30, 1.20),
]
_DEFAULT_PRICES = (0.50, 1.50)


def _token_estimate_cost(model: str, messages: list) -> float:
    prompt_tokens = completion_tokens = 0
    for m in messages or []:
        usage = getattr(m, "usage", None)
        if isinstance(usage, dict):
            prompt_tokens += int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
            completion_tokens += int(
                usage.get("completion_tokens") or usage.get("output_tokens") or 0
            )
    if not prompt_tokens and not completion_tokens:
        return 0.0
    in_price, out_price = _DEFAULT_PRICES
    for needle, ip, op in _PRICE_HINTS:
        if needle in model:
            in_price, out_price = ip, op
            break
    return (prompt_tokens * in_price + completion_tokens * out_price) / 1_000_000


def episode_cost(model: str, sim, messages_hint: list | None = None) -> tuple[float, str]:
    """(cost_usd, source) -- reported by tau2 if available, else token estimate."""
    reported = None
    parts = [getattr(sim, "agent_cost", None), getattr(sim, "user_cost", None)]
    if all(p is not None for p in parts):
        reported = float(parts[0]) + float(parts[1])
    if reported is None:
        messages = messages_hint or getattr(sim, "messages", None) or []
        total = sum(float(getattr(m, "cost", 0.0) or 0.0) for m in messages)
        reported = total if total > 0 else None
    if reported is not None and reported > 0:
        return reported, "tau2/litellm reported"
    est = _token_estimate_cost(model, messages_hint or getattr(sim, "messages", None) or [])
    return est, "token estimate (no reported cost)"


def _score(sim, task) -> dict:
    """Re-score a simulation with tau2's evaluator. Never raises."""
    from tau2.evaluator.evaluator import EvaluationType, evaluate_simulation
    from tau2.orchestrator.modes import CommunicationMode

    out: dict[str, Any] = {"reward": None, "db_match": None, "error": None}
    errors: list[str] = []
    for strict in (True, False):
        try:
            info = evaluate_simulation(
                simulation=sim,
                task=task,
                evaluation_type=EvaluationType.ALL,
                solo_mode=False,
                domain="airline",
                mode=CommunicationMode.HALF_DUPLEX,
                strict_replay=strict,
            )
            out["reward"] = float(info.reward)
            out["db_match"] = bool(info.db_check.db_match) if info.db_check else None
            out["reward_basis"] = [str(b) for b in (info.reward_basis or [])]
            if not strict:
                out["error"] = "scored with strict_replay=False (strict replay raised: " + "; ".join(errors) + ")"
            return out
        except Exception as exc:  # noqa: BLE001 - record and continue
            errors.append(f"strict_replay={strict}: {type(exc).__name__}: {exc}")
    out["error"] = " | ".join(errors)
    return out


def _rebuild_agent_state(agent, messages):
    """Fallback: rebuild LLMAgentState from trajectory messages."""
    from tau2.data_model.message import MultiToolMessage

    history = []
    for m in messages or []:
        if isinstance(m, MultiToolMessage):
            history.extend(m.tool_messages)
        elif type(m).__name__ in {"AssistantMessage", "UserMessage", "ToolMessage"}:
            history.append(m)
    return agent.get_init_state(message_history=history)


def run_episode(
    task,
    arm: str,
    model: str,
    seed: int,
    *,
    max_repair_steps: int = 8,
    timeout_s: float = 900,
) -> dict:
    from tau2.data_model.message import MultiToolMessage, UserMessage
    from tau2.data_model.simulation import TextRunConfig
    from tau2.runner.build import build_text_orchestrator

    initial, expected = expected_snapshots(task)
    required = required_effects(initial, expected)
    contract, n_post, n_skipped = build_traceedge_contract(str(task.id), required)

    config = TextRunConfig(
        domain="airline",
        agent="llm_agent",
        user="user_simulator",
        llm_agent=model,
        llm_user=model,
        llm_args_agent={"temperature": 0.0},
        llm_args_user={"temperature": 0.0},
        seed=seed,
        timeout=timeout_s,
    )
    orchestrator = build_text_orchestrator(config, task, seed=seed)
    env = orchestrator.environment

    t0 = time.time()
    sim = orchestrator.run()
    phase1_seconds = round(time.time() - t0, 1)
    messages = list(sim.messages or [])

    def verdict_now() -> dict:
        actual = _db_snapshot(env)
        verdict = check_contract(initial, expected, actual)
        return {
            "flat_verdict": {
                "satisfied": verdict["satisfied"],
                "missing_effect": verdict["missing_effect"][:20],
                "wrong_value": verdict["wrong_value"][:20],
                "unexpected_change": verdict["unexpected_change"][:20],
                "counts": {
                    k: len(verdict[k])
                    for k in ("missing_effect", "wrong_value", "unexpected_change")
                },
            },
            "traceedge": evaluate_traceedge(contract, nested_snapshot(env)),
            "actual_flat": actual,
        }

    pre = verdict_now()
    score_pre = _score(sim, task)

    record: dict[str, Any] = {
        "task_id": str(task.id),
        "arm": arm,
        "model": model,
        "seed": seed,
        "termination_reason": str(
            getattr(sim.termination_reason, "value", sim.termination_reason)
        ),
        "n_messages_phase1": len(messages),
        "max_steps_config": config.max_steps,
        "phase1_seconds": phase1_seconds,
        "gold_required_effects": len(required),
        "contract_postconditions": n_post,
        "contract_skipped_effects": n_skipped,
        "contract_before": pre["flat_verdict"],
        "contract_before_traceedge_ok": (pre["traceedge"] or {}).get("ok"),
        "reward_before_repair": score_pre["reward"],
        "db_match_before_repair": score_pre["db_match"],
        "score_error_before": score_pre.get("error"),
        "feedback_message": None,
        "repair_tool_calls": [],
        "repair_steps_used": 0,
        "contract_after": None,
        "contract_after_traceedge_ok": None,
        "reward": score_pre["reward"],
        "db_match": score_pre["db_match"],
        "score_error": score_pre.get("error"),
        "repair_attempted": False,
        "repair_succeeded": None,
        "error": None,
    }
    cost_phase1, cost_source = episode_cost(model, sim, messages)
    record["cost_phase1_usd"] = round(cost_phase1, 4)
    record["cost_source"] = cost_source

    if arm == "repair" and not pre["flat_verdict"]["satisfied"]:
        lines = feedback_lines(
            {
                "missing_effect": pre["flat_verdict"]["missing_effect"],
                "wrong_value": pre["flat_verdict"]["wrong_value"],
                "unexpected_change": pre["flat_verdict"]["unexpected_change"],
            },
            initial,
            expected,
            pre["actual_flat"],
        )
        feedback_text = build_feedback_message(lines)
        record["feedback_message"] = feedback_text
        record["repair_attempted"] = True

        agent = orchestrator.agent
        state = getattr(orchestrator, "agent_state", None)
        if state is None or not hasattr(state, "messages"):
            state = _rebuild_agent_state(agent, messages)

        feedback_msg = UserMessage.text(content=feedback_text)
        extended = list(messages)
        extended.append(feedback_msg)
        next_input = feedback_msg
        repair_cost = 0.0
        try:
            for step in range(max_repair_steps):
                record["repair_steps_used"] = step + 1
                resp, state = agent.generate_next_message(next_input, state)
                extended.append(resp)
                repair_cost += float(getattr(resp, "cost", 0.0) or 0.0)
                if getattr(resp, "is_tool_call", None) and resp.is_tool_call() and resp.tool_calls:
                    results = []
                    for tc in resp.tool_calls:
                        record["repair_tool_calls"].append(
                            {"name": tc.name, "arguments": tc.arguments}
                        )
                        results.append(env.get_response(tc))
                    wrapped = (
                        MultiToolMessage(role="tool", tool_messages=results)
                        if len(results) > 1
                        else results[0]
                    )
                    # Trajectory format (as produced by the orchestrator)
                    # stores individual ToolMessages; the evaluator's replay
                    # rejects MultiToolMessage entries in the history.
                    extended.extend(results)
                    next_input = wrapped
                    continue
                break  # agent replied with text: repair round is over
        except Exception as exc:  # noqa: BLE001
            record["error"] = f"repair loop: {type(exc).__name__}: {exc}"

        for i, m in enumerate(extended):
            try:
                m.turn_idx = i
            except Exception:
                pass
        sim.messages = extended
        messages = extended

        post = verdict_now()
        record["contract_after"] = post["flat_verdict"]
        record["contract_after_traceedge_ok"] = (post["traceedge"] or {}).get("ok")
        record["repair_succeeded"] = bool(post["flat_verdict"]["satisfied"])
        score_post = _score(sim, task)
        record["reward"] = score_post["reward"]
        record["db_match"] = score_post["db_match"]
        record["score_error"] = score_post.get("error")
        record["repair_cost_usd"] = round(repair_cost, 4)
    else:
        record["repair_cost_usd"] = 0.0

    total_cost, cost_source = episode_cost(model, sim, messages)
    record["cost_usd"] = round(total_cost, 4)
    record["cost_source_total"] = cost_source
    record["n_messages_total"] = len(messages)
    return record
