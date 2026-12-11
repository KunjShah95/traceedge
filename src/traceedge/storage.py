from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from functools import wraps
from typing import Protocol
from uuid import uuid4

from traceedge.events import AgentEvent, validate_tenant_id

SCHEMA = """
CREATE TABLE IF NOT EXISTS tenants (
    tenant_id TEXT PRIMARY KEY,
    name TEXT,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS traces (
    trace_id TEXT PRIMARY KEY,
    tenant_id TEXT,
    agent_name TEXT,
    started_at TEXT,
    ended_at TEXT,
    final_status TEXT
);
CREATE TABLE IF NOT EXISTS events (
    event_id TEXT PRIMARY KEY,
    trace_id TEXT NOT NULL,
    span_id TEXT NOT NULL,
    parent_span_id TEXT,
    event_type TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    ingested_at TEXT NOT NULL,
    status TEXT NOT NULL,
    duration_ms REAL,
    payload TEXT NOT NULL,
    content_hash TEXT NOT NULL UNIQUE,
    schema_version INTEGER NOT NULL DEFAULT 1,
    tenant_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS contracts (
    contract_id TEXT PRIMARY KEY,
    name TEXT,
    version INTEGER,
    definition_sha256 TEXT,
    predicate TEXT,
    probe_budget_ms INTEGER,
    created_at TEXT,
    UNIQUE(name, version)
);
CREATE TABLE IF NOT EXISTS evaluations (
    evaluation_id TEXT PRIMARY KEY,
    trace_id TEXT,
    contract_id TEXT,
    evaluator_version TEXT,
    model_version TEXT,
    claimed_success INTEGER,
    actual_success INTEGER,
    false_success INTEGER,
    classification TEXT,
    confidence REAL,
    created_at TEXT,
    tenant_id TEXT
);
CREATE TABLE IF NOT EXISTS evidence (
    evidence_id TEXT PRIMARY KEY,
    evaluation_id TEXT,
    kind TEXT,
    uri TEXT,
    sha256 TEXT,
    prev_hash TEXT,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS cassettes (
    cassette_id TEXT PRIMARY KEY,
    trace_id TEXT,
    content_sha256 TEXT UNIQUE,
    rng_seed INTEGER,
    recorded_clock TEXT,
    created_at TEXT,
    tenant_id TEXT
);
CREATE TABLE IF NOT EXISTS replay_runs (
    replay_run_id TEXT PRIMARY KEY,
    cassette_id TEXT,
    trace_id TEXT,
    mode TEXT,
    changed_variable TEXT,
    verdict TEXT,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS fault_scenarios (
    scenario_id TEXT PRIMARY KEY,
    name TEXT UNIQUE,
    fault_type TEXT,
    seed INTEGER,
    contract_id TEXT,
    tenant_id TEXT
);
CREATE TABLE IF NOT EXISTS scenario_results (
    result_id TEXT PRIMARY KEY,
    scenario_id TEXT,
    evaluation_id TEXT,
    metrics_json TEXT,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS regressions (
    case_id TEXT PRIMARY KEY,
    source_trace_id TEXT,
    contract_version INTEGER,
    cassette_hash TEXT,
    expected_classification TEXT,
    generated_test TEXT,
    created_at TEXT,
    tenant_id TEXT
);
CREATE TABLE IF NOT EXISTS certificates (
    certificate_id TEXT PRIMARY KEY,
    agent_version TEXT,
    verdict TEXT,
    metrics_json TEXT,
    evidence_hashes TEXT,
    signature TEXT,
    created_at TEXT,
    tenant_id TEXT
);
CREATE TABLE IF NOT EXISTS assurance_runs (
    run_id TEXT PRIMARY KEY,
    certificate_id TEXT,
    case_id TEXT,
    passed INTEGER,
    created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_trace ON events(trace_id, timestamp);
CREATE INDEX IF NOT EXISTS idx_events_type ON events(event_type, timestamp);
CREATE INDEX IF NOT EXISTS idx_eval_false ON evaluations(false_success, created_at);
"""


class StorageBackend(Protocol):
    def save(self, event: AgentEvent) -> None: ...

    def get_trace(self, trace_id: str) -> list[AgentEvent]: ...

    def save_evaluation(self, result: object, trace_id: str | None = None) -> str: ...


def _locked(method):
    """Serialise access to the shared SQLite connection.

    ``check_same_thread=False`` lets several agent threads use one connection,
    but the Python connection object is not safe for concurrent use: without a
    lock, interleaved transactions can lose or corrupt writes.
    """

    @wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)

    return wrapper


