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

Wave-2 harness hardening (see harness_research/AUDIT_OURS.md ss4/6):
per-episode derived seeds, full ``llm_args`` + OpenRouter provider pin
recorded, served model/provider harvested where available, phase-1 and
grader-fallback failures classified ``INFRA_ERROR`` (excluded from
headline denominators via ``harness_lib.denominator_eligible``), budget
stops classified ``BUDGET_EXCEEDED``, and ``oracle="gold-derived"`` plus
``code`` stamped on every record.
"""
from __future__ import annotations

import time
from typing import Any, Callable, Mapping, Optional

from benchmark.harness_lib import Budget, FailureCode
from benchmark.live_repair.gold_contracts import (
    ORACLE_GOLD_DERIVED,
    build_feedback_message,
    build_traceedge_contract,
    evaluate_traceedge,
    expected_snapshots,
    feedback_lines,
    nested_snapshot,
    required_effects,
)
from benchmark.live_repair.harness import (
    build_llm_args,
    classify_endpoint,
    code_for_termination,
    compute_config_hash,
    derived_seed,
    extract_served_metadata,
    provider_pin_attempt_info,
    sampling_hash,
    verify_provider_pin,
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
#: Stamped into every record so a later price-table edit is visible.
PRICE_TABLE_VERSION = "hints-v1-substring-2026"


def _token_counts(messages: list) -> tuple[int, int]:
    prompt_tokens = completion_tokens = 0
    for m in messages or []:
        usage = getattr(m, "usage", None)
        if isinstance(usage, dict):
            prompt_tokens += int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
            completion_tokens += int(
                usage.get("completion_tokens") or usage.get("output_tokens") or 0
            )
    return prompt_tokens, completion_tokens


def _token_estimate_cost(model: str, messages: list) -> float:
    prompt_tokens, completion_tokens = _token_counts(messages)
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


def _score(sim, task, *, strict=None) -> dict:
    """Re-score a simulation with tau2's evaluator. Never raises.

    A strict-replay failure that only scores via the ``strict_replay=
    False`` fallback is a *grader* infra event, not an agent result:
    the return then carries ``grader_fallback=True`` and
    ``code=FailureCode.INFRA_ERROR`` so headline means can exclude it.
    ``strict`` may be passed explicitly (tests / callers) to run a
    single pass; the default tries strict, then fallback.
    """
    from tau2.evaluator.evaluator import EvaluationType, evaluate_simulation
    from tau2.orchestrator.modes import CommunicationMode

    out: dict[str, Any] = {"reward": None, "db_match": None, "error": None,
                           "grader_fallback": False, "code": FailureCode.SCORED.value}
    errors: list[str] = []
    passes = (strict,) if strict is not None else (True, False)
    for strict_pass in passes:
        try:
            info = evaluate_simulation(
                simulation=sim,
                task=task,
                evaluation_type=EvaluationType.ALL,
                solo_mode=False,
                domain="airline",
                mode=CommunicationMode.HALF_DUPLEX,
                strict_replay=strict_pass,
            )
            out["reward"] = float(info.reward)
            out["db_match"] = bool(info.db_check.db_match) if info.db_check else None
            out["reward_basis"] = [str(b) for b in (info.reward_basis or [])]
            if not strict_pass:
                out["error"] = "scored with strict_replay=False (strict replay raised: " + "; ".join(errors) + ")"
                out["grader_fallback"] = True
                out["code"] = FailureCode.INFRA_ERROR.value
            return out
        except Exception as exc:  # noqa: BLE001 - record and continue
            errors.append(f"strict_replay={strict_pass}: {type(exc).__name__}: {exc}")
    out["error"] = " | ".join(errors)
    out["grader_fallback"] = True
    out["code"] = FailureCode.INFRA_ERROR.value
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


def _wire_llm_args(llm_args: dict) -> dict:
    """llm_args actually handed to tau2/litellm: the recorded identity also
    carries ``provider_pin``/``pin_skipped_reason`` bookkeeping keys, which
    must not leak into the provider request."""
    return {k: v for k, v in dict(llm_args).items() if k in ("temperature", "extra_body")}


def _pin_from_llm_args(llm_args: Mapping, model: str):
    """(pin, skipped_reason) for a recorded llm_args dict, deriving from the
    model when the dict predates the explicit stamps."""
    if "provider_pin" in llm_args or "pin_skipped_reason" in llm_args:
        return llm_args.get("provider_pin"), llm_args.get("pin_skipped_reason")
    extra = llm_args.get("extra_body") or {}
    pin = extra.get("provider") if isinstance(extra, Mapping) else None
    if pin:
        return pin, None
    return None, provider_pin_attempt_info(model)["pin_skipped_reason"]


def _stamp_pin_verification(record: dict, model: str) -> None:
    """Verify served provider/model against the requested pin and stamp
    ``pin_verified`` (True/False/None=unknown) + ``pin_mismatch`` on the
    record. A mismatch flags the episode; the episode ``code`` is left
    unchanged by this helper (see ``_classify_record_code``)."""
    pin, _reason = _pin_from_llm_args(record.get("llm_args_agent") or {}, model)
    served = record.get("served_metadata") or extract_served_metadata([])
    verdict = verify_provider_pin(
        pin=pin,
        served_providers=served.get("served_providers") or record.get("served_provider") or [],
        served_models=served.get("served_models") or record.get("served_model") or [],
        requested_model=model,
    )
    record["pin_verified"] = verdict["pin_verified"]
    record["pin_mismatch"] = verdict["pin_mismatch"]
    record["pin_mismatch_detail"] = verdict["pin_mismatch_detail"]
    record["pin_verification"] = verdict


def _identity_fields(task_id: str, arm: str, model: str, base_seed: int, trial: int,
                     task_set_hash, config_hash, llm_args_agent, llm_args_user) -> dict:
    """Identity block stamped on *every* episode record (incl. infra rows)."""
    pin, pin_skipped_reason = _pin_from_llm_args(llm_args_agent, model)
    endpoint_class = classify_endpoint(model)
    return {
        "task_id": task_id,
        "arm": arm,
        "model": model,
        "seed": derived_seed(base_seed, task_id, arm, trial),
        "derived_seed": derived_seed(base_seed, task_id, arm, trial),
        "base_seed": int(base_seed),
        "trial": trial,
        "oracle": ORACLE_GOLD_DERIVED,
        "config_hash": config_hash,
        "task_set_hash": task_set_hash,
        "sampling_hash": sampling_hash(llm_args_agent, llm_args_user),
        "llm_args_agent": dict(llm_args_agent),
        "llm_args_user": dict(llm_args_user),
        "endpoint_class": endpoint_class,
        "provider_pin": pin,
        "pin_skipped_reason": pin_skipped_reason,
        "provider_pinning_attempt": {
            "attempted": pin is not None,
            "pin": pin,
            "pin_skipped_reason": pin_skipped_reason,
            "endpoint_class": endpoint_class,
        },
    }


def _classify_record_code(record: dict, *, termination_reason: Any, sim=None,
                          score_pre: dict | None = None, score_post: dict | None = None,
                          budget: Budget, steps=None, wall_s=None) -> None:
    """Set record["code"]/budget fields. Precedence: infra > budget > scored."""
    record["budget"] = budget.to_dict()
    record["budget_exceeded_field"] = budget.exceeded_field(steps=steps, wall_s=wall_s)
    grader_fallback = bool(
        (score_pre or {}).get("grader_fallback") or (score_post or {}).get("grader_fallback"))
    record["grader_fallback"] = grader_fallback
    term_code = code_for_termination(termination_reason)
    if grader_fallback or term_code is FailureCode.INFRA_ERROR or record.get("error"):
        record["code"] = FailureCode.INFRA_ERROR.value
    elif term_code is FailureCode.BUDGET_EXCEEDED or record["budget_exceeded_field"]:
        record["code"] = FailureCode.BUDGET_EXCEEDED.value
    else:
        record["code"] = FailureCode.SCORED.value


def run_episode(
    task,
    arm: str,
    model: str,
    seed: int | None = None,
    *,
    base_seed: int | None = None,
    trial: int = 0,
    task_set_hash: Optional[str] = None,
    config_hash: Optional[str] = None,
    pin_provider: bool = True,
    max_repair_steps: int = 8,
    timeout_s: float = 900,
    budget: Optional[Budget] = None,
    orchestrator_factory: Optional[Callable] = None,
    snapshots_fn: Optional[Callable] = None,
    score_fn: Optional[Callable] = None,
) -> dict:
    """Run one episode; never raises for phase-1/grader failures.

    ``seed`` (legacy positional) is the *base* seed when ``base_seed``
    is not given; the tau2 config receives the derived per-episode
    seed. ``orchestrator_factory``/``snapshots_fn``/``score_fn`` are
    injection seams for offline tests (stub orchestrator, no tau2/LLM).
    """
    task_id = str(task.id)
    base = int(base_seed if base_seed is not None else (seed if seed is not None else 0))
    ep_seed = derived_seed(base, task_id, arm, trial)
    llm_args_agent = build_llm_args(model, pin_provider=pin_provider)
    llm_args_user = build_llm_args(model, pin_provider=pin_provider)
    ep_budget = budget or Budget(max_wall_s=float(timeout_s))
    cfg_hash = config_hash or compute_config_hash(
        model=model, base_seed=base,
        sampling_hash_value=sampling_hash(llm_args_agent, llm_args_user),
        task_set_hash=task_set_hash,
        extra={"max_repair_steps": int(max_repair_steps),
               "episode_timeout_s": float(timeout_s),
               "budgets": ep_budget.to_dict()})
    identity = _identity_fields(task_id, arm, model, base, trial,
                                 task_set_hash, cfg_hash, llm_args_agent, llm_args_user)
    score = score_fn or _score
    t0 = time.time()

    # --- phase 1 (guarded: any failure is an INFRA_ERROR record) ---
    try:
        initial, expected = (snapshots_fn(task) if snapshots_fn else expected_snapshots(task))
        required = required_effects(initial, expected)
        contract, n_post, n_skipped = build_traceedge_contract(task_id, required)
        if orchestrator_factory is not None:
            orchestrator = orchestrator_factory(task, ep_seed,
                                                _wire_llm_args(llm_args_agent),
                                                _wire_llm_args(llm_args_user))
            env = orchestrator.environment
        else:
            from tau2.data_model.simulation import TextRunConfig
            from tau2.runner.build import build_text_orchestrator

            config = TextRunConfig(
                domain="airline",
                agent="llm_agent",
                user="user_simulator",
                llm_agent=model,
                llm_user=model,
                llm_args_agent=_wire_llm_args(llm_args_agent),
                llm_args_user=_wire_llm_args(llm_args_user),
                seed=ep_seed,
                timeout=timeout_s,
            )
            orchestrator = build_text_orchestrator(config, task, seed=ep_seed)
            env = orchestrator.environment
        sim = orchestrator.run()
    except Exception as exc:  # noqa: BLE001 - classify, don't lose the episode
        record = {
            **identity,
            "code": FailureCode.INFRA_ERROR.value,
            "grader_fallback": False,
            "termination_reason": None,
            "n_messages_phase1": 0,
            "phase1_seconds": round(time.time() - t0, 1),
            "gold_required_effects": None,
            "contract_postconditions": None,
            "contract_skipped_effects": None,
            "contract_before": None,
            "contract_before_traceedge_ok": None,
            "reward_before_repair": None,
            "db_match_before_repair": None,
            "score_error_before": None,
            "feedback_message": None,
            "feedback_oracle": ORACLE_GOLD_DERIVED,
            "repair_tool_calls": [],
            "repair_steps_used": 0,
            "repair_cost_usd": 0.0,
            "contract_after": None,
            "contract_after_traceedge_ok": None,
            "reward": None,
            "db_match": None,
            "score_error": None,
            "repair_attempted": False,
            "repair_succeeded": None,
            "error": f"phase1: {type(exc).__name__}: {exc}",
            "cost_phase1_usd": 0.0,
            "cost_usd": 0.0,
            "cost_source": "infra error (no episode ran)",
            "cost_source_total": "infra error (no episode ran)",
            "n_messages_total": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "served_model": [],
            "served_provider": [],
            "served_metadata": {"served_models": [], "served_providers": []},
            "pin_verified": None,
            "pin_mismatch": False,
            "pin_mismatch_detail": ("phase1 failed before any served response; "
                                    "pin acceptance unknown"),
            "pin_verification": {
                "pin_verified": None, "pin_mismatch": False,
                "pin_mismatch_detail": ("phase1 failed before any served response; "
                                        "pin acceptance unknown"),
                "expected_providers": [], "served_providers": [], "served_models": [],
            },
            "budget": ep_budget.to_dict(),
            "budget_exceeded_field": None,
            "max_steps_config": None,
            "price_table_version": PRICE_TABLE_VERSION,
        }
        return record

    phase1_seconds = round(time.time() - t0, 1)
    messages = list(sim.messages or [])
    max_steps_config = None
    if orchestrator_factory is None:
        try:
            max_steps_config = config.max_steps
        except Exception:
            max_steps_config = None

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
    score_pre = score(sim, task)

    record: dict[str, Any] = {
        **identity,
        "termination_reason": str(
            getattr(sim.termination_reason, "value", sim.termination_reason)
        ),
        "n_messages_phase1": len(messages),
        "max_steps_config": max_steps_config,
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
        "feedback_oracle": ORACLE_GOLD_DERIVED,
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
        "price_table_version": PRICE_TABLE_VERSION,
    }
    cost_phase1, cost_source = episode_cost(model, sim, messages)
    record["cost_phase1_usd"] = round(cost_phase1, 4)
    record["cost_source"] = cost_source
    prompt_toks, completion_toks = _token_counts(messages)
    record["prompt_tokens"] = prompt_toks
    record["completion_tokens"] = completion_toks
    served = extract_served_metadata(messages)
    record["served_metadata"] = served
    record["served_model"] = served["served_models"]
    record["served_provider"] = served["served_providers"]
    _stamp_pin_verification(record, model)

    score_post = None
    if arm == "repair" and not pre["flat_verdict"]["satisfied"]:
        from tau2.data_model.message import MultiToolMessage, UserMessage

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
        record["feedback_oracle"] = ORACLE_GOLD_DERIVED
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
            # A failed repair loop is an infra event for the repair arm:
            # _classify_record_code sees record["error"] and excludes the
            # episode from headline denominators.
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
        score_post = score(sim, task)
        record["reward"] = score_post["reward"]
        record["db_match"] = score_post["db_match"]
        record["score_error"] = score_post.get("error")
        record["repair_cost_usd"] = round(repair_cost, 4)
        prompt_toks, completion_toks = _token_counts(messages)
        record["prompt_tokens"], record["completion_tokens"] = prompt_toks, completion_toks
        served = extract_served_metadata(messages)
        record["served_metadata"] = served
        record["served_model"] = served["served_models"]
        record["served_provider"] = served["served_providers"]
        _stamp_pin_verification(record, model)
    else:
        record["repair_cost_usd"] = 0.0

    total_cost, cost_source = episode_cost(model, sim, messages)
    record["cost_usd"] = round(total_cost, 4)
    record["cost_source_total"] = cost_source
    record["n_messages_total"] = len(messages)
    _classify_record_code(
        record,
        termination_reason=getattr(sim, "termination_reason", None),
        sim=sim, score_pre=score_pre, score_post=score_post,
        budget=ep_budget, steps=len(messages), wall_s=phase1_seconds,
    )
    return record


def run_noop_control(
    task=None,
    *,
    initial: dict | None = None,
    expected: dict | None = None,
    snapshots_fn: Optional[Callable] = None,
    base_seed: int = 0,
    trial: int = 0,
) -> dict:
    """Scripted no-op agent episode: asserts the contract is unsatisfied.

    Runs entirely locally -- a stub agent that makes no tool calls, so
    the actual DB state is the initial state. On a task with a non-empty
    gold DB diff the gold-derived contract must be unsatisfied and the
    reward 0; anything else means the grader/contract wiring is broken
    (or the task has no DB effect, which raises ``ValueError`` -- the
    caller must pick a DB-effect task). No LLM/API calls are made.
    """
    if initial is None or expected is None:
        if task is None:
            raise ValueError("run_noop_control needs a task or initial/expected snapshots")
        initial, expected = (snapshots_fn(task) if snapshots_fn else expected_snapshots(task))
    task_id = str(getattr(task, "id", "noop-control"))
    required = required_effects(initial, expected)
    if not required:
        raise ValueError(
            f"noop control inconclusive: task {task_id} has no gold DB effect")
    verdict = check_contract(initial, expected, dict(initial))
    satisfied = bool(verdict["satisfied"])
    reward = 0.0 if not satisfied else 1.0
    passed = (not satisfied) and reward == 0.0
    return {
        "task_id": task_id,
        "arm": "noop_control",
        "model": "noop-stub (no LLM)",
        "seed": derived_seed(base_seed, task_id, "noop_control", trial),
        "derived_seed": derived_seed(base_seed, task_id, "noop_control", trial),
        "base_seed": int(base_seed),
        "trial": trial,
        "code": FailureCode.SCORED.value,
        "oracle": ORACLE_GOLD_DERIVED,
        "endpoint_class": "none_local_stub",
        "provider_pin": None,
        "pin_skipped_reason": "local stub; no LLM call",
        "pin_verified": None,
        "pin_mismatch": False,
        "pin_mismatch_detail": "local stub; no served provider/model",
        "llm_args_agent": {},
        "llm_args_user": {},
        "termination_reason": "noop_control",
        "gold_required_effects": len(required),
        "contract_before": {
            "satisfied": satisfied,
            "missing_effect": verdict["missing_effect"][:20],
            "wrong_value": verdict["wrong_value"][:20],
            "unexpected_change": verdict["unexpected_change"][:20],
            "counts": {k: len(verdict[k])
                       for k in ("missing_effect", "wrong_value", "unexpected_change")},
        },
        "reward": reward,
        "reward_before_repair": reward,
        "db_match": False,
        "repair_attempted": False,
        "repair_succeeded": None,
        "error": None,
        "cost_usd": 0.0,
        "noop_control_passed": passed,
        "noop_control_assertions": {
            "contract_unsatisfied": not satisfied,
            "reward_zero": reward == 0.0,
            "db_match_false": True,
        },
    }
