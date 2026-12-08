import pytest

from traceedge import EventCollector, SQLiteStorage, Tracer


def make_tracer():
    storage = SQLiteStorage(":memory:")
    return Tracer(EventCollector(storage)), storage


def test_trace_and_span_hierarchy():
    tracer, storage = make_tracer()
    with tracer.start_trace("demo") as context:
        with tracer.span("create_task"):
            pass

    events = storage.get_trace(context.trace_id)
    assert [e.event_type for e in events] == [
        "agent_start",
        "agent_start",
        "agent_end",
        "agent_end",
    ]
    assert events[1].parent_span_id == context.span_id
    assert events[1].span_id == events[2].span_id
    assert events[3].parent_span_id is None
    assert events[2].duration_ms is not None


def test_error_event_is_captured():
    tracer, storage = make_tracer()
    with pytest.raises(ValueError):
        with tracer.start_trace("bad"):
            with tracer.span("boom"):
                raise ValueError("boom")

    events = storage.get_trace(storage.connection.execute(
        "SELECT trace_id FROM traces"
    ).fetchone()[0])
    assert any(e.event_type == "error" for e in events)
    assert any(
        e.event_type == "agent_end" and e.status == "error" for e in events
    )


def test_span_requires_trace():
    tracer, _ = make_tracer()
    with pytest.raises(RuntimeError):
        with tracer.span("orphan"):
            pass
