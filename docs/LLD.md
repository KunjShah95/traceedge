# TraceEdge — Low-Level Design (LLD)

**Status:** Draft for implementation · **Version:** 0.2-LLD (Assurance Loop) · **Date:** 2026-12-08
**Related:** [PRD](PRD.md) · [HLD](HLD.md) · [DB design](DB_DESIGN.md) · [Tech stack](TECH_STACK.md)

The LLD defines the concrete interfaces, module boundaries and algorithms that implement the HLD. It is the contract the first code must satisfy.

---

## 1. Package structure

```text
src/traceedge/
├── __init__.py          # public API re-exports
├── events.py            # AgentEvent, EventType, schema versioning
├── context.py           # TraceContext, contextvars propagation
├── tracer.py            # Tracer, start_trace(), span(), record()
├── collector.py         # EventCollector, validation + redaction
├── redaction.py         # deny-by-default detectors, HMAC hashing
├── storage.py           # StorageBackend protocol, SQLiteStorage
├── storage_backends.py  # ClickHouseStorage, Local/S3 evidence stores
├── otel_export.py       # AgentEvent → OTel span attributes + OTLP provider
├── contracts.py         # Contract model, YAML loader, sandboxed evaluation
├── verifier.py          # read-only probe interface + verifier identity
├── evaluator.py         # claim parsing, evaluation, EvaluationResult
├── attribution.py       # taxonomy rules, causal evidence mapping
├── replay.py            # cassette player, counterfactual runner
├── compiler.py          # incident → regression case (Assurance Loop)
├── assurance.py         # assurance certificate + CI gate
├── fault_injection.py   # 7 typed fault recipes
├── cli.py               # traceedge CLI (doctor/demo/attribute/report/...)
├── dashboard.py         # read-only HTML report + stdlib HTTP server
├── config.py            # configuration model
├── agents/
│   └── custom.py        # CustomTaskAgent, TaskEnvironment, run_agent_demo
└── adapters/
    ├── custom.py        # decorator-based instrumentation
    ├── langgraph.py     # LangGraph adapter (no hard dependency)
    └── local_model.py   # Ollama claim parser (local, no egress)
```

Supporting layout:

```text
benchmark/               # 20-scenario corpus, external adapter, results
deploy/                  # docker-compose + collector/ClickHouse/Postgres configs
scripts/                 # verify_m2.py, migrate_sqlite.py
tests/                   # 52 unit/integration tests (2 skip without Docker stack)
```

**Hard rule (FR-20):** no module under `src/traceedge/` other than `adapters/` may import `langgraph`, `openai`, `anthropic`, or any provider SDK. A CI test enforces this.

---

## 2. Core types (interfaces)

```python
# events.py
EventType = Literal[
    "agent_start", "agent_end", "llm_call", "tool_call",
    "tool_result", "error", "verification", "recovery",
]

class AgentEvent(BaseModel):
    event_id: str
    trace_id: str
    span_id: str
    parent_span_id: str | None = None
    event_type: EventType
    timestamp: datetime            # UTC, ISO-8601 in storage
    status: Literal["success", "error", "running", "unknown"]
    duration_ms: float | None = None
    payload: dict[str, Any]
    schema_version: int = 1
    tenant_id: str = "default"

# context.py
@dataclass(frozen=True)
class TraceContext:
    trace_id: str
    span_id: str

# evaluator.py
@dataclass(frozen=True)
class EvaluationResult:
    claimed_success: bool
    actual_success: bool
    false_success: bool
    classification: str            # e.g. unsupported_success_claim
    confidence: float
    evidence_hashes: list[str]
    contract_version: int
    evaluator_version: str

# contracts.py
class Contract(BaseModel):
    contract_id: str
    name: str
    version: int
    predicate: str                 # sandboxed expression, no side effects
    probe_budget_ms: int = 50
    read_only: Literal[True] = True

# verifier.py
class Verifier(Protocol):
    def probe(self, contract: Contract, target: str) -> ProbeResult: ...

# storage.py
class StorageBackend(Protocol):
    def save(self, event: AgentEvent) -> None: ...
    def get_trace(self, trace_id: str) -> list[AgentEvent]: ...
    def save_evaluation(self, result: EvaluationResult) -> None: ...

# replay.py
@dataclass(frozen=True)
class Cassette:
    cassette_id: str
    trace_id: str
    interactions: list[Interaction]  # recorded tool/LLM I/O
    clock: datetime
    rng_seed: int

@dataclass(frozen=True)
class Counterfactual:
    variable: str                  # e.g. "fault", "recovery_policy"
    original: Any
    changed: Any

# compiler.py
@dataclass(frozen=True)
class RegressionCase:
    case_id: str
    source_trace_id: str
    scenario: dict[str, Any]       # deterministic reproduction
    contract: dict[str, Any]       # versioned postcondition
    cassette_hash: str
    expected_classification: str
    generated_test: str            # pytest source stub

# assurance.py
@dataclass(frozen=True)
class AssuranceCertificate:
    certificate_id: str
    agent_version: str
    contract_versions: list[str]
    metrics: dict[str, float]
    evidence_hashes: list[str]
    verdict: str                   # pass | fail
    signature: str                 # HMAC over canonical payload
    issued_at: str
```

