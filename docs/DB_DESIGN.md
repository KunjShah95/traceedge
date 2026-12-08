# TraceEdge — Database Design (initial versions)

**Status:** Finalized for v0.1, proposed for v0.2 · **Version:** 0.2-DB (Assurance Loop) · **Date:** 2026-12-08
**Related:** [ERD diagram](../.archify/erd-traceedge-db-20261208-074700/traceedge-db.html) · [LLD](LLD.md) · [HLD](HLD.md)

---

## 1. Design rules

1. **Raw events are immutable and append-only.** No `UPDATE`/`DELETE` on `events`.
2. **Evaluations are derived views** with explicit `contract_version`, `evaluator_version`, `model_version`.
3. **Tenant boundary on every row** (`tenant_id`), ready for row-level security.
4. **Content addressing** — every raw event and evidence blob has a SHA-256 hash.
5. **Versioned schema** — `schema_version` on events; migrations are additive.
6. **No secrets in payloads** — redaction happens before insert.
7. **Regression cases and certificates are derived artifacts** — recompilation creates new rows, never mutates old ones.

## 2. Version map

| Version | Store | Purpose |
|---|---|---|
| v0.1 (M1–M2) | SQLite (WAL) | local/dev, single process, offline |
| v0.2 (M3–M4) | PostgreSQL 16 + ClickHouse + S3-compatible | metadata / hot analytics / immutable evidence |
| v1 (later) | Kafka/Redpanda durable log ahead of stores | at-least-once ingest and replay |

---

## 3. Tables (v0.1 SQLite)

### 3.1 `tenants`
| Column | Type | Key | Notes |
|---|---|---|---|
| tenant_id | TEXT | PK | UUID string |
| name | TEXT | | display name |
| created_at | TEXT | | UTC ISO-8601 |

### 3.2 `traces`
| Column | Type | Key | Notes |
|---|---|---|---|
| trace_id | TEXT | PK | UUID |
| tenant_id | TEXT | FK → tenants.tenant_id | |
| agent_name | TEXT | | from `agent_start` |
| started_at | TEXT | | |
| ended_at | TEXT | | nullable |
| final_status | TEXT | | success / error / unknown |

### 3.3 `events`
| Column | Type | Key | Notes |
|---|---|---|---|
| event_id | TEXT | PK | UUID |
| trace_id | TEXT | FK → traces.trace_id | index |
| span_id | TEXT | | |
| parent_span_id | TEXT | | nullable |
| event_type | TEXT | | enum from LLD |
| timestamp | TEXT | | UTC ISO-8601 |
| ingested_at | TEXT | | collector arrival |
| status | TEXT | | |
| duration_ms | REAL | | nullable |
| payload | TEXT | | JSON, redacted |
| content_hash | TEXT | UK | SHA-256 of canonical event |
| schema_version | INTEGER | | default 1 |
| tenant_id | TEXT | FK → tenants.tenant_id | |

**Indexes:** `idx_events_trace (trace_id, timestamp)`, `idx_events_type (event_type, timestamp)`, `idx_events_hash (content_hash)`.

### 3.4 `contracts`
| Column | Type | Key | Notes |
|---|---|---|---|
| contract_id | TEXT | PK | UUID |
| name | TEXT | | |
| version | INTEGER | UK | `(name, version)` unique |
| definition_sha256 | TEXT | | hash of YAML definition |
| predicate | TEXT | | sandboxed expression |
| probe_budget_ms | INTEGER | | default 50 |
| created_at | TEXT | | |

### 3.5 `evaluations`
| Column | Type | Key | Notes |
|---|---|---|---|
| evaluation_id | TEXT | PK | UUID |
| trace_id | TEXT | FK → traces.trace_id | index |
| contract_id | TEXT | FK → contracts.contract_id | |
| evaluator_version | TEXT | | pinned version |
| model_version | TEXT | | claim parser version |
| claimed_success | INTEGER | | 0/1 |
| actual_success | INTEGER | | 0/1 |
| false_success | INTEGER | | 0/1, indexed |
| classification | TEXT | | indexed |
| confidence | REAL | | 0–1 |
| created_at | TEXT | | |
| tenant_id | TEXT | FK → tenants.tenant_id | |

### 3.6 `evidence`
| Column | Type | Key | Notes |
|---|---|---|---|
| evidence_id | TEXT | PK | UUID |
| evaluation_id | TEXT | FK → evaluations.evaluation_id | |
| kind | TEXT | | trace_span / state_probe / snapshot / tool_io |
| uri | TEXT | | object-store path or inline ref |
| sha256 | TEXT | | content hash |
| prev_hash | TEXT | | hash-chain link |
| created_at | TEXT | | |

### 3.7 `replay_cassettes`
| Column | Type | Key | Notes |
|---|---|---|---|
| cassette_id | TEXT | PK | UUID |
| trace_id | TEXT | FK → traces.trace_id | |
| content_sha256 | TEXT | UK | |
| rng_seed | INTEGER | | |
| recorded_clock | TEXT | | |
| created_at | TEXT | | |
| tenant_id | TEXT | FK → tenants.tenant_id | |

### 3.8 `replay_runs`
| Column | Type | Key | Notes |
|---|---|---|---|
| replay_run_id | TEXT | PK | UUID |
| cassette_id | TEXT | FK → replay_cassettes.cassette_id | |
| trace_id | TEXT | FK → traces.trace_id | |
| mode | TEXT | | exact / counterfactual |
| changed_variable | TEXT | | nullable |
| verdict | TEXT | | reproduced / diverged / improved |
| created_at | TEXT | | |

