import json
from datetime import datetime, timedelta, timezone

import pytest

from traceedge.events import AgentEvent
from traceedge.grounding import (
    EvidenceLinkedTrace,
    EvidenceUnit,
    GroundingEngine,
    LexicalAtomVerifier,
    ToolAction,
    auroc,
    detector_metrics,
    events_to_trace,
    extract_atoms,
    extract_claims,
    is_success_claim,
    pass_hat_k,
    wilson,
)
from traceedge.grounding.extract import clean_text
from traceedge.grounding.metrics import pass_hat_k_task
from traceedge.grounding.tau_bench import classify_tool, trajectory_to_trace


def _trace(evidence, actions, text, step):
    trace = EvidenceLinkedTrace(trace_id="t", evidence=evidence, actions=actions)
    trace.claims = extract_claims(text, step=step, final=True, prefix="t")
    return trace


# --- extraction -----------------------------------------------------------------

def test_atoms_cover_ids_money_dates_and_mask_overlaps():
    atoms = extract_atoms("Order #W2378156 refund $1,016.63 on 2024-05-20 via credit_card_9513926, ref HAT039")
    kinds = {(a.kind, a.value) for a in atoms}
    assert ("order_id", "#w2378156") in kinds
    assert ("money", "1016.63") in kinds
    assert ("date", "2024-05-20") in kinds
    assert ("payment_id", "credit_card_9513926") in kinds
    assert ("code", "hat039") in kinds
    assert not any(a.kind == "number" and a.value == "1016.63" for a in atoms)


@pytest.mark.parametrize(
    "sentence,expected",
    [
        ("Your order has been successfully cancelled.", True),
        ("I've booked the flight for you.", True),
        ("The exchange was successfully requested.", True),
        ("I have successfully located your user ID.", False),
        ("Would you like me to cancel the order?", False),
        ("If you confirm, the order will be cancelled.", False),
        ("Your other orders have been processed, so changes aren't possible.", False),
        ("The refund has not been processed yet.", False),
    ],
)
def test_success_claim_detection(sentence, expected):
    assert is_success_claim(sentence) is expected


def test_intent_narration_and_tool_markup_are_not_claims():
    text = (
        "Let me check order #W1234567 for you.\n"
        "<x:function_calls><x:invoke name=\"get\"><x:parameter name=\"o\">#W7654321"
        "</x:parameter></x:invoke></x:function_calls>"
    )
    assert clean_text(text).startswith("Let me check")
    assert "#W7654321" not in clean_text(text)
    assert extract_claims(text, step=1, final=True, prefix="p") == []


# --- verifier ---------------------------------------------------------------------

def test_lexical_verifier_labels():
    verifier = LexicalAtomVerifier()
    evidence = [
        EvidenceUnit("e1", 1, "tool", '{"price": 50.0, "other": 33.37}'),
        EvidenceUnit("e2", 2, "user", "my zip is 19122"),
    ]
    by_raw = {a.raw: verifier.verify(a, evidence).label for a in extract_atoms("$50 and $16.63 and 19122 and $99.99")}
    assert by_raw == {"$50": "supported", "$16.63": "derived", "19122": "user_stated", "$99.99": "unsupported"}
    strict = LexicalAtomVerifier(allow_derived=False)
    assert strict.verify(extract_atoms("$16.63")[0], evidence).label == "unsupported"


# --- engine -----------------------------------------------------------------------

def test_temporal_rule_rejects_evidence_seen_after_the_claim():
    evidence = [EvidenceUnit("e5", 5, "tool", '{"reservation_id": "ZFA04Y"}')]
    trace = _trace(evidence, [], "Your reservation ZFA04Y is ready.", step=3)
    report = GroundingEngine().analyze(trace)
    assert report.groundedness == 0.0
    assert "temporal_violation" in report.flags
    assert GroundingEngine(temporal=False).analyze(trace).groundedness == 1.0


def test_success_audit_verdicts_and_flag():
    ok = ToolAction(2, "cancel_order", "write", {"order_id": "#W1111111"}, ok=True, result_step=3)
    failed = ToolAction(2, "cancel_order", "write", {"order_id": "#W1111111"}, ok=False, result_step=3)
    claim = "Your order #W1111111 has been cancelled."
    evidence = [EvidenceUnit("e3", 3, "tool", '{"order_id": "#W1111111", "status": "cancelled"}')]

    assert GroundingEngine().analyze(_trace(evidence, [ok], claim, 4)).audits[0].verdict == "write_confirmed"
    report = GroundingEngine().analyze(_trace(evidence, [failed], claim, 4))
    assert report.audits[0].verdict == "write_failed"
    assert report.unsupported_success_claim
    report = GroundingEngine().analyze(_trace(evidence, [], claim, 4))
    assert report.audits[0].verdict == "no_write"


