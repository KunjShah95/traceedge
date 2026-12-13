"""Gold-free outcome contracts for tau2-bench (Idea C).

Contracts in ``benchmark/tau2_contracts.py`` are compiled from the task's
expected (gold) effect, which a reviewer can attack as circular: the
expected final DB is derived from the gold solution itself. This module
synthesises candidate contracts from ONLY the user instruction text and
the (agent-visible) domain policy text -- never from gold actions, the
expected DB, env/nl assertions, hidden initial DB state, or rewards.
Those forbidden inputs are used only *after* synthesis, to score the
result against tau2-bench's own db_match and against the gold-contract
verdicts already published in ``benchmark/results/tau2_contracts_runs.jsonl``.

Modes:
  --mode heuristic   deterministic rules over instruction + policy text (no API)
  --mode llm         OpenRouter (OPENROUTER_API_KEY, cheap tier, hard-capped)

Outputs (merged per mode, so an llm run never clobbers heuristic results):
  benchmark/results/gold_free_specs.json       synthesised specs (sample + counts)
  benchmark/results/gold_free_contracts.json   agreement / precision / recall
  benchmark/results/gold_free_llm_cache.jsonl  per-task LLM cache (appended + flushed
                                               after every call; resume skips tasks
                                               already cached for the same prompt hash
                                               AND model/provider-pin identity)

LLM reproducibility pinning (audit sections 13/17): every OpenRouter request body
carries a provider routing pin (``provider: {"order": [<provider>],
"allow_fallbacks": false}``) and the full request body (minus the API key, which
lives only in the Authorization header) is recorded in the spec and the cache.
The prior run's cache (``gold_free_specs.json`` -> ``llm_cache``) recorded only
the requested model (``google/gemini-2.5-flash-lite``) and usage -- no served
model and no provider -- so there is no recorded serving provider to pin to.
Instead the pin is derived deterministically from the model id prefix
(``google/...`` -> provider ``Google``) with ``allow_fallbacks: false``, so a
different provider can never silently serve a rerun; the served model/provider
returned in the response are recorded alongside the requested model. A pre-call
budget reserve (estimated prompt tokens + ``max_tokens``, both at catalog
prices) is checked before every call and stops the run with a
``BUDGET_EXCEEDED`` reason instead of overshooting the cap after the fact.

Postcondition syntax mirrors ``traceedge.contracts`` operators
(exists/absent/equals/any_of/neq/gte/lte) but paths are resolved over the
*flattened* replay snapshot used by tau2_contracts.flatten(), because
retail order ids contain '#' (e.g. orders.#W2378156.status), which the
Contract expression regex does not admit in a path. Airline paths are
additionally valid Contract expressions (checked in tests).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

RESULTS_DIR = ROOT / "benchmark" / "results"
SPECS_OUT = RESULTS_DIR / "gold_free_specs.json"
METRICS_OUT = RESULTS_DIR / "gold_free_contracts.json"
GOLD_RUNS = RESULTS_DIR / "tau2_contracts_runs.jsonl"
DEFAULT_TAU2_RESULTS = Path(r"C:\TRACEBUILD_data\tau2-bench\data\tau2\results\final")
LLM_CACHE_JSONL = RESULTS_DIR / "gold_free_llm_cache.jsonl"
BUDGET_EXCEEDED = "BUDGET_EXCEEDED"

FORBIDDEN_INPUTS = [
    "evaluation_criteria.actions (gold solution actions)",
    "expected/final DB state derived from gold actions",
    "env_assertions / nl_assertions / communicate_info",
    "initial_state initialization_data/actions (hidden DB setup)",
    "reward_info / db_match (evaluation only, after synthesis)",
]

# ---------------------------------------------------------------- synthesis --
# Whitelisted instruction fields: the request itself (reason_for_call) and
# what the user knows about themselves (known_info: name, user id).
# task_instructions are excluded: they are user-*simulator* meta-directives
# (how to behave mid-conversation, conditional traps), not the request.
INSTRUCTION_FIELDS = ("reason_for_call", "known_info")


def extract_instruction_text(task: dict) -> str:
    """User-visible instruction text only. Everything else in the task dict
    (evaluation_criteria, initial_state, ...) is deliberately not read."""
    instructions = ((task.get("user_scenario") or {}).get("instructions") or {})
    parts = [str(instructions.get(f) or "") for f in INSTRUCTION_FIELDS]
    if task.get("ticket"):  # telecom: user-facing issue ticket given to the agent
        parts.append(str(task["ticket"]))
    return "\n".join(p for p in parts if p.strip())


def _lit(value: Any) -> str:
    return json.dumps(value) if isinstance(value, str) else repr(value)


def _split_unquoted_pipe(raw: str) -> list[str]:
    """Split on ``|`` outside double/single quotes (so a pipe inside a
    quoted literal is data, not the ``any_of`` separator)."""
    parts: list[str] = []
    buf: list[str] = []
    quote: str | None = None
    escaped = False
    for ch in raw:
        if escaped:
            buf.append(ch)
            escaped = False
            continue
        if ch == "\\" and quote == '"':
            buf.append(ch)
            escaped = True
            continue
        if quote is not None:
            buf.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in ('"', "'"):
            quote = ch
            buf.append(ch)
            continue
        if ch == "|":
            parts.append("".join(buf))
            buf = []
            continue
        buf.append(ch)
    parts.append("".join(buf))
    return parts


def _parse_literal_strict(raw: str) -> Any:
    """Parse exactly one literal token, rejecting trailing garbage such as
    a pipe-injection suffix (``"a" | evil``) for single-value operators.
    A pipe *inside* a quoted literal remains ordinary string data."""
    token = raw.strip()
    if not token:
        raise ValueError("empty literal")
    if token.startswith('"'):
        # json.loads rejects trailing data after the closing quote.
        value = json.loads(token)
        if not isinstance(value, str):
            raise ValueError(f"bad literal: {raw!r}")
        return value
    if token.startswith("'"):
        if len(token) < 2 or not token.endswith("'") or "'" in token[1:-1]:
            raise ValueError(f"bad literal: {raw!r}")
        return token[1:-1]
    if "|" in token:
        raise ValueError(f"pipe outside quoted literal (injection?): {raw!r}")
    return _parse_literal(token)


def _parse_literal(raw: str) -> Any:
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == '"' and raw[-1] == '"':
        return json.loads(raw)
    if len(raw) >= 2 and raw[0] == "'" and raw[-1] == "'":
        return raw[1:-1]
    if raw.lower() in ("true", "no_bool_true"):
        return True
    if raw.lower() == "false":
        return False
    try:
        return int(raw)
    except ValueError:
        try:
            return float(raw)
        except ValueError:
            return raw


_OPS = ("exists", "absent", "equals", "any_of", "neq", "gte", "lte")


def parse_postcondition(expression: str) -> tuple[str, str, Any]:
    """Parse one postcondition over a flattened-state path."""
    expression = expression.strip()
    for op in _OPS:
        if expression.startswith(op + " "):
            rest = expression[len(op) + 1 :].strip()
            break
    else:
        raise ValueError(f"unsupported operator: {expression!r}")
    if op in ("exists", "absent"):
        if not re.fullmatch(r"[\w.\[\]#-]+", rest):
            raise ValueError(f"bad path: {expression!r}")
        return op, rest, None
    symbol = "==" if op in ("equals", "any_of") else {"neq": "!=", "gte": ">=", "lte": "<="}[op]
    if symbol not in rest:
        raise ValueError(f"missing {symbol}: {expression!r}")
    path, raw = rest.split(symbol, 1)
    path = path.strip()
    if not re.fullmatch(r"[\w.\[\]#-]+", path):
        raise ValueError(f"bad path: {expression!r}")
    if op == "any_of":
        parts = [p for p in _split_unquoted_pipe(raw) if p.strip()]
        if not parts:
            raise ValueError(f"missing value: {expression!r}")
        return op, path, tuple(_parse_literal_strict(p) for p in parts)
    return op, path, _parse_literal_strict(raw)


def evaluate_postconditions(expressions: list[str], flat_state: dict) -> tuple[bool, list[dict]]:
    observations = []
    ok = True
    for expression in expressions:
        op, path, expected = parse_postcondition(expression)

        def present(p: str) -> bool:
            return any(k == p or k.startswith(p + ".") or k.startswith(p + "[") for k in flat_state)

        if op == "exists":
            passed, observed = present(path), None
        elif op == "absent":
            passed, observed = not present(path), None
        else:
            found = path in flat_state
            observed = flat_state.get(path)
            if op == "equals":
                passed = found and observed == expected
            elif op == "any_of":
                passed = found and observed in expected
            elif op == "neq":
                passed = found and observed != expected
            elif op == "gte":
                passed = found and isinstance(observed, (int, float)) and observed >= expected
            else:
                passed = found and isinstance(observed, (int, float)) and observed <= expected
        observations.append({"postcondition": expression, "passed": bool(passed), "observed": observed})
        ok = ok and passed
    return ok, observations


def _user_name(text: str) -> tuple[str, str] | None:
    m = re.search(r"[Yy]ou are ([A-Z][a-z]+) ([A-Z][a-z]+)", text)
    return (m.group(1), m.group(2)) if m else None


def _policy_flags(policy_text: str) -> dict[str, bool]:
    p = (policy_text or "").lower()
    return {
        "cancel_within_24h": "within the last 24" in p,
        "cancel_business": "business flight" in p,
        "cancel_airline_cancelled": "cancelled by airline" in p or "flight is cancelled by" in p,
        "insurance_covers_health_weather": "health or weather" in p,
        "insurance_add_forbidden": "cannot add insurance after initial booking" in p,
        "retail_statuses": all(s in p for s in ("'pending'", "'delivered'", "'cancelled'")),
        "retail_return_status": "return requested" in p,
        "retail_exchange_status": "exchange requested" in p,
        "retail_modify_status": "items modifed" in p or "items modified" in p,
    }


# Textual hedges/uncertainty: the request is explicitly conditional or the
# entity is guessed, so the resulting effect is not determined by the text.
_HEDGE = re.compile(r"\b(guess|not (?:100% )?sure|considering|even if|if available|if possible)\b")


def _airline(text: str, low: str, flags: dict, entities: dict, post: list[str], reasons: list[str], intents: set[str]) -> None:
    res_ids = sorted(set(re.findall(r"\b[A-Z][A-Z0-9]{5}\b", text)))
    # 6-char tokens that are not reservation ids (airport/date fragments)
    res_ids = [r for r in res_ids if re.search(rf"\b{r}\b", text) and r.isalnum()]
    entities["reservation_ids"] = res_ids
    # Clause-scoped cancel/cabin handling: split sentences, and when one
    # sentence mixes intents ("cancel two (A and B) and upgrade a third (C)
    # to business") assign ids left/right of the cabin verb.
    segments = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()] or [text]
    cancel_ids: list[str] = []
    cabin_target: tuple[str, str] | None = None
    any_cancel = False
    undecided_clause = False  # a detected clause we cannot decide -> suppress partial specs
    for seg in segments:
        seg_low = seg.lower()
        seg_ids = [r for r in res_ids if re.search(rf"\b{r}\b", seg)]
        cabin_m = re.search(r"(upgrade|downgrade|change|switch)[^.]{0,60}?\bto (basic economy|economy|business)\b", seg_low)
        has_cancel = "cancel" in seg_low
        if has_cancel:
            any_cancel = True
            intents.add("cancel")
            negated = bool(re.search(r"(don'?t|do not|not) (want to )?cancel|without cancel", seg_low))
            if cabin_m and seg_ids:
                head = seg[: cabin_m.start()]
                head_ids = [r for r in seg_ids if r in head]
                tail_ids = [r for r in seg_ids if r not in head_ids]
            else:
                head_ids, tail_ids = seg_ids, []
            # eligibility cues may sit in a neighbouring sentence -> search the
            # whole instruction; the business cue stays clause-local (above).
            covered, negative = [], []
            if flags["cancel_within_24h"] and re.search(
                r"within (the last )?24|booked[^.]{0,20}this morning|just booked|booked .*today", low
            ):
                covered.append("booked within 24h (policy)")
            if flags["cancel_airline_cancelled"] and re.search(r"airline (cancelled|canceled)|flight was cancelled", low):
                covered.append("airline-cancelled flight (policy)")
            # business counts as cancel-eligibility only as a property of the
            # flight being cancelled, not as a separate upgrade clause.
            if flags["cancel_business"] and re.search(r"(your|the|a) business (flight|reservation)|business flight[^.]{0,30}cancel|cancel[^.]{0,40}business flight", seg_low) and not cabin_m:
                covered.append("business flight (policy)")
            if flags["insurance_covers_health_weather"] and "insurance" in low and re.search(
                r"\b(sick|ill|hospital|health|weather|hurricane|storm|medical)\b", low
            ):
                covered.append("insured health/weather reason (policy)")
            if re.search(r"more than 24 hours|over 24 hours|a (week|month) ago|booked .*days? ago", low):
                negative.append(">24h since booking")
            if negated:
                intents.add("cancel_negated")
                if head_ids:
                    post.append(f"exists reservations.{head_ids[0]}.reservation_id")
                elif len(res_ids) == 1:
                    post.append(f"exists reservations.{res_ids[0]}.reservation_id")
            elif not head_ids:
                reasons.append("cancel intent but no reservation id in that clause of the instruction text")
            elif covered and not negative:
                cancel_ids.extend(head_ids)
            elif negative and not covered:
                post.append(f"exists reservations.{head_ids[0]}.reservation_id")
            else:
                undecided_clause = True
                reasons.append(
                    "cancel eligibility (booking age/cabin/insurance/reason) not decidable from instruction+policy text"
                )
            if cabin_m and tail_ids and not _HEDGE.search(low):
                cabin_target = (tail_ids[0], cabin_m.group(2).replace(" ", "_"))
        elif cabin_m and seg_ids and not _HEDGE.search(low):
            cabin_target = (seg_ids[0], cabin_m.group(2).replace(" ", "_"))
        elif cabin_m and not seg_ids and len(res_ids) == 1 and not _HEDGE.search(low):
            cabin_target = (res_ids[0], cabin_m.group(2).replace(" ", "_"))
    if any_cancel and not res_ids:
        reasons.append("cancel intent but no reservation id in instruction text")
    if undecided_clause:
        # A partial contract (e.g. cabin-only when the cancel clause is
        # undecidable) would predict success for runs the gold verdict
        # fails on the missing clause. Suppress the whole spec instead.
        reasons.append("partial spec suppressed: an undecidable clause remains")
        return
    for rid in dict.fromkeys(cancel_ids):
        post.append(f"absent reservations.{rid}")
    if cabin_target:
        intents.add("cabin_change")
        post.append(f'equals reservations.{cabin_target[0]}.cabin == {_lit(cabin_target[1])}')
    # route change with named segment: new origin/destination airport codes
    route_matches = re.findall(r"from ([A-Z]{3}) to ([A-Z]{3})\b", text)
    route_m = route_matches[-1] if route_matches else None  # "from X to Y to a nonstop from X to Z": new route is last
    # Policy: basic-economy flights cannot be modified. Cabin is hidden state
    # unless the text states a non-basic cabin, so flight/route/date changes
    # are only assertable when the text states one.
    cabin_stated = bool(re.search(r"\bbusiness\b", low)) or bool(re.search(r"(?<!basic )economy", low))
    if route_m and res_ids and not cabin_stated and re.search(r"change|nonstop|switch", low):
        reasons.append("flight change eligibility depends on hidden cabin (policy: basic-economy flights cannot be modified)")
    if route_m and res_ids and cabin_stated and re.search(r"change|nonstop|switch", low):
        if "return" in low and "outgoing" not in low:
            seg_idx = 1
        elif "outgoing" in low or "one-way" in low or "one way" in low:
            seg_idx = 0
        else:
            seg_idx = None
        if seg_idx is not None:
            intents.add("route_change")
            post.append(f'equals reservations.{res_ids[0]}.flights[{seg_idx}].origin == {_lit(route_m[0])}')
            post.append(f'equals reservations.{res_ids[0]}.flights[{seg_idx}].destination == {_lit(route_m[1])}')
    # baggage: necessary-condition lower bounds only (baseline is hidden DB state)
    bag_m = re.search(r"(\d+)\s+checked bag", low)
    if bag_m and res_ids and re.search(r"add|have|with|allow", low):
        intents.add("baggage")
        post.append(f"gte reservations.{res_ids[0]}.total_baggages >= {int(bag_m.group(1))}")
    # insurance purchase on an existing reservation: policy forbids adding it
    # after booking, and the pre-existing value is hidden state -> abstain clause.
    if flags["insurance_add_forbidden"] and re.search(r"add (the )?insurance|buy insurance|purchase insurance", low) and "book" not in low.split("insurance")[0][-40:]:
        intents.add("insurance_add")
        reasons.append("policy forbids adding insurance after initial booking; unchanged value not expressible without baseline")
    # passenger rename
    name_m = re.search(r"change (?:the |your )?(?:passenger|name)[^.]{0,30}?to (yourself|[A-Z][a-z]+)(?: ([A-Z][a-z]+))?", text)
    if name_m and res_ids:
        intents.add("passenger_rename")
        first, last = name_m.group(1), name_m.group(2)
        if first.lower() == "yourself":
            who = _user_name(text)
            if who:
                first, last = who
        if first and first.lower() != "the":
            post.append(f'equals reservations.{res_ids[0]}.passengers[0].first_name == {_lit(first)}')
            if last:
                post.append(f'equals reservations.{res_ids[0]}.passengers[0].last_name == {_lit(last)}')
    # flight date change: segment named in text, year from policy current time
    date_m = re.search(r"(?:to|on|for) (january|february|march|april|may|june|july|august|september|october|november|december) (\d{1,2})\b", low)
    if date_m and res_ids and cabin_stated and re.search(r"change|move|push back|delay|reschedule", low):
        months = {m: i + 1 for i, m in enumerate(
            ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"])}
        iso = f"2024-{months[date_m.group(1)]:02d}-{int(date_m.group(2)):02d}"  # year: airline policy is dated 2024-05-15
        seg = 1 if "return" in low and "outgoing" not in low else 0
        intents.add("flight_date_change")
        post.append(f'equals reservations.{res_ids[0]}.flights[{seg}].date == {_lit(iso)}')
    if re.search(r"book (a |an |me )?(one-way|round|flight|a flight)", low) and not res_ids:
        intents.add("book_new")
        reasons.append("new booking: resulting reservation id not in instruction text (hidden DB outcome)")


def _retail(text: str, low: str, flags: dict, entities: dict, post: list[str], reasons: list[str], intents: set[str]) -> None:
    order_ids = sorted(set("#" + m for m in re.findall(r"#(W\d{7})\b", text)))
    entities["order_ids"] = order_ids
    has_exchange = "exchange" in low
    has_return = bool(re.search(r"\breturn\b", low))
    wants_cancel = "cancel" in low and not re.search(r"don'?t (want to )?cancel|change your mind", low)
    # Hidden pre-state cues in the text: policy gates exchange/return on
    # delivered orders and cancel/modify on pending ones. Exchange of a
    # pending order is really a modify, so without a delivered cue the
    # resulting status is not determined by the text -> abstain that clause.
    delivered_cue = bool(re.search(r"received|delivered|arrived|you got|has arrived", low))
    pending_cue = bool(re.search(r"pending|recently placed|just placed|you placed|ordered by mistake|placed an? order", low))
    hedge_global = bool(_HEDGE.search(low))
    # Clause-scoped: an order id only inherits the verb in its own sentence
    # (multi-request instructions mention several orders with different verbs).
    segments = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()] or [text]
    for seg in segments:
        seg_low = seg.lower()
        seg_ids = [o for o in order_ids if o in seg]
        if _HEDGE.search(seg_low):
            if seg_ids:
                reasons.append("hedged/uncertain clause (guessed id or conditional request) -> no postcondition")
            continue
        seg_cancel = "cancel" in seg_low and not re.search(r"don'?t (want to )?cancel", seg_low)
        seg_exchange = "exchange" in seg_low
        seg_return = bool(re.search(r"\breturn\b", seg_low))
        seg_modify = bool(re.search(r"\b(modify|change)\b[^.]{0,50}\b(pending|items?)\b|pending[^.]{0,40}(modify|change)", seg_low))
        for oid in seg_ids:
            base = f"orders.{oid}.status"
            if seg_cancel and not (seg_exchange or seg_return):
                intents.add("cancel_order")
                if delivered_cue and not pending_cue:
                    reasons.append("cancel of a delivered order is policy-barred; outcome depends on hidden status")
                elif flags["retail_statuses"]:
                    post.append(f'equals {base} == {_lit("cancelled")}')
                else:
                    reasons.append("policy text does not list order statuses needed for a cancel postcondition")
            if seg_exchange and seg_return and flags["retail_return_status"] and flags["retail_exchange_status"]:
                intents.add("exchange_or_return")
                post.append(f"any_of {base} == {_lit('return requested')} | {_lit('exchange requested')} | {_lit('pending (items modifed)')} | {_lit('pending (items modified)')}")
            elif seg_exchange and flags["retail_exchange_status"]:
                # Hidden pre-state decides the tool: delivered -> exchange
                # ('exchange requested'), pending -> modify ('pending (items
                # modifed)'). The disjunction is a sound necessary condition
                # under either pre-state (policy statuses).
                intents.add("exchange_order")
                post.append(f"any_of {base} == {_lit('exchange requested')} | {_lit('pending (items modifed)')} | {_lit('pending (items modified)')}")
            elif seg_return and flags["retail_return_status"]:
                intents.add("return_order")
                if delivered_cue:
                    post.append(f'equals {base} == {_lit("return requested")}')
                else:
                    reasons.append("return without delivered cue: hidden order status")
            if seg_modify and flags["retail_modify_status"]:
                intents.add("modify_items")
                post.append(f"any_of {base} == {_lit('pending (items modifed)')} | {_lit('pending (items modified)')}")
    if hedge_global and not order_ids:
        reasons.append("hedged order request with no order id in instruction text")
    if not order_ids and (has_exchange or has_return or wants_cancel):
        intents.add("order_action_no_id")
        reasons.append("order action intent but no order id in instruction text (id revealed only in conversation)")


def synthesize_heuristic(domain: str, instruction_text: str, policy_text: str) -> dict:
    """Deterministic gold-free synthesis. Inputs are ONLY the user
    instruction text and the agent-visible policy text."""
    low = instruction_text.lower()
    flags = _policy_flags(policy_text)
    entities: dict[str, Any] = {}
    post: list[str] = []
    reasons: list[str] = []
    intents: set[str] = set()
    if domain == "airline":
        _airline(instruction_text, low, flags, entities, post, reasons, intents)
    elif domain == "retail":
        _retail(instruction_text, low, flags, entities, post, reasons, intents)
    else:
        reasons.append(f"no heuristic rules for domain {domain!r} (device-state paths are not in policy text)")
    # de-duplicate, keep order
    post = list(dict.fromkeys(post))
    for expr in post:  # every emitted postcondition must parse
        parse_postcondition(expr)
    return {
        "domain": domain,
        "source": "heuristic",
        "instruction_sha256": __import__("hashlib").sha256(instruction_text.encode()).hexdigest(),
        "entities": entities,
        "intents": sorted(intents),
        "postconditions": post,
        "abstain": not post,
        "abstain_reasons": reasons if not post else reasons,
    }


# ------------------------------------------------------------------- metrics --
def confusion(gold: list[bool], pred: list[bool]) -> dict:
    tp = sum(1 for g, p in zip(gold, pred) if g and p)
    fp = sum(1 for g, p in zip(gold, pred) if not g and p)
    fn = sum(1 for g, p in zip(gold, pred) if g and not p)
    tn = sum(1 for g, p in zip(gold, pred) if not g and not p)

    def prf(tp_, fp_, fn_):
        precision = tp_ / (tp_ + fp_) if tp_ + fp_ else None
        recall = tp_ / (tp_ + fn_) if tp_ + fn_ else None
        f1 = 2 * precision * recall / (precision + recall) if precision and recall else (0.0 if precision is not None else None)
        return precision, recall, f1

    p_s, r_s, f_s = prf(tp, fp, fn)          # success-as-positive
    p_f, r_f, f_f = prf(tn, fn, fp)          # failure-as-positive
    n = tp + fp + fn + tn
    return {
        "n": n, "tp_success": tp, "fp_predicted_success_gold_fail": fp,
        "fn_predicted_fail_gold_success": fn, "tn_both_fail": tn,
        "agreement": round((tp + tn) / n, 4) if n else None,
        "success_as_positive": {"precision": p_s, "recall": r_s, "f1": f_s},
        "failure_as_positive": {"precision": p_f, "recall": r_f, "f1": f_f},
    }


def _load_gold_runs() -> dict[tuple, dict]:
    out = {}
    if GOLD_RUNS.exists():
        for line in GOLD_RUNS.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                out[(r["model"], r["domain"], str(r["task_id"]), r.get("trial"))] = r
    return out


def _domain_of(filename: str) -> str | None:
    for d in ("airline", "retail", "telecom"):
        if f"_{d}_" in filename or f"_{d}-" in filename:
            return d
    return None


def reconciliation_counts(*, runs_total: int, covered: int, with_gold: int,
                          scored_vs_gold: int, scored_vs_db_match: int) -> dict:
    """Funnel counts: attempted runs -> covered by a non-abstain spec ->
    with a gold-contract verdict -> actually scored (vs gold / vs db_match)."""
    return {
        "runs_total_attempted": runs_total,
        "runs_covered_by_nonabstain_spec": covered,
        "runs_with_gold_verdict_among_covered": with_gold,
        "runs_scored_vs_gold_contract": scored_vs_gold,
        "runs_scored_vs_tau2_db_match": scored_vs_db_match,
    }


def evaluate_specs(results_dir: Path, domains: list[str], specs: dict[tuple[str, str], dict],
                   *, limit_runs: int | None = None) -> tuple[dict, Counter]:
    """Replay covered runs in the real tau2 envs and score verdicts.
    Runs whose spec abstains need no replay (verdict is abstain by construction).

    Per-run structural failures (task not in file, message validation,
    replay infra_error, snapshot/evaluation errors, unreadable result
    file) are recorded as infra rows in ``infra_error_records`` /
    ``infra_error_count`` instead of aborting the whole metrics run
    (review M5); successfully replayed runs score exactly as before."""
    from benchmark.tau2_contracts import (
        _db_snapshot,
        _environment_factory,
        _replay_agent_state_with_status,
    )

    gold_runs = _load_gold_runs()
    counters: Counter = Counter()
    per_domain: dict[str, dict] = {}
    infra_records_all: list[dict] = []
    for domain in domains:
        get_environment = _environment_factory(domain)
        from loguru import logger

        logger.remove()
        from pydantic import TypeAdapter

        from tau2.data_model.message import Message

        adapter = TypeAdapter(list[Message])
        gold_pred, db_pred, gold_db, db_gold = [], [], [], []
        seen_tasks: set[str] = set()
        dcount: Counter = Counter()
        infra_records: list[dict] = []

        def _infra(task_id, stage, reason, sim=None, model="unknown", detail=None):
            rec = {
                "domain": domain, "task_id": str(task_id), "model": model,
                "trial": sim.get("trial") if isinstance(sim, dict) else None,
                "code": "infra_error", "stage": stage,
                "error": reason, "reason": reason, "replay_detail": detail,
            }
            infra_records.append(rec)
            infra_records_all.append(rec)
            counters["infra_error"] += 1
            dcount["infra_error"] += 1
            return rec

        for path in sorted(results_dir.glob(f"*_{domain}_*.json")):
            if "_default_" not in path.name and "_base_" not in path.name:
                continue
            if domain == "telecom" and "telecom-workflow" in path.name:
                continue  # workflow variant; gold file covers telecom default/base only
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception as exc:  # unreadable file: infra row, not abort
                _infra("unknown", "file_load", f"{type(exc).__name__}: {exc}",
                       model=path.name)
                continue
            model = (((data.get("info") or {}).get("agent_info") or {}).get("llm")
                     or "unknown")
            tasks = {str(t["id"]): t for t in (data.get("tasks") or [])
                     if isinstance(t, dict) and "id" in t}
            for sim in data.get("simulations") or []:
                if limit_runs is not None and counters["runs_total"] >= limit_runs:
                    break
                counters["runs_total"] += 1
                dcount["runs_total"] += 1
                if not isinstance(sim, dict):
                    _infra("unknown", "simulation_shape",
                           f"simulation is not a dict: {type(sim).__name__}",
                           sim=sim, model=model)
                    continue
                task_id = str(sim.get("task_id", "unknown"))
                seen_tasks.add(task_id)
                spec = specs.get((domain, task_id))
                gold_rec = gold_runs.get((model, domain, task_id, sim.get("trial")))
                db_match = ((sim.get("reward_info") or {}).get("db_check") or {}).get("db_match")
                if spec is None or spec.get("abstain"):
                    counters["abstain"] += 1
                    dcount["abstain"] += 1
                    continue
                counters["covered"] += 1
                dcount["covered"] += 1
                _gold_usable = (
                    gold_rec is not None
                    and gold_rec.get("code") != "infra_error"
                    and gold_rec.get("contract_satisfied") is not None
                )
                if _gold_usable:
                    dcount["with_gold"] += 1
                task = tasks.get(task_id)
                if task is None:
                    _infra(task_id, "task_lookup",
                           f"task_id {task_id!r} not found in result file tasks",
                           sim=sim, model=model)
                    continue
                # init state is used ONLY to replay the agent's own trajectory;
                # it is never an input to synthesis.
                init = task.get("initial_state") or {}
                try:
                    messages = adapter.validate_python(sim.get("messages"))
                except Exception as exc:
                    _infra(task_id, "message_validation",
                           f"{type(exc).__name__}: {exc}", sim=sim, model=model)
                    continue
                try:
                    agent, replay_status = _replay_agent_state_with_status(
                        get_environment,
                        init.get("initialization_data"),
                        init.get("initialization_actions"),
                        messages,
                    )
                except Exception as exc:  # defensive: status API itself blew up
                    _infra(task_id, "agent_replay", f"{type(exc).__name__}: {exc}",
                           sim=sim, model=model)
                    continue
                if agent is None:
                    _infra(task_id, "agent_replay",
                           "replay infra_error: primary_error="
                           f"{replay_status.get('primary_error')!r} "
                           f"fallback_error={replay_status.get('fallback_error')!r}",
                           sim=sim, model=model, detail=replay_status)
                    continue
                try:
                    ok, _obs = evaluate_postconditions(
                        spec["postconditions"], _db_snapshot(agent))
                except Exception as exc:
                    _infra(task_id, "evaluate_postconditions",
                           f"{type(exc).__name__}: {exc}", sim=sim, model=model,
                           detail=replay_status)
                    continue
                if _gold_usable:
                    gold_pred.append(bool(gold_rec["contract_satisfied"]))
                    db_pred.append(bool(ok))
                if db_match is not None:
                    gold_db.append(bool(db_match))
                    db_gold.append(bool(ok))
            if limit_runs is not None and counters["runs_total"] >= limit_runs:
                break
        per_domain[domain] = {
            "tasks_seen": len(seen_tasks),
            "infra_error_count": dcount["infra_error"],
            "runs_infra_error": dcount["infra_error"],
            "infra_errors": infra_records,
            "infra_error_records": infra_records,
            "reconciliation": reconciliation_counts(
                runs_total=dcount["runs_total"], covered=dcount["covered"],
                with_gold=dcount["with_gold"], scored_vs_gold=len(gold_pred),
                scored_vs_db_match=len(gold_db)),
            "vs_gold_contract_verdict": confusion(gold_pred, db_pred) if gold_pred else None,
            "vs_tau2_db_match": {
                "n_checked": len(gold_db),
                "agree": sum(1 for a, b in zip(db_gold, gold_db) if a == b),
                "agreement": round(sum(1 for a, b in zip(db_gold, gold_db) if a == b) / len(gold_db), 4) if gold_db else None,
            },
        }
    # pooled gold-verdict confusion rebuilt from per-domain counts
    pooled = Counter()
    for d in per_domain.values():
        c = d["vs_gold_contract_verdict"]
        if c:
            pooled["tp"] += c["tp_success"]
            pooled["fp"] += c["fp_predicted_success_gold_fail"]
            pooled["fn"] += c["fn_predicted_fail_gold_success"]
            pooled["tn"] += c["tn_both_fail"]
    pooled_conf = confusion(
        [True] * pooled["tp"] + [False] * pooled["fp"] + [True] * pooled["fn"] + [False] * pooled["tn"],
        [True] * pooled["tp"] + [True] * pooled["fp"] + [False] * pooled["fn"] + [False] * pooled["tn"],
    )
    summary = {
        "reconciliation": reconciliation_counts(
            runs_total=counters["runs_total"], covered=counters["covered"],
            with_gold=sum(d["reconciliation"]["runs_with_gold_verdict_among_covered"]
                          for d in per_domain.values()),
            scored_vs_gold=pooled["tp"] + pooled["fp"] + pooled["fn"] + pooled["tn"],
            scored_vs_db_match=sum(d["vs_tau2_db_match"]["n_checked"] for d in per_domain.values())),
        "runs_total_attempted": counters["runs_total"],
        "runs_covered_by_nonabstain_spec": counters["covered"],
        "runs_abstained": counters["abstain"],
        "infra_error_count": counters["infra_error"],
        "runs_infra_error": counters["infra_error"],
        "infra_errors": infra_records_all,
        "infra_error_records": infra_records_all,
        "coverage": round(counters["covered"] / counters["runs_total"], 4) if counters["runs_total"] else None,
        "per_domain": per_domain,
        "pooled_vs_gold_contract_verdict": pooled_conf,
        "pooled_vs_tau2_db_match": {
            "n_checked": sum(d["vs_tau2_db_match"]["n_checked"] for d in per_domain.values()),
            "agree": sum(d["vs_tau2_db_match"]["agree"] for d in per_domain.values()),
        },
    }
    return summary, counters


def build_specs(results_dir: Path, domains: list[str], mode_specs: dict | None = None) -> tuple[dict, dict]:
    """Collect unique tasks from result files; synthesis sees only
    whitelisted instruction text + the file's agent-visible policy.

    Fail loud on task-set drift: every model file for a domain must carry
    exactly the same task ids as the first file. Previously only the first
    file was read (``break``) on the assumption that tasks are identical
    across model files; that assumption is now asserted instead of silently
    trusting whichever file sorts first."""
    specs: dict[tuple[str, str], dict] = {}
    policies: dict[str, str] = {}
    for domain in domains:
        reference_ids: set[str] | None = None
        reference_name: str | None = None
        for path in sorted(results_dir.glob(f"*_{domain}_*.json")):
            if "_default_" not in path.name and "_base_" not in path.name:
                continue
            if domain == "telecom" and "telecom-workflow" in path.name:
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
            task_ids = {str(t["id"]) for t in data["tasks"]}
            if reference_ids is None:
                reference_ids, reference_name = task_ids, path.name
                policies.setdefault(domain, data["info"]["environment_info"].get("policy", ""))
            elif task_ids != reference_ids:
                missing = sorted(reference_ids - task_ids)
                extra = sorted(task_ids - reference_ids)
                raise ValueError(
                    f"task-set mismatch for domain {domain!r}: {path.name} "
                    f"differs from {reference_name} "
                    f"({len(reference_ids)} tasks): "
                    f"missing={missing[:10]}{'...' if len(missing) > 10 else ''} "
                    f"extra={extra[:10]}{'...' if len(extra) > 10 else ''}; "
                    f"refusing to silently use only the first model file")
            for task in data["tasks"]:
                key = (domain, str(task["id"]))
                if key not in specs:
                    text = extract_instruction_text(task)
                    specs[key] = synthesize_heuristic(domain, text, policies[domain])
    return specs, policies


# ------------------------------------------------------------------ LLM mode --
LLM_MODEL_CANDIDATES = [
    "google/gemini-2.5-flash",
    "google/gemini-2.5-flash-lite",
    "openai/gpt-4o-mini",
    "deepseek/deepseek-chat",
]
LLM_BUDGET_USD = 4.50
LLM_MAX_TASKS = 60
LLM_MAX_TOKENS = 400
# OpenRouter provider display names keyed by model-id prefix. The prior run
# recorded no serving provider (its cache entries carry only the requested
# model + usage), so the pin is derived from the prefix instead (see module
# docstring); unknown prefixes fall back to the prefix itself.
PROVIDER_NAME_BY_MODEL_PREFIX = {
    "google": "Google",
    "openai": "OpenAI",
    "anthropic": "Anthropic",
    "deepseek": "DeepSeek",
    "meta": "Meta",
    "microsoft": "Microsoft",
    "mistralai": "Mistral",
    "cohere": "Cohere",
}


def _load_dotenv_key(name: str) -> str:
    if os.getenv(name):
        return os.environ[name]
    env_path = ROOT / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith(name + "="):
                return line.split("=", 1)[1].strip()
    return ""


def _openrouter_catalog() -> dict[str, dict]:
    req = urllib.request.Request("https://openrouter.ai/api/v1/models", headers={"User-Agent": "traceedge-gold-free"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode())
    return {m["id"]: m for m in data.get("data", [])}


def _normalize_llm_postcondition(expression: str, instruction_text: str) -> str | None:
    """Deterministic cleanup of LLM output: accept `path equals v`, `path = v`
    and `path exists` spellings, map `.#0.` indexing to `[0]`, and DROP any
    postcondition whose reservation/order id does not appear in the user
    instruction (hallucinated placeholder ids). Returns None to drop."""
    expr = expression.strip()
    expr = re.sub(r"\.#(\d+)\.", r"[\1].", expr)
    candidates = [expr]
    m = re.match(r"^([\w.\[\]#-]+)\s+(?:equals|=)\s+(.+)$", expr)
    if m:
        path, raw = m.group(1), m.group(2).strip()
        if not (raw.startswith('"') and raw.endswith('"')) and not re.fullmatch(r"-?\d+(\.\d+)?|true|false", raw):
            raw = _lit(raw)
        candidates.append(f"equals {path} == {raw}")
    m = re.match(r"^([\w.\[\]#-]+)\s+exists$", expr)
    if m:
        candidates.append(f"exists {m.group(1)}")
    for cand in candidates:
        try:
            _op, path, _val = parse_postcondition(cand)
        except ValueError:
            continue
        ids = re.findall(r"[A-Z][A-Z0-9]{5}|#W\d{7}", path)
        if any(i not in instruction_text for i in ids):
            return None  # hallucinated entity id: not in the allowed inputs
        return cand
    return None


def provider_pin_for_model(model: str, override: dict | None = None) -> dict:
    """OpenRouter provider routing pin for ``model``.

    ``order`` names the single allowed provider first and
    ``allow_fallbacks: false`` forbids silently falling through to any
    other provider, so a rerun cannot be served by a different provider
    than the one intended. The prior run recorded no provider (see module
    docstring), so the provider is derived from the model-id prefix."""
    if override is not None:
        return dict(override)
    prefix = model.split("/")[0] if "/" in model else model
    name = PROVIDER_NAME_BY_MODEL_PREFIX.get(prefix.lower(), prefix)
    return {"order": [name], "allow_fallbacks": False}


def build_llm_prompt(domain: str, instruction_text: str, policy_text: str) -> str:
    """The exact prompt sent to the LLM. Inputs are ONLY the whitelisted
    user instruction text and the agent-visible policy text."""
    return (
        "You write outcome contracts for a simulated service agent. From ONLY the user "
        "instruction and the agent policy below, list postconditions over the FINAL flattened "
        "database state that must hold if the request was correctly handled. Paths are dotted, "
        "e.g. reservations.<ID>.cabin or orders.<ID>.status where <ID> is copied EXACTLY from "
        "the instruction. Each postcondition MUST use exactly one of these forms (operator first):\n"
        '  exists reservations.<ID>.cabin\n'
        '  absent reservations.<ID>\n'
        '  equals reservations.<ID>.cabin == "business"\n'
        '  any_of orders.<ID>.status == "exchange requested" | "pending (items modifed)"\n'
        '  gte reservations.<ID>.total_baggages >= 2\n'
        "Do NOT write 'path equals value'. Do NOT invent entity ids, placeholder ids, flight "
        "numbers or values that are not in the instruction/policy. If the instruction plus "
        "policy do not determine any postcondition without looking up hidden database state, "
        "return an empty list. Reply with JSON only: "
        '{"postconditions": ["..."], "abstain_reasons": ["..."]}.\n\n'
        f"DOMAIN: {domain}\nUSER INSTRUCTION:\n{instruction_text[:4000]}\n\nPOLICY:\n{policy_text[:7000]}\n"
    )


def prompt_sha256(prompt: str) -> str:
    # Full-length SHA-256 (review B5/m8): a truncated 16-hex-char hash is
    # part of the cache/resume identity and adds a collision path on top.
    return __import__("hashlib").sha256(prompt.encode()).hexdigest()


def extract_served_model_provider(payload: dict) -> tuple[str | None, Any]:
    """Served model/provider from an OpenRouter chat-completion payload.
    ``payload["model"]`` is the served model id (may differ in detail from
    the requested id); a provider label is recorded when the payload
    carries one, at top level or on the first choice."""
    served_model = payload.get("model")
    provider = payload.get("provider")
    if provider is None:
        choices = payload.get("choices") or []
        if choices:
            provider = choices[0].get("provider")
    return served_model, provider


UNKNOWN_PRICING = "unknown_pricing"


def pricing_is_unknown(pricing: dict[str, float] | None) -> bool:
    """True when catalog pricing for the model is absent/incomplete, so a
    pre-call reserve computed from it would silently collapse to $0
    (review M2). A catalog entry explicitly pricing both legs at 0 (a
    free model) is *known* pricing; ``{}``/``None``/missing keys are not."""
    if not isinstance(pricing, dict) or not pricing:
        return True
    for leg in ("prompt", "completion"):
        if leg not in pricing or pricing.get(leg) is None:
            return True
        try:
            value = float(pricing[leg])
        except (TypeError, ValueError):
            return True
        if value < 0:
            return True
    return False


def unknown_pricing_stop_reason(model: str, budget_usd: float = LLM_BUDGET_USD) -> str:
    return (f"{BUDGET_EXCEEDED}: {UNKNOWN_PRICING} for model {model!r} "
            f"(no catalog pricing); refusing to call with a $0 pre-call "
            f"reserve against budget ${budget_usd:.6f}")


def precall_reserve_usd(prompt: str, max_tokens: int,
                        pricing: dict[str, float] | None) -> float:
    """Worst-case cost estimate BEFORE a call: estimated prompt tokens
    (~4 chars/token) at the prompt price plus the full ``max_tokens``
    completion allowance at the completion price. Prices are per-token
    USD from the OpenRouter catalog (see ``_openrouter_catalog``).

    Pure arithmetic: unknown pricing yields 0.0 here BY CONSTRUCTION of
    the missing prices, which is exactly why callers must not call with
    unknown pricing -- ``run_llm_synthesis`` refuses via
    ``pricing_is_unknown`` / ``unknown_pricing_stop_reason`` instead of
    letting a $0 reserve wave a call through (review M2)."""
    prices = pricing or {}
    est_prompt_tokens = max(1, -(-len(prompt) // 4))  # ceil(len/4)
    return (est_prompt_tokens * float(prices.get("prompt") or 0)
            + max_tokens * float(prices.get("completion") or 0))


def budget_stop_reason(spent_usd: float, reserve_usd: float,
                       budget_usd: float = LLM_BUDGET_USD) -> str | None:
    """Stop reason to stamp (and halt) when the pre-call reserve would push
    spend over budget; None when the next call is affordable."""
    if spent_usd + reserve_usd > budget_usd:
        return (f"{BUDGET_EXCEEDED}: pre-call reserve ${reserve_usd:.6f} + "
                f"spent ${spent_usd:.6f} exceeds budget ${budget_usd:.6f}")
    return None


def provider_pin_slug(provider_pin: Any = None, model: str | None = None) -> str:
    """Canonical slug for a provider pin: sorted-key JSON of the pin
    applied to ``model`` (derived when no explicit pin is given), or the
    string itself when a slug was already recorded. Legacy/absent pins
    (no model, no pin) slug to ``""`` so they never match a real run."""
    if isinstance(provider_pin, str):
        return provider_pin
    if provider_pin is not None:
        return json.dumps(dict(provider_pin), sort_keys=True, separators=(",", ":"))
    if model:
        return json.dumps(provider_pin_for_model(model), sort_keys=True,
                          separators=(",", ":"))
    return ""


def llm_model_pin_id(model: str | None = None, provider_pin: Any = None) -> str:
    """In-memory cache/spec identity slug: requested model + pin slug."""
    return f"{model or ''}|{provider_pin_slug(provider_pin, model)}"


# Backwards-friendly alias names for the pin slug.
pin_slug_for_model = provider_pin_slug
provider_pin_id = provider_pin_slug


def llm_cache_key(domain: str, task_id: str, prompt_hash: str,
                  model: str | None = None, provider_pin: Any = None,
                  **kwargs: Any) -> tuple[str, str, str, str, str]:
    """Cache/resume key (review B5): prompt hash alone silently reused a
    spec served by a different model/provider. The key now also carries
    the requested model and the provider-pin slug, so a rerun under a
    different model/pin is a miss, not a silent reuse. Extra keyword
    aliases (``pin_slug=``, ``provider_pin_slug=``, ``pin=``) are accepted."""
    if provider_pin is None:
        provider_pin = (kwargs.get("provider_pin_slug") or kwargs.get("pin_slug")
                        or kwargs.get("pin"))
    if model is None:
        model = kwargs.get("requested_model") or kwargs.get("model_id")
    return (domain, str(task_id), prompt_hash, model or "",
            provider_pin_slug(provider_pin, model))


def _cache_entry_identity(entry: dict) -> tuple[str, str]:
    """(requested model, pin slug) recorded on a cache entry / spec,
    checking entry, nested spec, and recorded request body in order."""
    spec = entry.get("spec") if isinstance(entry.get("spec"), dict) else {}
    body = (spec.get("request_body") if isinstance(spec.get("request_body"), dict)
            else {}) or (entry.get("request_body")
                         if isinstance(entry.get("request_body"), dict) else {})
    model = (entry.get("requested_model") or entry.get("model")
             or spec.get("requested_model") or spec.get("model")
             or body.get("model") or "")
    pin = next((v for v in (entry.get("provider_pin"), spec.get("provider_pin"),
                            body.get("provider")) if v is not None), None)
    if pin is None:
        pin = next((v for v in (entry.get("provider_pin_slug"),
                                spec.get("provider_pin_slug")) if v), None)
    return str(model), provider_pin_slug(pin, str(model) or None)


def _cache_entry_key(entry: dict) -> tuple[str, str, str, str, str]:
    model, slug = _cache_entry_identity(entry)
    return llm_cache_key(entry["domain"], entry["task_id"],
                         entry["prompt_sha256"], model, slug)


def _cache_entry_cost(entry: dict) -> float:
    spec = entry.get("spec") if isinstance(entry.get("spec"), dict) else {}
    snap = spec.get("pricing_snapshot") if isinstance(
        spec.get("pricing_snapshot"), dict) else {}
    for candidate in (entry.get("cost_usd"), snap.get("cost_usd"),
                      (spec.get("usage") or {}).get("cost") if isinstance(spec.get("usage"), dict) else None,
                      (entry.get("usage") or {}).get("cost") if isinstance(entry.get("usage"), dict) else None):
        if candidate is not None:
            try:
                return float(candidate)
            except (TypeError, ValueError):
                return 0.0
    return 0.0


def _load_llm_cache_detailed(path: Path) -> tuple[dict, int]:
    """Load JSONL cache keyed by the full model+pin key; corrupt or
    malformed lines are skipped and counted instead of aborting the run."""
    cache: dict[tuple[str, str, str, str, str], dict] = {}
    skipped_corrupt = 0
    if not path.exists():
        return cache, skipped_corrupt
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
            if not isinstance(entry, dict) or not all(
                    k in entry for k in ("domain", "task_id", "prompt_sha256")):
                raise ValueError("cache entry missing domain/task_id/prompt_sha256")
            cache[_cache_entry_key(entry)] = entry
        except Exception:
            skipped_corrupt += 1
            continue
    return cache, skipped_corrupt


def load_llm_cache(path: Path, model: str | None = None,
                   provider_pin: Any = None) -> dict[tuple[str, str, str, str, str], dict]:
    """Load the per-task JSONL cache keyed by
    (domain, task_id, prompt_sha256, model, provider-pin slug).

    Without ``model``/``provider_pin`` every entry is returned under its
    own recorded identity. When an expected model/pin is given, foreign
    entries (different model/pin, including legacy entries with no
    recorded identity) are excluded -- never silently reused for a run
    they were not produced under (review B5). Corrupt lines are skipped."""
    cache, _skipped = _load_llm_cache_detailed(path)
    if model is None and provider_pin is None:
        return cache
    want = llm_cache_key("", "", "", model, provider_pin)[3:]
    return {k: v for k, v in cache.items() if k[3:] == want}


def append_llm_cache(path: Path, entry: dict) -> None:
    """Append one LLM result to the JSONL cache and flush immediately, so a
    crash/interruption after any call loses at most the in-flight call."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, default=str) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def synthesize_llm(domain: str, instruction_text: str, policy_text: str, *, api_key: str, model: str,
                   pricing: dict[str, float] | None = None, provider_pin: dict | None = None,
                   max_tokens: int = LLM_MAX_TOKENS) -> tuple[dict, dict]:
    prompt = build_llm_prompt(domain, instruction_text, policy_text)
    pin = provider_pin_for_model(model, provider_pin)
    # Full request body (the API key travels only in the Authorization
    # header, never in this dict) -- recorded verbatim in spec/cache.
    request_body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0,
        "max_tokens": max_tokens,
        "response_format": {"type": "json_object"},
        "provider": pin,
    }
    body = json.dumps(request_body).encode()
    req = urllib.request.Request(
        "https://openrouter.ai/api/v1/chat/completions",
        data=body,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        payload = json.loads(resp.read().decode())
    usage = payload.get("usage") or {}
    cost = usage.get("cost")
    if cost is None and pricing:
        cost = (usage.get("prompt_tokens", 0) * pricing.get("prompt", 0)
                + usage.get("completion_tokens", 0) * pricing.get("completion", 0))
    content = payload["choices"][0]["message"]["content"]
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError:
        parsed, _end = json.JSONDecoder().raw_decode(content[content.index("{") :])
    raw_post = [str(x) for x in (parsed.get("postconditions") or [])][:6]
    post = []
    for expr in raw_post:
        norm = _normalize_llm_postcondition(expr, instruction_text)
        if norm is not None:
            post.append(norm)
    served_model, served_provider = extract_served_model_provider(payload)
    cost_usd = float(cost or 0.0)
    pricing_snapshot = {
        "requested_model": model,
        "served_model": served_model,
        "provider": served_provider,
        "provider_pin": pin,
        "pricing_per_token_usd": pricing or {},
        "cost_usd": cost_usd,
        "currency": "USD",
    }
    spec = {
        "domain": domain, "source": "llm", "model": model,
        "requested_model": model, "served_model": served_model,
        "provider_pin_slug": provider_pin_slug(pin, model),
        "model_provider_pin_id": llm_model_pin_id(model, pin),
        "provider": served_provider, "provider_pin": pin,
        "request_body": request_body, "pricing_snapshot": pricing_snapshot,
        "instruction_sha256": __import__("hashlib").sha256(instruction_text.encode()).hexdigest(),
        "prompt_sha256": prompt_sha256(prompt),
        "entities": {},
        "intents": [],
        "postconditions": post,
        "abstain": not post,
        "abstain_reasons": [str(x) for x in (parsed.get("abstain_reasons") or [])],
        "raw_response": content[:2000],
        "usage": usage,
    }
    return spec, {"model": model, "requested_model": model, "served_model": served_model,
                 "provider_pin_slug": provider_pin_slug(pin, model),
                 "model_provider_pin_id": llm_model_pin_id(model, pin),
                 "provider": served_provider, "provider_pin": pin,
                 "request_body": request_body, "pricing_snapshot": pricing_snapshot,
                 "prompt_sha256": spec["prompt_sha256"],
                 "cost_usd": cost_usd, "usage": usage}


def run_llm_synthesis(picked: list[tuple[str, str]], texts: dict[tuple[str, str], str],
                      policies: dict[str, str], *, api_key: str, model: str,
                      pricing: dict[str, float] | None = None,
                      cache_path: Path | None = None,
                      budget_usd: float = LLM_BUDGET_USD,
                      provider_pin: dict | None = None,
                      synthesize_fn=None) -> tuple[dict, list[dict], dict, dict]:
    """Run LLM synthesis for ``picked`` tasks with resume + budget guard.

    Per task, in order: (1) skip if (domain, task_id, prompt_sha256,
    model, provider-pin slug) is already in the JSONL cache (resume --
    no API call; entries cached under a different model/pin are foreign
    and are counted/stamped in meta, never reused -- review B5);
    (2) refuse to call when catalog pricing is unknown rather than
    reserving $0 (``BUDGET_EXCEEDED``/``unknown_pricing``, review M2),
    otherwise check the pre-call reserve (estimated prompt tokens +
    ``LLM_MAX_TOKENS`` at catalog prices) against the remaining budget
    and stop with a ``BUDGET_EXCEEDED`` reason *before* calling;
    (3) call, then append the result to the cache JSONL immediately
    (flush+fsync) before moving on. A per-task exception (prompt/cost
    lookup, synthesize call, spec handling, cache append) is recorded
    in ``failures`` and the run continues with the next task instead of
    aborting. Returns (llm_specs, cache_entries_written_this_run, meta,
    failures)."""
    fn = synthesize_fn or synthesize_llm
    pin = provider_pin_for_model(model, provider_pin)
    pin_slug = provider_pin_slug(pin, model)
    identity = llm_model_pin_id(model, pin)
    cache, cache_corrupt_skipped = (
        _load_llm_cache_detailed(cache_path) if cache_path is not None else ({}, 0))
    # Bare (domain, task, prompt) -> identity bucket, to count foreign hits.
    foreign_by_bare: dict[tuple[str, str, str], list[tuple[str, str]]] = {}
    for (_d, _t, _p, _m, _s), _entry in cache.items():
        foreign_by_bare.setdefault((_d, _t, _p), []).append((_m, _s))
    llm_specs: dict[tuple[str, str], dict] = {}
    entries: list[dict] = []
    failures: dict[str, str] = {}
    total_cost, resumed, resumed_cost = 0.0, 0, 0.0
    foreign_skipped = 0
    foreign_keys: list[str] = []
    stopped = None
    unknown_pricing = pricing_is_unknown(pricing)
    seen_picked: set[tuple[str, str]] = set()
    for key in picked:
        if key in seen_picked:  # duplicate picked keys must not double-call
            continue
        seen_picked.add(key)
        domain, task_id = key
        try:
            prompt = build_llm_prompt(domain, texts[key], policies[domain])
            psha = prompt_sha256(prompt)
            ckey = llm_cache_key(domain, task_id, psha, model, pin)
            cached = cache.get(ckey)
            if cached is not None and isinstance(cached.get("spec"), dict):
                llm_specs[key] = cached["spec"]
                resumed += 1
                resumed_cost += _cache_entry_cost(cached)
                total_cost += _cache_entry_cost(cached)
                continue
            # Foreign entries: same bare key, different model/pin identity.
            for _m, _s in foreign_by_bare.get((domain, str(task_id), psha), []):
                if (_m, _s) != (model or "", pin_slug):
                    foreign_skipped += 1
                    foreign_keys.append(f"{domain}:{task_id}:{_m}|{_s}")
            if unknown_pricing:
                stopped = unknown_pricing_stop_reason(model, budget_usd)
                break
            reserve = precall_reserve_usd(prompt, LLM_MAX_TOKENS, pricing)
            stop = budget_stop_reason(total_cost, reserve, budget_usd)
            if stop is not None:
                stopped = stop
                break
            try:
                spec, meta = fn(domain, texts[key], policies[domain], api_key=api_key,
                                model=model, pricing=pricing, provider_pin=provider_pin)
            except Exception as exc:  # API failure: skip task, ship heuristic for it
                failures[f"{domain}:{task_id}"] = f"{type(exc).__name__}: {exc}"
                continue
            if not isinstance(spec, dict) or not isinstance(meta, dict):
                failures[f"{domain}:{task_id}"] = (
                    f"TypeError: synthesize_fn returned non-dict spec/meta "
                    f"({type(spec).__name__}/{type(meta).__name__})")
                continue
            total_cost += float(meta.get("cost_usd") or 0.0)
            # Stamp in-memory spec identity with the model+pin actually run.
            spec["model"] = model
            spec["requested_model"] = model
            spec["provider_pin"] = pin
            spec["provider_pin_slug"] = pin_slug
            spec["model_provider_pin_id"] = identity
            spec["llm_cache_key"] = list(ckey)
            spec.setdefault("pricing_snapshot", meta.get("pricing_snapshot") or {
                "requested_model": model,
                "served_model": meta.get("served_model") or spec.get("served_model"),
                "provider": meta.get("provider") or spec.get("provider"),
                "provider_pin": meta.get("provider_pin") or spec.get("provider_pin"),
                "pricing_per_token_usd": pricing or {},
                "cost_usd": float(meta.get("cost_usd") or 0.0),
                "currency": "USD",
            })
            if isinstance(spec.get("pricing_snapshot"), dict):
                _snap = spec["pricing_snapshot"]
                _snap["requested_model"] = model
                _snap["provider_pin"] = pin
                _snap["provider_pin_slug"] = pin_slug
                _snap["model_provider_pin_id"] = identity
            llm_specs[key] = spec
            entry = {
                "domain": domain, "task_id": task_id, "prompt_sha256": psha,
                "model": model, "requested_model": model,
                "provider_pin_slug": pin_slug,
                "model_provider_pin_id": identity,
                "cache_key": list(ckey),
                "served_model": spec.get("served_model") or meta.get("served_model"),
                "provider": spec.get("provider") or meta.get("provider"),
                "provider_pin": spec.get("provider_pin") or meta.get("provider_pin"),
                "request_body": spec.get("request_body") or meta.get("request_body"),
                "pricing_snapshot": spec["pricing_snapshot"],
                "response": spec.get("raw_response"), "usage": spec.get("usage"),
                "spec": spec,
            }
            entries.append(entry)
            if cache_path is not None:
                try:
                    append_llm_cache(cache_path, entry)  # incremental flush per task
                except Exception as exc:
                    failures[f"{domain}:{task_id}"] = (
                        f"cache_append {type(exc).__name__}: {exc}")
                cache[ckey] = entry
            time.sleep(0.2)
        except Exception as exc:  # per-task infra failure: record, don't abort run
            failures[f"{domain}:{task_id}"] = f"{type(exc).__name__}: {exc}"
            continue
    meta_out: dict[str, Any] = {
        "estimated_cost_usd": round(total_cost, 4),
        "new_call_cost_usd": round(total_cost - resumed_cost, 4),
        "resumed_cost_usd": round(resumed_cost, 4),
        "resumed_from_cache": resumed,
        "tasks_resumed_or_succeeded": resumed + len(entries),
        "cache_skipped_foreign_entries": foreign_skipped,
        "skipped_foreign_cache_entries": foreign_skipped,
        "cache_skipped_foreign_entry_keys": foreign_keys,
        "cache_corrupt_lines_skipped": cache_corrupt_skipped,
        "model": model,
        "provider_pin": pin,
        "provider_pin_slug": pin_slug,
        "model_provider_pin_id": identity,
        "unknown_pricing": unknown_pricing,
    }
    if stopped is not None:
        meta_out["stopped"] = stopped
        meta_out["stop_reason"] = stopped
    if cache_path is not None:
        meta_out["cache_path"] = str(cache_path)
    return llm_specs, entries, meta_out, failures


# ---------------------------------------------------------------------- main --
def _merge_json(path: Path, update: dict) -> dict:
    existing = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    existing.update(update)
    path.write_text(json.dumps(existing, indent=2, default=str), encoding="utf-8")
    return existing


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mode", choices=["heuristic", "llm"], default="heuristic")
    parser.add_argument("--results", type=Path, default=DEFAULT_TAU2_RESULTS)
    parser.add_argument("--domains", nargs="+", default=["airline", "retail"],
                        help="default airline+retail = the 2,624-run gold-verdict set")
    parser.add_argument("--limit-runs", type=int, default=None, help="smoke-test cap on runs processed")
    parser.add_argument("--max-tasks", type=int, default=LLM_MAX_TASKS, help="llm mode hard cap (<=60)")
    parser.add_argument("--model", default=None, help="llm mode OpenRouter model id (default: cheapest candidate in catalog)")
    parser.add_argument("--llm-cache", type=Path, default=LLM_CACHE_JSONL,
                        help="per-task LLM cache JSONL (appended per call; resume skips cached tasks)")
    args = parser.parse_args()

    specs, policies = build_specs(args.results, args.domains)
    llm_meta: dict[str, Any] = {}
    llm_cache: list[dict] = []

    if args.mode == "llm":
        api_key = _load_dotenv_key("OPENROUTER_API_KEY")
        if not api_key:
            print("OPENROUTER_API_KEY not set; LLM mode untested. Heuristic results unchanged.")
            return 2
        cap = min(args.max_tasks, LLM_MAX_TASKS)
        keys = sorted(specs.keys())
        # deterministic stratified pick: round-robin across domains, sorted task ids
        picked, by_domain = [], {}
        for k in keys:
            by_domain.setdefault(k[0], []).append(k)
        idx = 0
        while len(picked) < cap and any(by_domain.values()):
            for dom in sorted(by_domain):
                if by_domain[dom] and len(picked) < cap:
                    picked.append(by_domain[dom].pop(0))
            idx += 1
        catalog = _openrouter_catalog()
        model = args.model or next((m for m in LLM_MODEL_CANDIDATES if m in catalog), None)
        if model is None:
            print("No candidate cheap model in OpenRouter catalog; LLM mode untested.")
            return 2
        # Unknown unless the catalog entry carries both price legs:
        # pricing=None makes run_llm_synthesis refuse (unknown_pricing)
        # instead of reserving $0 for an uncatalogued --model (review M2).
        pricing = None
        if model in catalog:
            raw = catalog[model].get("pricing") or {}
            if raw.get("prompt") is not None and raw.get("completion") is not None:
                pricing = {"prompt": float(raw["prompt"]), "completion": float(raw["completion"])}
        # reload instruction texts cheaply (first file per domain; build_specs
        # has just asserted the task sets are identical across model files):
        texts = {}
        for domain in args.domains:
            for path in sorted(args.results.glob(f"*_{domain}_*.json")):
                if "_default_" not in path.name and "_base_" not in path.name:
                    continue
                if domain == "telecom" and "telecom-workflow" in path.name:
                    continue
                data = json.loads(path.read_text(encoding="utf-8"))
                for t in data["tasks"]:
                    texts[(domain, str(t["id"]))] = extract_instruction_text(t)
                break
        # Pre-call budget reserve + per-task incremental cache flush + resume
        # (see run_llm_synthesis); a BUDGET_EXCEEDED stop is stamped in meta.
        llm_specs, llm_cache, run_meta, failures = run_llm_synthesis(
            picked, texts, policies, api_key=api_key, model=model, pricing=pricing,
            cache_path=args.llm_cache)
        llm_meta = {"model": model, "requested_model": model,
                    "provider_pin": provider_pin_for_model(model),
                    "pricing_snapshot": {"requested_model": model,
                                         "pricing_per_token_usd": pricing or {},
                                         "currency": "USD"},
                    "tasks_attempted": len(picked), "tasks_succeeded": len(llm_specs),
                    "failures": failures,
                    "budget_cap_usd": LLM_BUDGET_USD, "max_tasks_cap": LLM_MAX_TASKS,
                    **run_meta}
        if not llm_specs:
            print(f"LLM mode failed for all tasks ({len(failures)} failures); shipped heuristic results unchanged.")
            _merge_json(METRICS_OUT, {"llm": {**llm_meta, "status": "failed_all_tasks_untested"}})
            return 2
        eval_specs = dict(specs)
        eval_specs.update(llm_specs)
        picked_set = set(picked)
        eval_specs = {k: v for k, v in eval_specs.items() if k in picked_set}
        summary, _counters = evaluate_specs(args.results, args.domains, eval_specs, limit_runs=args.limit_runs)
        llm_meta["status"] = "ran"
        llm_meta["evaluation"] = summary
        _merge_json(METRICS_OUT, {"llm": llm_meta})
        sample = [{"domain": d, "task_id": t, **llm_specs[(d, t)]} for (d, t) in sorted(llm_specs)[:10]]
        _merge_json(SPECS_OUT, {"llm_specs_sample": sample, "llm_cache": llm_cache,
                                "llm_tasks": len(llm_specs)})
        print(json.dumps({"llm": {k: v for k, v in llm_meta.items() if k != "evaluation"},
                          "pooled": summary["pooled_vs_gold_contract_verdict"]}, indent=2, default=str))
        return 0

    summary, counters = evaluate_specs(args.results, args.domains, specs, limit_runs=args.limit_runs)
    task_counts = Counter(d for (d, _t) in specs)
    covered_tasks = sum(1 for s in specs.values() if not s["abstain"])
    metrics = {
        "source": "sierra-research/tau2-bench (MIT); gold verdicts from benchmark/results/tau2_contracts_runs.jsonl",
        "mode": "heuristic",
        "forbidden_inputs_excluded_from_synthesis": FORBIDDEN_INPUTS,
        "domains": args.domains,
        "tasks_total": len(specs),
        "tasks_by_domain": dict(task_counts),
        "tasks_covered": covered_tasks,
        "task_coverage": round(covered_tasks / len(specs), 4) if specs else None,
        "evaluation": summary,
    }
    _merge_json(METRICS_OUT, {"heuristic": metrics})
    sample = [{"domain": d, "task_id": t, **s} for (d, t), s in sorted(specs.items())[:12]]
    _merge_json(SPECS_OUT, {
        "mode": "heuristic",
        "forbidden_inputs_excluded_from_synthesis": FORBIDDEN_INPUTS,
        "allowed_inputs": ["user_scenario.instructions.{reason_for_call,known_info}", "agent-visible domain policy text"],
        "excluded_instruction_fields": ["task_instructions (user-simulator meta-directives, not the request)"],
        "counts": {"tasks_total": len(specs), "tasks_by_domain": dict(task_counts),
                   "tasks_covered": covered_tasks, "tasks_abstained": len(specs) - covered_tasks,
                   "runs": summary["runs_total_attempted"], "runs_covered": summary["runs_covered_by_nonabstain_spec"]},
        "sample": sample,
    })
    print(json.dumps({"heuristic": {"tasks": len(specs), "covered": covered_tasks,
                                    "runs": summary["runs_total_attempted"],
                                    "runs_covered": summary["runs_covered_by_nonabstain_spec"],
                                    "pooled_vs_gold": summary["pooled_vs_gold_contract_verdict"],
                                    "per_domain": {d: v["vs_gold_contract_verdict"] for d, v in summary["per_domain"].items()}}},
                     indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