### 3.9 `fault_scenarios`
| Column | Type | Key | Notes |
|---|---|---|---|
| scenario_id | TEXT | PK | UUID |
| name | TEXT | UK | |
| fault_type | TEXT | | from fault taxonomy |
| seed | INTEGER | | deterministic |
| contract_id | TEXT | FK → contracts.contract_id | |
| tenant_id | TEXT | FK → tenants.tenant_id | |

### 3.10 `scenario_results`
| Column | Type | Key | Notes |
|---|---|---|---|
| result_id | TEXT | PK | UUID |
| scenario_id | TEXT | FK → fault_scenarios.scenario_id | |
| evaluation_id | TEXT | FK → evaluations.evaluation_id | |
| metrics_json | TEXT | | TPR/FPR/latency/overhead |
| created_at | TEXT | | |

### 3.11 `regressions`
| Column | Type | Key | Notes |
|---|---|---|---|
| case_id | TEXT | PK | UUID |
| source_trace_id | TEXT | FK → traces.trace_id | incident origin |
| contract_version | INTEGER | | pinned |
| cassette_hash | TEXT | | deterministic reproduction |
| expected_classification | TEXT | | from evaluation, never invented |
| generated_test | TEXT | | pytest source stub |
| created_at | TEXT | | |
| tenant_id | TEXT | FK → tenants.tenant_id | |

### 3.12 `certificates`
| Column | Type | Key | Notes |
|---|---|---|---|
| certificate_id | TEXT | PK | UUID |
| agent_version | TEXT | | release under test |
| verdict | TEXT | | pass / fail |
| metrics_json | TEXT | | TPR/FPR/latency/overhead |
| evidence_hashes | TEXT | | JSON array |
| signature | TEXT | | HMAC over canonical payload |
| created_at | TEXT | | |
| tenant_id | TEXT | FK → tenants.tenant_id | |

### 3.13 `assurance_runs`
| Column | Type | Key | Notes |
|---|---|---|---|
| run_id | TEXT | PK | UUID |
| certificate_id | TEXT | FK → certificates.certificate_id | |
| case_id | TEXT | FK → regressions.case_id | |
| passed | INTEGER | | 0/1 |
| created_at | TEXT | | |

---

## 4. v0.2 target mapping

| v0.1 table | v0.2 store | Change |
|---|---|---|
| events | ClickHouse `events` + S3 raw | partition by `tenant_id, toDate(timestamp)`; TTL 30d hot |
| traces, contracts, evaluations, tenants | PostgreSQL 16 | `JSONB` for payload/contract; RLS on `tenant_id` |
| evidence | S3 WORM | content-addressed key `tenant/date/sha256`; hash chain in Postgres |
| replay_cassettes, replay_runs | Postgres + S3 | cassette blob in S3, metadata in Postgres |
| fault_scenarios, scenario_results | Postgres | versioned corpus tables |
| regressions, certificates, assurance_runs | Postgres | derived assurance artifacts and signed reports |

**Postgres DDL notes:** `timestamptz`, `jsonb`, `uuid` or `text` IDs, `CREATE POLICY ... USING (tenant_id = current_tenant())`, `CREATE INDEX ... ON evaluations (tenant_id, false_success, created_at DESC)`.

**ClickHouse note:** `MergeTree PARTITION BY (tenant_id, toDate(timestamp)) ORDER BY (trace_id, timestamp)`; low-cardinality enum columns for `event_type`/`status`.

## 5. Object layout (S3)

```text
traceedge/{tenant_id}/raw/{yyyy-mm-dd}/{event_id}.json
traceedge/{tenant_id}/evidence/{sha256[0:2]}/{sha256}.bin
traceedge/{tenant_id}/cassettes/{cassette_id}.json
```

Objects are immutable; retention 7 years for evidence, 90 days hot for raw, legal hold flag per tenant.

## 6. Integrity rules

- Duplicate `content_hash` insert → ignore, do not overwrite.
- Evidence `prev_hash` must equal previous evidence hash for that evaluation.
- An evaluation cannot reference a contract version that does not exist.
- Verifier role has `SELECT` only on target environments; no `INSERT/UPDATE/DELETE`.
- Reprocessing creates a **new** evaluation row, never mutates an old one.
- A certificate signature must verify against its canonical payload before it is trusted.
- A regression case's `expected_classification` must come from an existing evaluation.
- An assurance run must reference a certificate that exists.

## 7. Example queries

```sql
-- false-success rate by classification
SELECT classification, COUNT(*) FILTER (WHERE false_success = 1) AS false_count,
       COUNT(*) AS total
FROM evaluations
WHERE created_at >= :since
GROUP BY classification;

-- full trace in deterministic order
SELECT event_type, status, timestamp, payload
FROM events WHERE trace_id = :trace_id
ORDER BY timestamp, event_id;

-- evidence chain check
SELECT sha256, prev_hash FROM evidence
WHERE evaluation_id = :id ORDER BY created_at;

-- latest assurance certificate for an agent
SELECT certificate_id, verdict, agent_version, created_at
FROM certificates WHERE agent_version = :version
ORDER BY created_at DESC LIMIT 1;

-- regression cases that failed the last gate
SELECT r.case_id, r.expected_classification
FROM assurance_runs a JOIN regressions r ON r.case_id = a.case_id
WHERE a.passed = 0 AND a.certificate_id = :cert;
```

## 8. Migration strategy

- `schema_version` on events; unknown versions go to dead-letter.
- v0.1 → v0.2 migration exports SQLite rows to Parquet and Postgres/ClickHouse in one idempotent job.
- Later migrations use Alembic; only additive changes without data loss are allowed in a minor version.
