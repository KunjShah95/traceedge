from traceedge.events import AgentEvent


def test_event_defaults():
    event = AgentEvent(trace_id="trace-1", span_id="span-1", event_type="tool_call")
    assert event.event_id
    assert event.timestamp.tzinfo is not None
    assert event.status == "success"
    assert event.schema_version == 1
    assert event.tenant_id == "default"


def test_content_hash_is_deterministic():
    event = AgentEvent(trace_id="t", span_id="s", event_type="tool_call")
    clone = event.model_copy(deep=True)
    assert event.content_hash() == clone.content_hash()


def test_payload_changes_hash():
    a = AgentEvent(trace_id="t", span_id="s", event_type="tool_call", payload={"x": 1})
    b = AgentEvent(trace_id="t", span_id="s", event_type="tool_call", payload={"x": 2})
    assert a.content_hash() != b.content_hash()
