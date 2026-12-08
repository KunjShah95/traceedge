from traceedge import AgentEvent
from traceedge.otel_export import span_name, to_otel_attributes


def test_attributes_follow_genai_semconv():
    event = AgentEvent(
        trace_id="t",
        span_id="s",
        parent_span_id="p",
        event_type="tool_call",
        duration_ms=12.5,
        payload={"name": "create_task", "api_key": "sk-abcdefghijklmnop"},
    )
    attributes = to_otel_attributes(event)
    assert attributes["gen_ai.operation.name"] == "execute_tool"
    assert attributes["gen_ai.agent.name"] == "create_task"
    assert attributes["traceedge.event_type"] == "tool_call"
    assert attributes["traceedge.parent_span_id"] == "p"
    assert attributes["traceedge.duration_ms"] == 12.5
    assert attributes["traceedge.tenant_id"] == "default"
    # full payload never leaves the process
    assert "sk-abcdefghijklmnop" not in str(attributes)


def test_span_name_is_bounded():
    event = AgentEvent(trace_id="t", span_id="s", event_type="verification")
    assert span_name(event) == "verification verification"
