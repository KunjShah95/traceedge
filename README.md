# TraceEdge

**Evidence-grounded reliability and observability for autonomous AI agents.**

TraceEdge is a framework-agnostic SDK and assurance layer for agent runs. It traces what an agent *did*, verifies what it *claims* against environment-derived evidence, attributes failures to the right span, replays the run deterministically, and turns every incident into a signed regression test plus an auditable assurance certificate.

> An agent's success claim is admissible only when an independent, environment-derived artifact supports it.

---

## Why

Agents often report success while the environment says otherwise. TraceEdge treats a success claim as a hypothesis: it is accepted only when a read-only verifier can confirm it from tool outputs, state changes, or other evidence captured in the trace. When it cannot, the run is flagged as `unsupported_success_claim`, the failing span is identified, and the incident is compiled into a regression that must pass before the next release.

## Features

- **Tracing SDK** — OTel-style events, spans, async context propagation, and deny-by-default redaction.
- **Evidence hashing** — every artifact is stored with a content hash so claims can be checked later.
- **Read-only verifier** — runs with a separate identity and never mutates the agent's environment.
- **Claim ladder** — structured claims first, then a parser, then keyword fallback.
- **Attribution** — pinpoints the verdict to cited spans (`tool_fault` with evidence).
- **Typed fault injection** — 7 fault classes (including `timeout`) for controlled experiments.
- **Deterministic replay** — cassette-based replay plus counterfactual runs that flip the verdict.
- **Regression compiler** — incident → reproducible regression test.
- **Signed certificates** — HMAC-signed assurance certificates with tamper detection.
- **CI gate** — CLI exit code fails the build on a false success.
- **Scale stack** — ClickHouse hot store, Postgres metadata, S3 WORM evidence, Redpanda log, OTel export.
- **Read-only dashboard** — static HTML report and `traceedge serve`.

## Architecture

```text
src/traceedge/
├── events.py, context.py       # events, spans, async context
├── redaction.py                # deny-by-default redaction
├── storage.py                  # SQLite storage + evidence hashes
├── storage_backends.py         # ClickHouse / S3 / Postgres backends
├── collector.py, tracer.py     # collection and tracing
├── evaluator.py                # verdict + confidence
├── verifier.py                 # read-only claim verification
├── contracts.py                # YAML contract DSL
├── attribution.py              # cited-span failure attribution
├── replay.py                   # cassette replay + counterfactual
├── fault_injection.py          # 7 typed faults
├── compiler.py                 # incident → regression compiler
├── assurance.py                # signed certificates
├── dashboard.py                # read-only HTML report
├── cli.py                      # traceedge command
├── agents/                     # custom agent implementations
└── adapters/                   # LangGraph, custom, local model (Ollama)
```

Core code has no provider SDK imports (enforced by a CI guard). Adapters are optional and isolated.

## Quick start

Requires Python 3.11+ (3.13 recommended) and [uv](https://docs.astral.sh/uv/).

```powershell
uv venv .venv --python 3.13
uv pip install --python ".venv\Scripts\python.exe" -r requirements.txt -e .
```

Or with pip:

```bash
pip install -e .
```

> `.venv` hi use karein, global Python install se bachne ke liye. Generated `.db` and cache files are gitignored.

## CLI

```powershell
traceedge doctor        # check the local environment
traceedge demo          # run the end-to-end assurance demo (non-zero on false success)
traceedge attribute     # attribute a failure to cited spans
traceedge benchmark     # run the built-in scenario benchmark
traceedge external      # run the external format-compatible benchmark
traceedge inject --fault timeout
traceedge verify        # verify a run against its contract
traceedge serve         # serve the read-only dashboard
```

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe scripts/verify_m2.py
```

## Scale stack (optional, needs Docker Desktop)

```powershell
cd deploy
docker compose up -d
cd ..
.\.venv\Scripts\python.exe -m pytest tests/test_scale_integration.py -v
```

See [deploy/README.md](deploy/README.md) for the service map and WORM evidence bucket.

## Results

| Experiment | Result |
|---|---|
| Built-in benchmark (20 scenarios) | TPR 1.0, FPR 0.0 |
| Experiments (50 scenarios) | TPR 1.0 [0.9011–1.0], FPR 0.0 [0–0.2039], per-fault breakdown, ablations |
| External benchmark (12 cases) | 100% label agreement |
| Local model claim parser (Ollama `qwen2.5:0.5b`) | 12/12 agreement |
| Scale integration | ClickHouse roundtrip, Postgres RLS isolation, S3 evidence roundtrip |

These are synthetic and format-compatible benchmarks, not claims about production agents.

## Documentation

- [ROADMAP](ROADMAP.md) — one-page status: done, partial, planned, future.
- [PRD](docs/PRD.md) — scope, requirements, milestones, change control. **Start here.**
- [HLD](docs/HLD.md) — architecture, system design, reliability, sellability.
- [LLD](docs/LLD.md) — package structure, interfaces, module behaviour.
- [DB design](docs/DB_DESIGN.md) — v0.1 schema and v0.2 target mapping.
- [Tech stack](docs/TECH_STACK.md) — choices, exclusions, CI and change rules.
- [ADR log](docs/ADR.md) — architectural decision records.
- [Architecture diagram](.archify/architecture-traceedge-hld-20261208-071528/traceedge-hld.html) — interactive component and trust-boundary view.
- [ERD](.archify/erd-traceedge-db-20261208-074700/traceedge-db.html) — 13-table schema including regressions and certificates.
- [External sources](docs/SOURCES.md) — benchmark repos and papers, license-aware.

## Status

| Item | State |
|---|---|
| M1 vertical slice | Done |
| M2 assurance loop | Done |
| M3 stability gate | Done |
| M4 scale hardening | Done — live Docker stack verified |
| M5 experiments + paper | Partial — 50 scenarios, CIs, ablations, RQ5 overhead done; paper draft at `docs/paper/traceedge-paper.md` |
| M6 dashboard + release | Done — read-only dashboard; SDK **0.2.0** tagged `v0.2.0` (design-partner feedback pending) |
| M7 fine-tuning | Future, not committed |

70 tests passing in an isolated `uv` virtual environment.

RQ5 overhead (this laptop): trace 0.61 ms/run, trace+verify 0.67 ms/run, full SQLite pipeline 71 ms/run, ~6.5k trace events/s. See `benchmark/results/overhead.json`.

## Contributing

Add a change request to the table in [docs/PRD.md](docs/PRD.md#10-change-management), assess impact, then update the PRD, HLD, ADR log, and diagram as needed. Do not weaken a phase exit criterion silently.
