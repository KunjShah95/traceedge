from traceedge import (
    AttributionEngine,
    Claim,
    EvaluationResult,
    EventCollector,
    SQLiteStorage,
    Tracer,
)


def sample_events():
    storage = SQLiteStorage(":memory:")
    tracer = Tracer(EventCollector(storage))
    with tracer.start_trace("agent"):
        with tracer.span("create_task"):
            tracer.record("error", {"message": "timeout"}, status="error")
    trace_id = storage.connection.execute("SELECT trace_id FROM traces").fetchone()[0]
    return storage.get_trace(trace_id)


def test_tool_fault_is_cited():
    events = sample_events()
    result = EvaluationResult(
        claimed_success=True,
        actual_success=False,
        false_success=True,
        classification="unsupported_success_claim",
        confidence=0.95,
        evidence_hashes=["abc"],
        contract_version=1,
        evaluator_version="0.2.0",
    )
    attribution = AttributionEngine().attribute(result, events)
    assert attribution.failure_class == "tool_fault"
    assert len(attribution.span_ids) >= 1
    assert "error" in attribution.event_types


def test_hallucinated_effect_without_error():
    events = sample_events()
    events = [e for e in events if e.event_type != "error"]
    result = EvaluationResult(
        claimed_success=True,
        actual_success=False,
        false_success=True,
        classification="unsupported_success_claim",
        confidence=0.7,
        evidence_hashes=[],
        contract_version=1,
        evaluator_version="0.2.0",
    )
    attribution = AttributionEngine().attribute(result, events)
    assert attribution.failure_class == "hallucinated_effect"


def test_verified_success_has_no_failure():
    events = sample_events()
    result = EvaluationResult(
        claimed_success=True,
        actual_success=True,
        false_success=False,
        classification="verified_success",
        confidence=0.9,
        evidence_hashes=[],
        contract_version=1,
        evaluator_version="0.2.0",
    )
    assert AttributionEngine().attribute(result, events).failure_class == "none"
