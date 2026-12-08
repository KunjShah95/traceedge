from traceedge import AgentEvent, EventCollector, SQLiteStorage


def test_collector_does_not_mutate_input_event():
    storage = SQLiteStorage(":memory:")
    collector = EventCollector(storage)
    event = AgentEvent(
        trace_id="t",
        span_id="s",
        event_type="tool_call",
        payload={"api_key": "sk-abcdefghijklmnop", "safe": "Task created successfully"},
    )
    original = event.payload.copy()
    collector.emit(event)
    assert event.payload == original
    stored = storage.get_trace("t")
    assert stored[0].payload["safe"] == "Task created successfully"
    assert str(stored[0].payload["api_key"]).startswith("redacted:api_key")


def test_collector_timestamps_are_utc():
    storage = SQLiteStorage(":memory:")
    collector = EventCollector(storage)
    collector.emit(AgentEvent(trace_id="t2", span_id="s2", event_type="tool_call"))
    ingested = storage.connection.execute(
        "SELECT ingested_at FROM events WHERE trace_id = 't2'"
    ).fetchone()[0]
    assert ingested.endswith("+00:00")