class SQLiteStorage:
    """Synchronous, local, zero-infrastructure store for the v0.1 prototype."""

    def __init__(self, path: str = "traceedge.db", *, tenant_id: str = "default") -> None:
        self._lock = threading.RLock()
        self.tenant_id = validate_tenant_id(tenant_id)
        self.connection = sqlite3.connect(path, check_same_thread=False)
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.executescript(SCHEMA)
        self.connection.commit()

    @_locked
    def save(self, event: AgentEvent) -> None:
        if event.tenant_id != self.tenant_id:
            raise ValueError(
                f"event tenant {event.tenant_id!r} does not match store tenant {self.tenant_id!r}"
            )
        now = datetime.now(timezone.utc).isoformat()
        self.connection.execute(
            """INSERT OR IGNORE INTO events
               (event_id, trace_id, span_id, parent_span_id, event_type,
                timestamp, ingested_at, status, duration_ms, payload,
                content_hash, schema_version, tenant_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                event.event_id,
                event.trace_id,
                event.span_id,
                event.parent_span_id,
                event.event_type,
                event.timestamp.isoformat(),
                now,
                event.status,
                event.duration_ms,
                json.dumps(event.payload, sort_keys=True, ensure_ascii=False),
                event.content_hash(),
                event.schema_version,
                event.tenant_id,
            ),
        )
        if event.event_type == "agent_start" and event.payload.get("kind") != "span":
            self.connection.execute(
                """INSERT OR IGNORE INTO traces
                   (trace_id, tenant_id, agent_name, started_at)
                   VALUES (?, ?, ?, ?)""",
                (
                    event.trace_id,
                    event.tenant_id,
                    str(event.payload.get("name", "unknown")),
                    event.timestamp.isoformat(),
                ),
            )
        elif event.event_type == "agent_end" and event.payload.get("kind") != "span":
            self.connection.execute(
                """UPDATE traces SET ended_at = ?, final_status = ?
                   WHERE trace_id = ?""",
                (event.timestamp.isoformat(), event.status, event.trace_id),
            )
        self.connection.commit()

    @_locked
    def get_trace(self, trace_id: str) -> list[AgentEvent]:
        rows = self.connection.execute(
            """SELECT event_id, trace_id, span_id, parent_span_id, event_type,
                      timestamp, status, duration_ms, payload, schema_version,
                      tenant_id
               FROM events WHERE trace_id = ? AND tenant_id = ? ORDER BY timestamp, event_id""",
            (trace_id, self.tenant_id),
        ).fetchall()
        return [
            AgentEvent(
                event_id=row[0],
                trace_id=row[1],
                span_id=row[2],
                parent_span_id=row[3],
                event_type=row[4],
                timestamp=datetime.fromisoformat(row[5]),
                status=row[6],
                duration_ms=row[7],
                payload=json.loads(row[8]),
                schema_version=row[9],
                tenant_id=row[10],
            )
            for row in rows
        ]

    @_locked
    def save_evaluation(self, result: object, trace_id: str | None = None) -> str:
        evaluation_id = str(uuid4())
        now = datetime.now(timezone.utc).isoformat()
        resolved_trace = trace_id or getattr(result, "trace_id", None) or "unknown"
        self.connection.execute(
            """INSERT INTO evaluations
               (evaluation_id, trace_id, evaluator_version, model_version,
                claimed_success, actual_success, false_success, classification,
                confidence, created_at, tenant_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                evaluation_id,
                resolved_trace,
                getattr(result, "evaluator_version", "0.1.0"),
                getattr(result, "model_version", "keyword-baseline"),
                int(bool(getattr(result, "claimed_success", False))),
                int(bool(getattr(result, "actual_success", False))),
                int(bool(getattr(result, "false_success", False))),
                getattr(result, "classification", "unknown"),
                float(getattr(result, "confidence", 0.0)),
                now,
                self.tenant_id,
            ),
        )
        for digest in getattr(result, "evidence_hashes", []):
            self.connection.execute(
                """INSERT INTO evidence
                   (evidence_id, evaluation_id, kind, uri, sha256, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (str(uuid4()), evaluation_id, "verdict", f"sha256:{digest}", digest, now),
            )
        self.connection.commit()
        return evaluation_id

    @_locked
    def save_regression(self, case: object, trace_id: str | None = None) -> str:
        now = datetime.now(timezone.utc).isoformat()
        self.connection.execute(
            """INSERT OR REPLACE INTO regressions
               (case_id, source_trace_id, contract_version, cassette_hash,
                expected_classification, generated_test, created_at, tenant_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                getattr(case, "case_id", str(uuid4())),
                trace_id or getattr(case, "source_trace_id", "unknown"),
                int(getattr(case, "contract", {}).get("version", 1)),
                getattr(case, "cassette_hash", ""),
                getattr(case, "expected_classification", "unknown"),
                getattr(case, "generated_test", ""),
                now,
                self.tenant_id,
            ),
        )
        self.connection.commit()
        return getattr(case, "case_id", "")

    @_locked
    def save_certificate(self, certificate: object) -> str:
        now = datetime.now(timezone.utc).isoformat()
        self.connection.execute(
            """INSERT OR REPLACE INTO certificates
               (certificate_id, agent_version, verdict, metrics_json,
                evidence_hashes, signature, created_at, tenant_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                getattr(certificate, "certificate_id", str(uuid4())),
                getattr(certificate, "agent_version", "unknown"),
                getattr(certificate, "verdict", "unknown"),
                json.dumps(getattr(certificate, "metrics", {}), sort_keys=True),
                json.dumps(getattr(certificate, "evidence_hashes", [])),
                getattr(certificate, "signature", ""),
                now,
                self.tenant_id,
            ),
        )
        self.connection.commit()
        return getattr(certificate, "certificate_id", "")

    @_locked
    def save_assurance_run(
        self, certificate_id: str, case_id: str, passed: bool
    ) -> str:
        run_id = str(uuid4())
        self.connection.execute(
            """INSERT INTO assurance_runs
               (run_id, certificate_id, case_id, passed, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            (
                run_id,
                certificate_id,
                case_id,
                int(bool(passed)),
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        self.connection.commit()
        return run_id

    @_locked
    def close(self) -> None:
        self.connection.close()

    def __enter__(self) -> "SQLiteStorage":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()
