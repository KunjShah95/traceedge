from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from traceedge.events import AgentEvent

Transport = Callable[[str, str | None], str]

# Trace ids are generated locally (UUIDs) or by benchmark loaders. Anything else
# is rejected rather than escaped into a query.
_TRACE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_TENANT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_SHA256_HEX = re.compile(r"[0-9a-f]{64}")


def validate_trace_id(trace_id: str) -> str:
    if not isinstance(trace_id, str) or not _TRACE_ID.fullmatch(trace_id):
        raise ValueError(f"invalid trace id: {trace_id!r}")
    return trace_id

CLICKHOUSE_SCHEMA = """
CREATE DATABASE IF NOT EXISTS traceedge;
CREATE TABLE IF NOT EXISTS traceedge.events (
    event_id String,
    trace_id String,
    span_id String,
    parent_span_id Nullable(String),
    event_type LowCardinality(String),
    timestamp DateTime64(6, 'UTC'),
    ingested_at DateTime64(6, 'UTC'),
    status LowCardinality(String),
    duration_ms Nullable(Float64),
    payload String,
    content_hash String,
    schema_version UInt8,
    tenant_id LowCardinality(String)
) ENGINE = MergeTree
PARTITION BY (tenant_id, toDate(timestamp))
ORDER BY (trace_id, timestamp, event_id)
TTL toDateTime(timestamp) + INTERVAL 30 DAY;
CREATE TABLE IF NOT EXISTS traceedge.evaluations (
    evaluation_id String,
    trace_id String,
    contract_version UInt32,
    evaluator_version LowCardinality(String),
    model_version LowCardinality(String),
    claimed_success UInt8,
    actual_success UInt8,
    false_success UInt8,
    classification LowCardinality(String),
    confidence Float32,
    evidence_hashes Array(String),
    created_at DateTime64(6, 'UTC'),
    tenant_id LowCardinality(String)
) ENGINE = MergeTree
PARTITION BY (tenant_id, toDate(created_at))
ORDER BY (trace_id, created_at)
TTL toDateTime(created_at) + INTERVAL 365 DAY;
"""


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")


