# Changelog

All notable changes to TraceEdge. Format based on Keep a Changelog; versions follow semantic versioning.

## 0.3.0 - 2026-12-08

Real-data release: claim-level grounding and the first evaluation on published agent runs.

### Added
- **`traceedge.grounding`**: Evidence-Linked Trace model; claim and atom extraction (IDs, amounts, dates, numbers) that ignores intent narration and tool-call markup; `LexicalAtomVerifier` with exact, derived-arithmetic and user-stated labels; `GroundingEngine` with the temporal rule, success-claim audit against prior writes, and success-claim/action identifier mismatch; pluggable sentence scorer for NLI or LLM-judge cascades.
- **Metrics**: pass^k and pass^k per task (τ-bench definition), detector precision/recall/F1 with Wilson CIs, AUROC.
- **Adapters**: τ-bench trajectory loader (OpenAI- and Anthropic-style tool calls); `events_to_trace` for native `AgentEvent`s.
- **CLI**: `traceedge ground` — grounding over recorded traces, JSON reports, exit 2 on gated flags (real CI gate).
- **Experiment**: `benchmark/real_tau.py` over 1,980 published τ-bench runs, with failure-mode breakdown, contract attribution and a 100-row audit sample for human labelling.
- **Review**: `docs/REVIEW.md`.

### Fixed
- Docs claimed `traceedge demo` exits non-zero on a false success; it exits 0 when it catches one. Docs corrected; `ground` provides the gate.
- Inconsistent test counts, dashboard status and milestone windows across README, ROADMAP and CHANGELOG.

### Quality
- 82 tests pass; 10 Docker-only integration tests skip without the stack. The provider-import guard now covers `grounding/`.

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
- 60 tests passing plus 10 Docker-only integration tests (run against the live stack).
- Stability gate: 8/8 checks on repeat runs.

## 0.1.0 - 2026-12-08

### Added
- Core event model, trace/span context propagation, deny-by-default redaction, SQLite storage, collector and tracer.
- Ground-truth evaluator detecting unsupported success claims.
- Cassette replay, attribution baseline, PRD/HLD/LLD/DB/tech-stack documents and architecture diagrams.
