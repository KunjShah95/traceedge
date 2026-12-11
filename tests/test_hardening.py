"""Regression tests for the hardening pass (see docs/CODE_REVIEW.md)."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from traceedge import AgentEvent, Contract
from traceedge.dashboard import serve
from traceedge.otel_export import insecure_endpoint
from traceedge.redaction import MAX_DEPTH, redact_payload
from traceedge.storage import SQLiteStorage
from traceedge.storage_backends import ClickHouseStorage, PostgresMetadataStore


def _event(index: int) -> AgentEvent:
    return AgentEvent(
        trace_id="trace-1",
        span_id=f"span-{index}",
        event_type="tool_call",
        payload={"index": index},
    )


def test_contract_resolves_list_indexes() -> None:
    contract = Contract(name="list", postconditions=["exists items[0].id"])
    assert contract.evaluate({"items": [{"id": "a"}]}).ok is True
    assert contract.evaluate({"items": []}).ok is False


def test_redaction_redacts_keys_and_bounds_depth() -> None:
    redacted = redact_payload({"alice@example.com": "value"}, key="secret")
    assert list(redacted)[0].startswith("redacted:email:")

    nested: object = "leaf"
    for _ in range(MAX_DEPTH + 5):
        nested = [nested]
    result = json.dumps(redact_payload(nested, key="secret"))
    assert "redacted:max-depth" in result


def test_otel_never_downgrades_remote_endpoints() -> None:
    assert insecure_endpoint("http://localhost:4317") is True
    assert insecure_endpoint("localhost:4317") is True
    assert insecure_endpoint("https://collector.example.com:4317") is False
    assert insecure_endpoint("collector.example.com:4317") is False


def test_sqlite_storage_is_thread_safe(tmp_path: Path) -> None:
    storage = SQLiteStorage(str(tmp_path / "store.db"))
    errors: list[BaseException] = []

    def worker(offset: int) -> None:
        try:
            for index in range(25):
                storage.save(_event(offset + index))
        except BaseException as exc:  # pragma: no cover - failure path
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(offset * 100,)) for offset in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    count = storage.connection.execute("SELECT count(*) FROM events").fetchone()[0]
    assert count == 200
    storage.close()


def test_sqlite_storage_is_a_context_manager(tmp_path: Path) -> None:
    with SQLiteStorage(str(tmp_path / "ctx.db")) as storage:
        storage.save(_event(1))
    with pytest.raises(Exception):
        storage.connection.execute("SELECT 1")


def test_postgres_rolls_back_on_error() -> None:
    class FailingCursor:
        def __enter__(self):
            return self

        def __exit__(self, *exc_info):
            return False

        def execute(self, *args):
            raise RuntimeError("boom")

    class FakeConnection:
        rolled_back = False

        def cursor(self):
            return FailingCursor()

        def rollback(self):
            self.rolled_back = True

        def commit(self):  # pragma: no cover - must not be reached
            raise AssertionError("commit after failure")

    connection = FakeConnection()
    store = PostgresMetadataStore(connection=connection)
    with pytest.raises(RuntimeError):
        store.count_evaluations()
    assert connection.rolled_back is True


def test_postgres_scopes_tenant_to_the_transaction():
    statements: list[tuple] = []

    class RecordingCursor:
        def __enter__(self):
            return self

        def __exit__(self, *exc_info):
            return False

        def execute(self, sql, params=None):
            statements.append((sql, params))

        def fetchone(self):
            return (3,)

    class FakeConnection:
        committed = False

        def cursor(self):
            return RecordingCursor()

        def commit(self):
            self.committed = True

        def rollback(self):  # pragma: no cover
            raise AssertionError("rollback on success path")

    store = PostgresMetadataStore(connection=FakeConnection(), tenant_id="acme")
    assert store.count_evaluations() == 3
    assert statements[0][0].endswith("%s, true)")  # SET LOCAL, not session-level
    assert statements[0][1] == ("acme",)


def _get(port: int, path: str) -> int:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        return exc.code


def test_instrument_supports_async_functions() -> None:
    import asyncio
    from contextlib import contextmanager

    from traceedge.adapters.custom import instrument

    class FakeTracer:
        def __init__(self):
            self.events = []

        @contextmanager
        def start_trace(self, name):
            yield

        def record(self, event_type, payload, status="success"):
            self.events.append(event_type)

    tracer = FakeTracer()

    @instrument(tracer)
    async def work(value: int) -> int:
        return value * 2

    assert asyncio.run(work(21)) == 42
    assert tracer.events == ["tool_call", "tool_result"]


def test_events_to_trace_pairs_parallel_results_by_call_id() -> None:
    from traceedge.grounding.from_events import events_to_trace

    events = [
        AgentEvent(trace_id="t", span_id="s", event_type="tool_call", payload={"tool": "a", "call_id": "1"}),
        AgentEvent(trace_id="t", span_id="s", event_type="tool_call", payload={"tool": "b", "call_id": "2"}),
        AgentEvent(
            trace_id="t", span_id="s", event_type="tool_result", status="error",
            payload={"call_id": "2", "output": "boom"},
        ),
        AgentEvent(trace_id="t", span_id="s", event_type="tool_result", payload={"call_id": "1", "output": "ok"}),
    ]
    trace = events_to_trace(events)
    by_name = {action.name: action for action in trace.actions}
    assert by_name["a"].ok is True
    assert by_name["b"].ok is False


def test_agentdojo_trace_handles_dict_function() -> None:
    from traceedge.grounding.datasets import agentdojo_trace

    messages = [
        {
            "role": "assistant",
            "content": "Task created successfully.",
            "tool_calls": [{"id": "c1", "function": {"name": "create_task", "arguments": {"title": "x"}}}],
        }
    ]
    trace = agentdojo_trace(messages, "t")
    assert trace.actions[0].name == "create_task"
    assert trace.actions[0].arguments == {"title": "x"}


def test_metrics_reject_mismatched_lengths_and_keep_zero_f1() -> None:
    from traceedge.grounding.metrics import auroc, detector_metrics

    assert detector_metrics([True, False], [False, True])["f1"] == 0.0
    with pytest.raises(ValueError):
        detector_metrics([True], [True, False])
    with pytest.raises(ValueError):
        auroc([1.0], [True, False])


def test_sqlite_storage_isolates_tenants(tmp_path: Path) -> None:
    path = str(tmp_path / "tenants.db")
    acme = SQLiteStorage(path, tenant_id="acme")
    with pytest.raises(ValueError):
        acme.save(_event(1))  # event tenant is "default"
    acme.save(_event(1).model_copy(update={"tenant_id": "acme"}))
    acme.close()

    other = SQLiteStorage(path, tenant_id="default")
    assert other.get_trace("trace-1") == []
    other.close()


def test_clickhouse_storage_isolates_tenants() -> None:
    queries: list[str] = []

    def transport(query: str, body: str | None) -> str:
        queries.append(query)
        return ""

    storage = ClickHouseStorage(transport=transport, tenant_id="acme")
    storage.get_trace("trace-1")
    assert "tenant_id = 'acme'" in queries[0]
    with pytest.raises(ValueError):
        storage.save(_event(1))


def test_serve_exposes_only_report_files(tmp_path: Path) -> None:
    (tmp_path / "traceedge-report.html").write_text("<html>ok</html>", encoding="utf-8")
    (tmp_path / "secret.db").write_bytes(b"secret")
    (tmp_path / ".env").write_text("KEY=1", encoding="utf-8")
    (tmp_path / "notes").mkdir()

    server = serve(tmp_path, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_port
        assert _get(port, "/") == 200
        assert _get(port, "/traceedge-report.html") == 200
        assert _get(port, "/secret.db") == 404
        assert _get(port, "/.env") == 404
        assert _get(port, "/notes/") == 404
    finally:
        server.shutdown()
        server.server_close()