class ClickHouseStorage:
    """Hot trace store over the ClickHouse HTTP interface (no new dependency)."""

    def __init__(
        self,
        host: str = "localhost",
        port: int = 8123,
        database: str = "traceedge",
        *,
        user: str = "default",
        password: str = "",
        transport: Transport | None = None,
        timeout: int = 10,
    ) -> None:
        self.host = host
        self.port = port
        self.database = database
        self.user = user
        self.password = password
        self.transport = transport
        self.timeout = timeout

    def _url(self, query: str) -> str:
        params = urllib.parse.urlencode(
            {"database": self.database, "query": query}
        )
        return f"http://{self.host}:{self.port}/?{params}"

    def _request(self, query: str, body: str | None = None) -> str:
        if self.transport is not None:
            return self.transport(query, body)
        data = body.encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"}
        if self.user:
            token = f"{self.user}:{self.password}".encode("utf-8")
            import base64

            headers["Authorization"] = "Basic " + base64.b64encode(token).decode()
        request = urllib.request.Request(
            f"http://{self.host}:{self.port}/?database={urllib.parse.quote(self.database)}",
            data=(query + ("\n" + body if body else "")).encode("utf-8"),
            headers=headers,
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            return response.read().decode("utf-8")

    def ensure_schema(self) -> None:
        for statement in CLICKHOUSE_SCHEMA.split(";"):
            if statement.strip():
                self._request(statement.strip())

    def save(self, event: AgentEvent) -> None:
        row = {
            "event_id": event.event_id,
            "trace_id": event.trace_id,
            "span_id": event.span_id,
            "parent_span_id": event.parent_span_id or "",
            "event_type": event.event_type,
            "timestamp": event.timestamp.strftime("%Y-%m-%d %H:%M:%S.%f"),
            "ingested_at": _utc_now(),
            "status": event.status,
            "duration_ms": event.duration_ms,
            "payload": json.dumps(event.payload, sort_keys=True, ensure_ascii=False),
            "content_hash": event.content_hash(),
            "schema_version": event.schema_version,
            "tenant_id": event.tenant_id,
        }
        self._request(
            "INSERT INTO events FORMAT JSONEachRow",
            json.dumps(row, ensure_ascii=False),
        )

    def get_trace(self, trace_id: str) -> list[AgentEvent]:
        trace_id = validate_trace_id(trace_id)
        query = (
            "SELECT event_id, trace_id, span_id, parent_span_id, event_type, "
            "toString(timestamp) AS timestamp, status, duration_ms, payload, "
            "schema_version, tenant_id "
            f"FROM events WHERE trace_id = '{_escape(trace_id)}' "
            "ORDER BY timestamp, event_id FORMAT JSONEachRow"
        )
        raw = self._request(query)
        events: list[AgentEvent] = []
        for line in raw.splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            events.append(
                AgentEvent(
                    event_id=row["event_id"],
                    trace_id=row["trace_id"],
                    span_id=row["span_id"],
                    parent_span_id=row["parent_span_id"] or None,
                    event_type=row["event_type"],
                    timestamp=datetime.fromisoformat(row["timestamp"]).replace(
                        tzinfo=timezone.utc
                    ),
                    status=row["status"],
                    duration_ms=row["duration_ms"],
                    payload=json.loads(row["payload"]),
                    schema_version=int(row["schema_version"]),
                    tenant_id=row["tenant_id"],
                )
            )
        return events

    def count(self) -> int:
        raw = self._request("SELECT count() FROM events FORMAT JSONEachRow")
        return int(json.loads(raw)["count()"])


class PostgresMetadataStore:
    """Transactional metadata store (contracts, evaluations, certificates).

    RLS is enforced for the non-superuser `traceedge_app` role using
    `traceedge.tenant_id`. The bootstrap superuser bypasses RLS by design.
    """

    DEFAULT_DSN = (
        "postgresql://traceedge_app:traceedge_app@localhost:55432/traceedge"
    )

    def __init__(
        self,
        dsn: str | None = None,
        tenant_id: str = "default",
        connection: Any | None = None,
    ) -> None:
        self.tenant_id = tenant_id
        if connection is None:
            try:
                import psycopg
            except ImportError as exc:  # pragma: no cover - optional dependency
                raise RuntimeError(
                    "Postgres metadata needs psycopg: uv pip install -e '.[scale]'"
                ) from exc
            connection = psycopg.connect(
                dsn or os.getenv("TRACEEDGE_PG_DSN", self.DEFAULT_DSN)
            )
        self.connection = connection
        self._set_tenant()

    def _set_tenant(self) -> None:
        try:
            with self.connection.cursor() as cursor:
                cursor.execute(
                    "SELECT set_config('traceedge.tenant_id', %s, false)",
                    (self.tenant_id,),
                )
            self.connection.commit()
        except Exception:
            self.connection.rollback()
            raise

    def ensure_tenant(self, name: str | None = None) -> None:
        try:
            with self.connection.cursor() as cursor:
                cursor.execute(
                    """INSERT INTO tenants (tenant_id, name) VALUES (%s, %s)
                       ON CONFLICT (tenant_id) DO NOTHING""",
                    (self.tenant_id, name or self.tenant_id),
                )
            self.connection.commit()
        except Exception:
            self.connection.rollback()
            raise

    def save_evaluation(
        self, result: Any, trace_id: str, contract_id: str | None = None
    ) -> str:
        try:
            with self.connection.cursor() as cursor:
                cursor.execute(
                    """INSERT INTO evaluations
                       (tenant_id, trace_id, contract_id, evaluator_version,
                        model_version, claimed_success, actual_success,
                        false_success, classification, confidence, evidence_hashes)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                       RETURNING evaluation_id""",
                    (
                        self.tenant_id,
                        trace_id,
                        contract_id,
                        result.evaluator_version,
                        result.model_version,
                        result.claimed_success,
                        result.actual_success,
                        result.false_success,
                        result.classification,
                        result.confidence,
                        list(result.evidence_hashes),
                    ),
                )
                evaluation_id = str(cursor.fetchone()[0])
            self.connection.commit()
        except Exception:
            self.connection.rollback()
            raise
        return evaluation_id

    def count_evaluations(self) -> int:
        with self.connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM evaluations")
            return int(cursor.fetchone()[0])

    def save_certificate(self, certificate: Any) -> str:
        try:
            with self.connection.cursor() as cursor:
                cursor.execute(
                    """INSERT INTO certificates
                       (tenant_id, agent_version, verdict, metrics_json,
                        evidence_hashes, signature)
                       VALUES (%s, %s, %s, %s::jsonb, %s, %s)
                       RETURNING certificate_id""",
                    (
                        self.tenant_id,
                        certificate.agent_version,
                        certificate.verdict,
                        json.dumps(certificate.metrics, sort_keys=True),
                        list(certificate.evidence_hashes),
                        certificate.signature,
                    ),
                )
                certificate_id = str(cursor.fetchone()[0])
            self.connection.commit()
        except Exception:
            self.connection.rollback()
            raise
        return certificate_id

    def latest_certificate(self, agent_version: str) -> dict[str, Any] | None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                """SELECT certificate_id, verdict, metrics_json, signature
                   FROM certificates WHERE agent_version = %s
                   ORDER BY created_at DESC LIMIT 1""",
                (agent_version,),
            )
            row = cursor.fetchone()
        if row is None:
            return None
        return {
            "certificate_id": str(row[0]),
            "verdict": row[1],
            "metrics": row[2],
            "signature": row[3],
        }

    def close(self) -> None:
        self.connection.close()


