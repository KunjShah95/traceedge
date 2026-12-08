# Changelog

All notable changes to TraceEdge. Format based on Keep a Changelog; versions follow semantic versioning.

## 0.2.0 - 2026-12-08

Assurance Loop release: from observing agent runs to certifying releases.

### Added
- **Assurance Loop**: `IncidentCompiler` (incident → regression case + runnable pytest stub), HMAC-signed `AssuranceCertificate`, and the release gate.
- **Outcome Contract DSL**: versioned YAML contracts, sandboxed expression interpreter, `{target}` substitution.
- **Read-only verifier** with a separate identity, probe budget and mutation detection.
- **Attribution engine**: failure classes (`tool_fault`, `planning_error`, `verification_error`, `recovery_error`, `hallucinated_effect`, `state_corruption`) with cited span IDs.
- **Typed fault injection**: timeout, rate limit, malformed payload, partial write, duplicate effect, silent 4xx, state drift.
- **Counterfactual runner**: re-runs a scenario with exactly one variable changed.
- **CLI**: `doctor`, `verify`, `demo`, `attribute`, `benchmark`, `external`, `inject`, `report`, `serve`, `--version`.
- **Real custom agent** (`CustomTaskAgent`, `TaskEnvironment`) plus a LangGraph adapter and decorator instrumentation.
- **External benchmark adapter** and **local Ollama claim parser** (`qwen2.5:0.5b`), with 100% label agreement on 12 synthetic format-compatible cases.
- **Scale backends**: `ClickHouseStorage`, `S3EvidenceStore`, `LocalEvidenceStore`, `PostgresMetadataStore` with row-level security; OTel attribute export; SQLite corpus migration.
- **Deployable stack** (`deploy/`): OTel Collector, Redpanda, ClickHouse, PostgreSQL, SeaweedFS.
- **Read-only dashboard**: self-contained HTML report and a stdlib HTTP server that rejects writes.
- **Experiments (M5)**: 50-scenario corpus, Wilson confidence intervals, per-fault breakdown, claim-mode ablations.
- **RQ5 overhead measurement**: per-stage latency and trace-event throughput.

### Changed
- Collector no longer mutates caller events; timestamps are stored in UTC.
- Postgres host port is 55432 to avoid a native host Postgres.

### Quality
- 69 tests passing, including 10 live integration tests against the Docker stack.
- Stability gate: 8/8 checks on repeat runs.

## 0.1.0 - 2026-12-08

### Added
- Core event model, trace/span context propagation, deny-by-default redaction, SQLite storage, collector and tracer.
- Ground-truth evaluator detecting unsupported success claims.
- Cassette replay, attribution baseline, PRD/HLD/LLD/DB/tech-stack documents and architecture diagrams.