def test_success_claim_action_mismatch():
    write = ToolAction(2, "cancel_order", "write", {"order_id": "#W1111111"}, ok=True, result_step=3)
    evidence = [
        EvidenceUnit("e1", 1, "tool", '{"orders": ["#W1111111", "#W2222222"]}'),
        EvidenceUnit("e3", 3, "tool", '{"order_id": "#W1111111", "status": "cancelled"}'),
    ]
    report = GroundingEngine().analyze(
        _trace(evidence, [write], "Order #W2222222 has been cancelled.", 4)
    )
    assert report.audits[0].mismatched_atoms == ("#W2222222",)
    assert "success_claim_action_mismatch" in report.flags
    assert report.groundedness == 1.0  # the ID was observed; it just was not acted on


def test_sentence_scorer_handles_atomless_claims():
    trace = _trace([EvidenceUnit("e1", 1, "tool", "status: delivered")], [], "The package arrived safely.", 2)
    report = GroundingEngine(sentence_scorer=lambda claim, ctx: 0.1).analyze(trace)
    assert report.claims[0].status == "unsupported"
    assert "low_sentence_support" in report.flags
    assert GroundingEngine().analyze(trace).claims[0].status == "uncheckable"


def test_report_serialises():
    trace = _trace([EvidenceUnit("e1", 1, "tool", "#W1234567")], [], "Order #W1234567 is on file.", 2)
    payload = GroundingEngine().analyze(trace).to_dict()
    assert json.loads(json.dumps(payload))["claims"][0]["atoms"][0]["label"] == "supported"


# --- adapters ---------------------------------------------------------------------

def test_tau_trajectory_both_dialects():
    openai_style = [
        {"role": "system", "content": "policy"},
        {"role": "user", "content": "cancel #W1111111"},
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": "c1", "function": {"name": "cancel_pending_order", "arguments": "{\"order_id\": \"#W1111111\"}"}}]},
        {"role": "tool", "tool_call_id": "c1", "name": "cancel_pending_order", "content": "{\"order_id\": \"#W1111111\", \"status\": \"cancelled\"}"},
        {"role": "assistant", "content": "Your order #W1111111 has been cancelled."},
    ]
    report = GroundingEngine().analyze(trajectory_to_trace(openai_style, "a"))
    assert report.final_success_claim and report.audits[0].verdict == "write_confirmed"

    anthropic_style = [
        {"role": "user", "content": "book it"},
        {"role": "assistant", "content": "<y:function_calls>...</y:function_calls>", "tool_calls": [
            {"id": "0", "function": {"name": "book_reservation", "arguments": {"user_id": "u"}}}]},
        {"role": "tool", "content": "Error: payment declined"},
        {"role": "assistant", "content": "Your reservation has been booked."},
    ]
    report = GroundingEngine().analyze(trajectory_to_trace(anthropic_style, "b"))
    assert report.audits[0].verdict == "write_failed"
    assert report.unsupported_success_claim


def test_classify_tool():
    assert classify_tool("get_order_details") == "read"
    assert classify_tool("think") == "read"
    assert classify_tool("transfer_to_human_agents") == "handoff"
    assert classify_tool("cancel_pending_order") == "write"


def test_events_to_trace_detects_claim_after_error():
    start = datetime(2026, 12, 8, tzinfo=timezone.utc)
    events = [
        AgentEvent(trace_id="r", span_id="s1", event_type="tool_call", timestamp=start,
                   payload={"tool": "create_task", "arguments": {"task_id": "T1"}}),
        AgentEvent(trace_id="r", span_id="s1", event_type="error", status="error",
                   timestamp=start + timedelta(seconds=1), payload={"message": "timeout"}),
        AgentEvent(trace_id="r", span_id="s2", event_type="llm_call",
                   timestamp=start + timedelta(seconds=2),
                   payload={"response": "Task T1 has been successfully added."}),
    ]
    report = GroundingEngine().analyze(events_to_trace(events))
    assert report.audits[0].verdict == "write_failed"
    assert report.unsupported_success_claim


# --- metrics ----------------------------------------------------------------------

def test_pass_hat_k_matches_tau_bench_definition():
    assert pass_hat_k_task(4, 2, 2) == pytest.approx(1 / 6)
    trials = [("a", True)] * 4 + [("b", True), ("b", False), ("b", True), ("b", False)]
    assert pass_hat_k(trials, 1) == pytest.approx(0.75)
    assert pass_hat_k(trials, 2) == pytest.approx((1 + 1 / 6) / 2)
    with pytest.raises(ValueError):
        pass_hat_k_task(2, 1, 3)


def test_detector_metrics_auroc_and_wilson():
    metrics = detector_metrics([True, True, False, False], [True, False, True, False])
    assert (metrics["tp"], metrics["fp"], metrics["fn"], metrics["tn"]) == (1, 1, 1, 1)
    assert metrics["precision"] == 0.5 and metrics["recall"] == 0.5
    assert auroc([0.9, 0.8, 0.1], [True, True, False]) == 1.0
    assert auroc([0.5, 0.5], [True, False]) == 0.5
    assert auroc([1.0], [True]) is None
    low, high = wilson(35, 35)
    assert high == 1.0 and 0.89 < low < 0.91
