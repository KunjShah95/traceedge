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


def test_real_langgraph_emits_per_node_spans():
    import pytest

    pytest.importorskip("langgraph")
    from typing import TypedDict

    from langgraph.graph import END, START, StateGraph

    class State(TypedDict):
        steps: list

    def first(state):
        return {"steps": state["steps"] + ["first"]}

    def second(state):
        return {"steps": state["steps"] + ["second"]}

    builder = StateGraph(State)
    builder.add_node("first", first)
    builder.add_node("second", second)
    builder.add_edge(START, "first")
    builder.add_edge("first", "second")
    builder.add_edge("second", END)
    graph = builder.compile()

    storage = SQLiteStorage(":memory:")
    tracer = Tracer(EventCollector(storage))
    wrapped = LangGraphAdapter(tracer).wrap(graph, name="real-graph")
    result = wrapped.invoke({"steps": []})
    assert result["steps"] == ["first", "second"]

    trace_id = storage.connection.execute("SELECT trace_id FROM traces").fetchone()[0]
    events = storage.get_trace(trace_id)
    span_names = {
        e.payload.get("name")
        for e in events
        if e.event_type == "agent_start" and e.payload.get("kind") == "span"
    }
    assert "node:first" in span_names
    assert "node:second" in span_names