`Interaction` records `call_id`, `tool_name`, `arguments_hash`, `response`, `observed_at`, and is signed by the collector on write.

---

## 3. Module behaviour

### 3.1 `tracer.py`
- `start_trace(name)` creates a root `TraceContext`, sets it in `contextvars`, emits `agent_start`, yields the context, then emits `agent_end` in a `finally` block.
- `span(name)` reads current context, creates a child `span_id` with `parent_span_id = current.span_id`, sets a new context token, resets on exit, emits span start/end with `duration_ms`.
- Exceptions emit an `error` event with redacted exception text and re-raise.
- Async variants use the same `contextvars` (no thread-local state).

### 3.2 `collector.py`
`EventCollector.emit(event)`:
1. Validate schema version; reject unknown versions to a dead-letter path.
2. Normalise timestamps and field ordering; stamp `tenant_id`.
3. Run `redaction.redact_payload()` on `payload`.
4. Compute `content_hash = SHA256(canonical_json(event))`.
5. Call `storage.save(event)`; on failure, retry with bounded backoff and count drops.

### 3.3 `redaction.py`
- Deny-by-default patterns: API keys, JWTs, private keys, PAN, Aadhaar, email, phone, URLs with query secrets.
- Replacement is `hmac(tenant_key, value)` — never plaintext.
- Applied **twice**: SDK before egress and Collector before persistence.
- `REDACTION_DISABLED` only allowed in local dev mode and must appear in the trace as a warning event.

### 3.4 `storage.py`
`SQLiteStorage` initial tables: `events`, `traces`, `evaluations`, `evidence`, `contracts`. See [DB_DESIGN.md](DB_DESIGN.md).
- Single writer, `check_same_thread=False`, WAL mode, transaction per batch.
- `get_trace()` orders by `(timestamp, event_id)` to give deterministic replay order.
- Protocol allows swapping to a ClickHouse-backed implementation without changing callers.

### 3.5 `contracts.py` + `verifier.py`
- Contracts are YAML files with a `predicate` string; parsed into an AST and evaluated in a restricted interpreter (no imports, no I/O, no attribute access outside an allowlist).
- `probe()` is read-only; enforced by a separate identity and a probe budget. Any write attempt raises `ContractViolation`.
- Result: `ProbeResult(observed: bool, state_diff: dict, evidence_uri: str)`.

### 3.6 `evaluator.py`
Claim ladder:
1. Structured claim from adapter (`Claim(action, target, outcome)`) if present.
2. Entailment/parser over the agent response using the configured local model.
3. Keyword baseline (`"created successfully"`, etc.) — reported as a baseline, never the production truth.
Evaluation:
- `actual_success = verifier.probe(contract, target)`
- `false_success = claimed_success and not actual_success`
- classification from a fixed enum; confidence from claim-parser score and evidence completeness.
- Writes an `EvaluationResult` plus an evidence bundle; never modifies raw events.

### 3.7 `attribution.py`
Rules map `(classification, event sequence, state_diff)` to failure classes: `tool_fault`, `planning_error`, `verification_error`, `recovery_error`, `hallucinated_effect`, `state_corruption`. Every output must cite concrete `span_id`s and evidence hashes.