def evidence_key(tenant_id: str, digest: str) -> str:
    """Content-addressed, immutable evidence object key.

    Both components are validated: an unvalidated tenant or digest would let a
    caller escape the evidence root with ``..`` path segments.
    """
    if not isinstance(tenant_id, str) or not _TENANT_ID.fullmatch(tenant_id) or ".." in tenant_id:
        raise ValueError(f"invalid tenant id: {tenant_id!r}")
    if not isinstance(digest, str) or not _SHA256_HEX.fullmatch(digest):
        raise ValueError(f"invalid sha256 digest: {digest!r}")
    return f"traceedge/{tenant_id}/evidence/{digest[:2]}/{digest}.bin"


class LocalEvidenceStore:
    """Filesystem stand-in for WORM object storage in local/offline mode."""

    def __init__(self, root: str | Path = "evidence", tenant_id: str = "default") -> None:
        self.root = Path(root)
        self.tenant_id = tenant_id

    def put(self, data: bytes) -> str:
        digest = hashlib.sha256(data).hexdigest()
        path = self.root / evidence_key(self.tenant_id, digest)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            # Exclusive create: two writers cannot interleave on the same digest.
            with path.open("xb") as handle:
                handle.write(data)
                handle.flush()
        except FileExistsError:
            if path.read_bytes() != data:
                raise RuntimeError("content-addressed collision")
        return digest

    def get(self, digest: str) -> bytes:
        return (self.root / evidence_key(self.tenant_id, digest)).read_bytes()

    def exists(self, digest: str) -> bool:
        return (self.root / evidence_key(self.tenant_id, digest)).exists()


class S3EvidenceStore:
    """WORM-oriented S3 evidence store using optional boto3.

    The bucket should have versioning and object lock enabled (see deploy/).
    """

    def __init__(
        self,
        bucket: str = "traceedge-evidence",
        tenant_id: str = "default",
        client: Any | None = None,
    ) -> None:
        self.bucket = bucket
        self.tenant_id = tenant_id
        if client is None:
            try:
                import boto3
            except ImportError as exc:  # pragma: no cover - optional dependency
                raise RuntimeError(
                    "S3 evidence needs boto3: uv pip install -e '.[scale]'"
                ) from exc
            endpoint = os.getenv("S3_ENDPOINT_URL")
            client = boto3.client("s3", endpoint_url=endpoint)
        self.client = client

    def put(self, data: bytes) -> str:
        digest = hashlib.sha256(data).hexdigest()
        key = evidence_key(self.tenant_id, digest)
        self.client.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=data,
            ContentType="application/octet-stream",
            Metadata={"sha256": digest},
        )
        return digest

    def get(self, digest: str) -> bytes:
        response = self.client.get_object(
            Bucket=self.bucket, Key=evidence_key(self.tenant_id, digest)
        )
        return response["Body"].read()
