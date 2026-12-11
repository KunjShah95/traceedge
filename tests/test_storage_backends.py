import json

from traceedge import AgentEvent
from traceedge.storage_backends import (
    ClickHouseStorage,
    LocalEvidenceStore,
    S3EvidenceStore,
    evidence_key,
)


def test_clickhouse_save_sends_json_each_row():
    sent: list[tuple[str, str | None]] = []

    def transport(query: str, body: str | None) -> str:
        sent.append((query, body))
        return ""

    storage = ClickHouseStorage(transport=transport)
    event = AgentEvent(trace_id="t1", span_id="s1", event_type="tool_call", payload={"a": 1})
    storage.save(event)

    query, body = sent[0]
    assert "INSERT INTO events FORMAT JSONEachRow" in query
    row = json.loads(body)
    assert row["trace_id"] == "t1"
    assert row["content_hash"] == event.content_hash()
    assert row["tenant_id"] == "default"


def test_clickhouse_get_trace_roundtrip():
    event = AgentEvent(trace_id="t2", span_id="s2", event_type="verification", payload={"ok": True})
    row = {
        "event_id": event.event_id,
        "trace_id": event.trace_id,
        "span_id": event.span_id,
        "parent_span_id": "",
        "event_type": event.event_type,
        "timestamp": event.timestamp.strftime("%Y-%m-%d %H:%M:%S.%f"),
        "status": event.status,
        "duration_ms": None,
        "payload": json.dumps(event.payload),
        "schema_version": 1,
        "tenant_id": "default",
    }

    def transport(query: str, body: str | None) -> str:
        assert "WHERE trace_id = 't2'" in query
        return json.dumps(row) + "\n"

    events = ClickHouseStorage(transport=transport).get_trace("t2")
    assert len(events) == 1
    assert events[0].event_type == "verification"
    assert events[0].payload == {"ok": True}


def test_clickhouse_rejects_invalid_trace_id():
    import pytest

    def transport(query: str, body: str | None) -> str:
        return ""

    with pytest.raises(ValueError):
        ClickHouseStorage(transport=transport).get_trace("x' OR 1=1 --")


def test_clickhouse_passes_valid_trace_id():
    seen: list[str] = []

    def transport(query: str, body: str | None) -> str:
        seen.append(query)
        return ""

    ClickHouseStorage(transport=transport).get_trace("integration-trace.1")
    assert "trace_id = 'integration-trace.1'" in seen[0]


def test_evidence_key_rejects_traversal():
    import pytest

    with pytest.raises(ValueError):
        evidence_key("../etc", "ab" * 32)


def test_evidence_key_is_content_addressed():
    digest = "ab" * 32
    assert evidence_key("acme", digest) == f"traceedge/acme/evidence/ab/{digest}.bin"


def test_local_evidence_store_roundtrip(tmp_path):
    store = LocalEvidenceStore(tmp_path, tenant_id="acme")
    digest = store.put(b"evidence-bytes")
    assert store.exists(digest)
    assert store.get(digest) == b"evidence-bytes"
    assert store.put(b"evidence-bytes") == digest


def test_s3_evidence_store_uses_injected_client():
    class FakeClient:
        def __init__(self):
            self.objects: dict[tuple[str, str], bytes] = {}

        def put_object(self, Bucket, Key, Body, **kwargs):
            self.objects[(Bucket, Key)] = Body

        def get_object(self, Bucket, Key):
            import io

            return {"Body": io.BytesIO(self.objects[(Bucket, Key)])}

    client = FakeClient()
    store = S3EvidenceStore(bucket="bucket", tenant_id="acme", client=client)
    digest = store.put(b"payload")
    assert store.get(digest) == b"payload"
    assert ("bucket", evidence_key("acme", digest)) in client.objects
