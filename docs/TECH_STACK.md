# TraceEdge — Finalized Tech Stack

**Status:** Finalized for v0.1 · **Version:** 0.2-TECH (Assurance Loop) · **Date:** 2026-12-08
**Related:** [PRD](PRD.md) · [HLD](HLD.md) · [LLD](LLD.md) · [DB design](DB_DESIGN.md)

---

## 1. Final stack

| Layer | Choice | Version line | Why | Phase |
|---|---|---|---|---|
| Language | Python | 3.11+ (3.12 dev) | type hints, `contextvars`, fast iteration | M0+ |
| Package/build | setuptools + `src/` layout, `pip install -e .` | setuptools ≥68 | tests import installed package | M0+ |
| Data validation | Pydantic | ≥2.0 | event/contract schema, strict typing | M0+ |
| Telemetry API | OpenTelemetry API + SDK | 1.x | GenAI semconv, ecosystem alignment | M0+ |
| Transport | OTLP/gRPC | OTel default | collector ingest | M1+ |
| Collector | OTel Collector | latest stable | redaction, batch, sampling, fanout | M3 |
| Local storage | SQLite (WAL) | stdlib `sqlite3` | zero infra, offline prototype | M1–M2 |
| Metadata DB | PostgreSQL | 16 | contracts, evaluations, RBAC, RLS | M4 |
| Hot analytics | ClickHouse | 24.x | time-series traces/spans | M4 |
| Object/evidence | S3-compatible (MinIO local) | — | WORM, content-addressed evidence | M4 |
| Durable log | Redpanda (Kafka-compatible) | latest stable | at-least-once ingest | M4 |
| API | FastAPI + Uvicorn | current stable | read-only query API | M5 |
| CLI | Typer + Rich | current stable | local dev and benchmark commands | M1+ |
| Contract format | YAML | 1.2 | reviewable, declarative | M2 |
| Assurance signing | HMAC-SHA256 (stdlib `hmac`) | — | tamper-evident certificate, no new dependency | M2 |
| CI gate | GitHub Actions + CLI exit code | — | release decision tied to evidence | M2 |
| Local model runtime | Ollama (HTTP API) | existing local install | claim parsing with no data egress | P5 |
| Local parser model | `qwen2.5:0.5b` | pinned | fast structured claim JSON | P5 |
| External case format | JSONL | — | normalized τ-bench/BFCL/AgentDojo/xLAM import | P5 |
| Claim parser | local small model / deterministic parser | pinned | air-gap compatible | M2 |
| LLM framework adapters | LangGraph, OpenAI Agents SDK | pinned | conformance suite | M2–M3 |
| Testing | pytest + httpx | pytest 8.x | unit/integration/API tests | M1+ |
| Quality | ruff, mypy, pre-commit | current | lint, type check, hooks | M1+ |
| CI | GitHub Actions | — | tests, lint, coverage, CI guard | M1+ |
| Packaging/artifacts | Docker, SBOM, signed images | — | on-prem/air-gapped delivery | M5+ |
| Migrations | Alembic | current | additive schema changes | M4+ |

## 2. Local (v0.1) vs target (v0.2)

| Concern | Local v0.1 | Target v0.2 |
|---|---|---|
| Storage | SQLite file | Postgres + ClickHouse + S3 |
| Queue | in-process | Redpanda |
| Collector | direct SDK → SQLite | OTel Collector → queue |
| Verifier | mock environment | separate identity + network policy |
| Redaction | SDK-side | SDK + collector |
| Tenancy | `tenant_id = "default"` | RLS + per-tenant keys |

## 3. Explicitly excluded (and why)

| Technology | Reason |
|---|---|
| Redis | Not needed before idempotency/dedup load exists; add in M4 only if measured. |
| Kubernetes | Distributed orchestration is not a research contribution; containers suffice. |
| PostgreSQL in M1 | Violates "zero infra local mode". |
| Custom event wire format | OTel already solves it; custom schema would fork the ecosystem. |
| Hosted LLM judge for ground truth | Claim parsing only; never truth. Local parser keeps air-gap option. |
| Distributed tracing backend (Jaeger/Tempo) | Consumed via OTel; not built. |
| Vector DB / embeddings | No semantic-search requirement in v0.x. |

## 4. Dev tooling

- `pyproject.toml` pins all runtime deps; `requirements.txt` generated via `pip freeze` for reproducibility.
- `ruff` for lint/format, `mypy --strict` for core modules, `pytest --cov` for coverage.
- `pre-commit` hooks: ruff, mypy, CI guard (no provider imports in core).
- Test fixtures: in-memory `TaskEnvironment`, mock verifier, seeded cassette fixtures.

## 5. CI pipeline

1. `ruff check` + `ruff format --check`
2. `mypy src/traceedge/core` (strict)
3. CI guard: grep provider imports outside `adapters/`
4. `pytest -v --cov`
5. Conformance suite for adapters
6. Build wheel; `pip install` in clean env and run smoke example
7. Reproducibility manifest check for benchmark runs (M4+)

## 6. Rule for adding technology

A new dependency must answer all four:
1. Which requirement (FR/NFR) does it satisfy?
2. Which existing component could do it and why is it insufficient?
3. Does it break local/offline mode or air-gap?
4. What is the exit criterion to remove it again?

If any answer is weak, defer. Every accepted addition updates this document and the PRD change log.

## 7. Future fine-tuning stack (post-stabilization, not committed)

| Layer | Candidate | Reason |
|---|---|---|
| Corpus | licensed benchmark rows + de-identified TraceEdge incident traces | goal-state labels, no LLM judge as truth |
| Base model | Qwen2.5-1.5B or LiquidAI LFM3-1.7B | fits RTX 4060 8GB with QLoRA |
| Training | LoRA/QLoRA via PEFT + bitsandbytes + transformers | small adapter, frozen base |
| Evaluation | held-out benchmark splits + TraceEdge regression suite | release gate on TPR/FPR/replay fidelity |
| Manifest | dataset hashes, seed, adapter hash, evaluator version | reproducibility |

Nothing here is installed or trained in v0.x. `torch`, `transformers` and `datasets` are intentionally absent from the core environment.
