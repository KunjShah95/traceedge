"""Integration tests for the deployable stack. Skip when services are down.

Start the stack with: cd deploy && docker compose up -d
"""

import socket

import pytest

from traceedge import AgentEvent
from traceedge.storage_backends import ClickHouseStorage, LocalEvidenceStore


def _reachable(host: str, port: int, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


CLICKHOUSE_UP = _reachable("localhost", 8123)

SERVICES = [
    ("clickhouse", 8123),
    ("redpanda", 9092),
    ("postgres", 5432),
    ("seaweedfs", 8333),
    ("otel-collector", 4317),
]


@pytest.mark.parametrize("name,port", SERVICES)
def test_service_reachable(name: str, port: int):
    if not _reachable("localhost", port):
        pytest.skip(f"{name} not running (deploy/docker-compose.yml)")
    with socket.create_connection(("localhost", port), timeout=1):
        pass


@pytest.mark.skipif(not CLICKHOUSE_UP, reason="ClickHouse not running (deploy/docker-compose.yml)")
def test_clickhouse_roundtrip():
    storage = ClickHouseStorage(
        host="localhost", port=8123, user="traceedge", password="traceedge"
    )
    storage.ensure_schema()
    event = AgentEvent(trace_id="integration-trace", span_id="s1", event_type="tool_call")
    storage.save(event)
    events = storage.get_trace("integration-trace")
    assert any(e.event_id == event.event_id for e in events)


@pytest.mark.skipif(not CLICKHOUSE_UP, reason="ClickHouse not running (deploy/docker-compose.yml)")
def test_clickhouse_evidence_local(tmp_path):
    store = LocalEvidenceStore(tmp_path, tenant_id="integration")
    digest = store.put(b"integration-evidence")
    assert store.get(digest) == b"integration-evidence"
