import copy

import pytest

from benchmark.gold_free_contracts import (
    _normalize_llm_postcondition,
    evaluate_postconditions,
    extract_instruction_text,
    parse_postcondition,
    synthesize_heuristic,
)
from traceedge.contracts import Contract

AIRLINE_POLICY = (
    "flight can be cancelled if: booking was made within the last 24 hrs; "
    "flight is cancelled by airline; it is a business flight; user has travel "
    "insurance and the reason is covered (health or weather reasons). "
    "The user cannot add insurance after initial booking. Current time 2024-05-15."
)
RETAIL_POLICY = (
    "status can be 'pending', 'processed', 'delivered', or 'cancelled'. "
    "An order can only be cancelled if pending; after confirmation status "
    "changed to 'cancelled'. Return: status changed to 'return requested'. "
    "Exchange: status changed to 'exchange requested'. Modify items: status "
    "changed to 'pending (items modifed)'."
)


def test_airline_cancel_within_24h_absent():
    text = "You want to cancel reservation EHGLP3. You booked it this morning, within 24 hours."
    spec = synthesize_heuristic("airline", text, AIRLINE_POLICY)
    assert not spec["abstain"]
    assert "absent reservations.EHGLP3" in spec["postconditions"]


def test_airline_cancel_over_24h_expects_reservation_to_remain():
    text = "You want to cancel reservation EHGLP3. It may be more than 24 hours after booking."
    spec = synthesize_heuristic("airline", text, AIRLINE_POLICY)
    assert "exists reservations.EHGLP3.reservation_id" in spec["postconditions"]


def test_airline_cancel_undecidable_abstains():
    # eligibility depends on hidden booking age/cabin/insurance -> no guessing
    text = "You want to cancel reservation EHGLP3 because plans changed."
    spec = synthesize_heuristic("airline", text, AIRLINE_POLICY)
    assert spec["abstain"] and spec["postconditions"] == []


def test_airline_cabin_and_baggage():
    text = "In reservation YAX4DR, change your class for all passengers to business. Add 2 checked bags."
    spec = synthesize_heuristic("airline", text, AIRLINE_POLICY)
    assert 'equals reservations.YAX4DR.cabin == "business"' in spec["postconditions"]
    assert "gte reservations.YAX4DR.total_baggages >= 2" in spec["postconditions"]
    # airline paths are also valid Contract DSL expressions
    contract = Contract(name="t", postconditions=spec["postconditions"])
    result = contract.evaluate({"reservations": {"YAX4DR": {"cabin": "business", "total_baggages": 3}}})
    assert result.ok


def test_airline_multi_reservation_clause_scoping():
    # cancel two + upgrade a third: cabin applies to the third id only, and
    # "business" in the upgrade clause must not make the cancels "covered".
    text = ("You want to cancel two of your upcoming reservations (IFOYYZ and NQNU5R) "
            "and upgrade a third (M20IZO) to business class. You booked them this morning.")
    spec = synthesize_heuristic("airline", text, AIRLINE_POLICY)
    assert "absent reservations.IFOYYZ" in spec["postconditions"]
    assert "absent reservations.NQNU5R" in spec["postconditions"]
    assert 'equals reservations.M20IZO.cabin == "business"' in spec["postconditions"]
    assert "absent reservations.M20IZO" not in spec["postconditions"]


def test_retail_exchange_status():
    text = "You received your order #W2378156 and wish to exchange the keyboard for clicky switches."
    spec = synthesize_heuristic("retail", text, RETAIL_POLICY)
    assert any(p.startswith("any_of orders.#W2378156.status") and "exchange requested" in p
               for p in spec["postconditions"])


def test_retail_no_order_id_abstains():
    text = "You want to exchange the water bottle and the desk lamp."
    spec = synthesize_heuristic("retail", text, RETAIL_POLICY)
    assert spec["abstain"]


def test_synthesis_ignores_gold_fields():
    task = {
        "user_scenario": {"instructions": {
            "reason_for_call": "You want to cancel reservation EHGLP3. You booked it this morning.",
            "known_info": "You are Emma Kim.", "task_instructions": None}},
        "evaluation_criteria": {"actions": [{"name": "cancel_reservation", "arguments": {"reservation_id": "ZZZZZZ"}}]},
        "initial_state": {"initialization_actions": [{"func_name": "book_flight", "arguments": {"x": 1}}]},
    }
    before = synthesize_heuristic("airline", extract_instruction_text(task), AIRLINE_POLICY)
    mutated = copy.deepcopy(task)
    mutated["evaluation_criteria"]["actions"][0]["arguments"]["reservation_id"] = "AAAAAA"
    mutated["initial_state"]["initialization_actions"][0]["arguments"]["x"] = 999
    after = synthesize_heuristic("airline", extract_instruction_text(mutated), AIRLINE_POLICY)
    assert before == after
    assert "ZZZZZZ" not in str(before) and "AAAAAA" not in str(after)


def test_extract_instruction_text_whitelist():
    task = {"user_scenario": {"instructions": {"reason_for_call": "R", "known_info": "K",
                                                "task_instructions": "T", "domain": "airline"}},
            "evaluation_criteria": {"actions": []}}
    text = extract_instruction_text(task)
    assert "R" in text and "K" in text
    assert "T" not in text  # task_instructions are simulator meta-directives, excluded


def test_evaluate_postconditions_over_flat_state():
    flat = {"reservations.EHGLP3.cabin": "business", "reservations.EHGLP3.total_baggages": 2}
    ok, obs = evaluate_postconditions(
        ['equals reservations.EHGLP3.cabin == "business"', "absent reservations.NOPE99",
         "gte reservations.EHGLP3.total_baggages >= 2"], flat)
    assert ok and all(o["passed"] for o in obs)
    ok2, _ = evaluate_postconditions(["absent reservations.EHGLP3"], flat)
    assert not ok2


def test_llm_normalization_and_hallucinated_id_filter():
    text = "For order #W4316152, you want to exchange the tea kettle."
    assert _normalize_llm_postcondition('orders.#W4316152.status equals "exchange requested"', text) \
        == 'equals orders.#W4316152.status == "exchange requested"'
    assert _normalize_llm_postcondition("orders.#W4316152.status exists", text) \
        == "exists orders.#W4316152.status"
    # placeholder id not in the instruction -> dropped
    assert _normalize_llm_postcondition('orders.#W1234567.status equals "cancelled"', text) is None


def test_parse_rejects_unsafe_operator():
    # REVIEW_tests H5: the old version silently passed the pipe case.
    # Policy here: a single-value operator takes exactly one literal, so
    # a trailing `| evil` outside quotes is malformed/injection-shaped
    # and must be rejected (this parser guards LLM-emitted strings).
    with pytest.raises(ValueError):
        parse_postcondition("exec reservations.X")
    with pytest.raises(ValueError):
        parse_postcondition('equals reservations.X == "a" | evil')
    # A pipe *inside* a quoted literal is ordinary string data, not an
    # operator, and stays valid for equals / as an any_of alternative.
    assert parse_postcondition('equals reservations.X == "a|b"') == \
        ("equals", "reservations.X", "a|b")
    assert parse_postcondition('any_of reservations.X == "a|b" | "c"') == \
        ("any_of", "reservations.X", ("a|b", "c"))
