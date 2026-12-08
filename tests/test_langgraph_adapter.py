from traceedge import EventCollector, LangGraphAdapter, SQLiteStorage, Tracer


class FakeGraph:
    def invoke(self, payload, **kwargs):
        return "Task created successfully!"

    def stream(self, payload, **kwargs):
        yield "a"
        yield "b"


def test_langgraph_adapter_emits_events():
    storage = SQLiteStorage(":memory:")
    tracer = Tracer(EventCollector(storage))
    wrapped = LangGraphAdapter(tracer).wrap(FakeGraph())

    assert wrapped.invoke({"x": 1}) == "Task created successfully!"
    assert list(wrapped.stream({"x": 2})) == ["a", "b"]

    trace_ids = storage.connection.execute("SELECT trace_id FROM traces").fetchall()
    assert len(trace_ids) == 2
    events = storage.get_trace(trace_ids[0][0])
    types = [e.event_type for e in events]
    assert "tool_call" in types
    assert "tool_result" in types
    assert types.count("agent_start") == 1
    assert "agent_end" in types