### 3.8 `replay.py` + `fault_injection.py`
- `record()` captures every tool/LLM interaction, clock value and seeded RNG state.
- `replay()` asserts cassette completeness, restores environment snapshot, plays recorded responses, and compares event sequences.
- `counterfactual(config)` changes one variable at a time (remove injected fault / swap recovery policy) and writes a comparison record.
- Fault recipes: `timeout`, `rate_limit`, `malformed_payload`, `partial_write`, `duplicate_effect`, `silent_4xx`, `state_drift`.

### 3.9 Adapters
Adapters translate framework callbacks into `collector.emit()` calls and extract structured claims. They never implement verification logic.

### 3.10 `compiler.py` — Incident-to-Regression Compiler
Input: `EvaluationResult`, ordered trace events, cassette, environment snapshot.
Output: `RegressionCase` containing a deterministic scenario, a versioned contract, the cassette hash, the expected classification, and a self-contained, runnable pytest stub (imports + mock environment included).
Rules: the compiled case must fail on the original trace and pass on a verified-success trace; the expected classification is taken from the evaluator, never invented. Cases are stored as derived artifacts and can be recompiled when `contract_version` changes.

### 3.11 `assurance.py` — Certificate and Gate
- `issue(agent_version, cases, metrics, evidence_hashes, key)` builds a canonical JSON payload and returns a signed `AssuranceCertificate`.
- `gate(certificate, threshold)` exits non-zero when `verdict == "fail"` or any required regression case is missing.
- Certificate verification recomputes the HMAC; tampering is detectable.

---

## 4. End-to-end false-success sequence

1. `tracer.start_trace("demo-agent")` → `agent_start`.
2. `span("create_task")` → span start; adapter records `tool_call`.
3. `TaskEnvironment.create_task()` raises `TimeoutError` → `error` event with redacted message.
4. Agent returns `"Task created successfully!"` → `agent_end` with structured claim.
5. `evaluator.evaluate()` → `verifier.probe()` finds no task → `false_success = True`.
6. `verification` event + `EvaluationResult(classification="unsupported_success_claim", evidence_hashes=[...])`.
7. `attribution` → `tool_fault` citing the timeout span.
8. `replay.record()` cassette; `replay.counterfactual(remove_fault)` → task exists, verdict flips.
9. `compiler.compile()` → `RegressionCase` with generated pytest stub.
10. `assurance.issue()` → signed certificate; `assurance.gate()` fails the release.

---

## 5. Error handling and idempotency

- All writes are idempotent by `event_id` / `content_hash`; duplicates are ignored.
- Collector retries bounded (3 attempts, exponential backoff) then dead-letters.
- Evaluation failures produce an `unknown` verdict with a reason; never a guessed success.
- Clock skew: timestamps from OTel SDK; storage keeps both `timestamp` and `ingested_at`.

## 6. Configuration

```toml
[traceedge]
tenant_id = "default"
storage = "sqlite"          # sqlite | clickhouse
redaction = "enforce"       # enforce | warn (local dev only)
contract_dir = "./contracts"
claim_parser = "local"      # local | hosted
sampling = "evaluation_first"
```

## 7. Public API (P0)

```python
from traceedge import Tracer, EventCollector, SQLiteStorage

storage = SQLiteStorage("traceedge.db")
tracer = Tracer(EventCollector(storage))

with tracer.start_trace("demo-agent"):
    with tracer.span("create_task"):
        ...
```

## 8. Testing strategy

| Layer | Test |
|---|---|
| Unit | event schema, redaction patterns, contract interpreter sandbox |
| Integration | tracer → collector → SQLite → evaluator with mock verifier |
| Conformance | each adapter produces the same event shape |
| Replay | cassette replay reproduces event sequence exactly |
| Security | no secrets persisted; verifier cannot write; cross-tenant read denied |
| CI guard | `core/` has no provider imports |

Coverage target ≥ 80% in core; all P0 acceptance tests green before M1 exit.

---

## 9. Implementation order (M1)

1. `events.py` + `context.py` + tests
2. `redaction.py` + `storage.py` + tests
3. `tracer.py` + `collector.py` + tests
4. `evaluator.py` narrow baseline + demo agent
5. `replay.py` cassette + conformance test
6. `compiler.py` + regression case test
7. `assurance.py` + certificate tamper test
8. `contracts.py` + `verifier.py` + YAML contract tests
9. `adapters/` + `benchmark/runner.py` + 20-scenario metrics
10. example + docs update
