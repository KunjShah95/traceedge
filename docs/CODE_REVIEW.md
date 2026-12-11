# Codebase Review

**Date:** 2026-12-11 · **Scope:** `src/traceedge` (36 modules, ~147 KB), tests, storage and CLI boundaries
**Method:** full read of the trust-boundary modules (storage, guard, verifier, assurance, contracts, redaction, dashboard, OTel export), pattern sweep for injection/races/resource bugs, full test suite before and after.

## Verdict

The architecture is sound and unusually honest for a research framework: environment-derived truth is separated from model self-report, the verifier has its own read-only identity, evidence is content-addressed, and results carry provenance. The main risks are not design flaws but **trust-boundary hygiene** and **soundness details**:

1. External strings reached filesystem paths and a SQL query without validation.
2. One shared SQLite connection was used from many threads without a lock.
3. A remote OTLP collector could silently receive plaintext traces.
4. The dashboard server exposed the whole working directory, not just the report.
5. Postgres transactions were not rolled back after an error.
6. The success audit treats "no tool result observed" as a successful write, which can inflate pass rates.

## Findings

| # | Severity | Finding | Status |
|---|---|---|---|
| 1 | High | `evidence_key()` interpolated `tenant_id`/`digest` into a filesystem path: `../` escaped the evidence root (read and write). | Fixed |
| 2 | High | ClickHouse `get_trace()` interpolated `trace_id` into SQL with a hand-rolled escaper. | Fixed |
| 3 | High | `SQLiteStorage` shares one connection across threads (`check_same_thread=False`) with no lock; interleaved transactions can lose writes. | Fixed |
| 4 | High | OTLP exporter used `insecure=True` for every endpoint, including remote collectors. | Fixed |
| 5 | Medium | `traceedge serve --dir .` served every file in the tree (databases, `.env`, `.git`) on localhost. | Fixed |
| 6 | Medium | `PostgresMetadataStore` left an aborted transaction open when a statement failed; every later call then failed. | Fixed |
| 7 | Medium | Contract paths with list indexes (`items[0]`) were parsed but never resolved against lists. | Fixed |
| 8 | Medium | Redaction left dictionary **keys** untouched, had no depth bound, and silently defaulted to the public `dev-key`. | Fixed |
| 9 | Medium | `GroundingEngine._audit()` counts a write with `ok=None` ("no result observed") as succeeded, so a write that never returned can confirm a success claim. | Fixed |
| 10 | Medium | Keyword claim extraction matches negated phrases ("the task was **not** created successfully") as success claims. | Fixed |
| 11 | Medium | Certificate signatures are HMAC with one opaque key: no key id, rotation, expiry or revocation. | Fixed for key ids + Ed25519; expiry/revocation open |
| 12 | Medium | Postgres RLS depends on a session-level `set_config`; a pooled/reused connection can carry another tenant's setting. | Fixed |
| 13 | Low | `ReadOnlyVerifier` checks the probe budget after the work and snapshots only `read_state()`/`tasks`; a mutation elsewhere is invisible. | Open |
| 14 | Low | SQLite and ClickHouse reads are not tenant-scoped; a known trace id crosses tenants. | Fixed |
| 15 | Low | `WriteGuard` is not thread-safe; `_user_named` trusts any argument string that appears anywhere in user text. | Thread-safe fixed; `_user_named` semantics open |
| 16 | Low | `ReplayEngine.counterfactual()` is a stub (`original="injected_fault"`); only `CounterfactualRunner` re-runs anything. | Open |
| 17 | Low | No `LICENSE` file; `pyproject.toml` has no readme/license/classifiers. | Open — owner decision |
| 18 | Low | SQLite commits once per event (fsync per event) and `LocalEvidenceStore` flushes without `fsync`. | Open — performance/durability trade-off |
| 19 | High | `run_agent_demo` signed and verified certificates with the public constant `"dev-key"`, so every demo certificate was forgeable. | Fixed |
| 20 | Medium | `@instrument` closed the trace before an async function ran (the wrapper was synchronous). | Fixed |
| 21 | Medium | `events_to_trace` paired tool results in LIFO order, so parallel calls got each other's ok/error. | Fixed |
| 22 | Medium | `detector_metrics` returned `None` for F1 when precision or recall was 0, zipped mismatched sequences silently, and `auroc` was O(n²). | Fixed |
| 23 | Low | The AgentDojo loader assumed a string `function`; dict-shaped calls lost their name and arguments. | Fixed |
| 24 | Medium | `TaskEnvironment.read_state()` hides `shadow`, so the `partial_write` fault is invisible to the verifier. | Open |
| 25 | Low | `duplicate_effect` adds a second task, but a single-task contract cannot express "exactly one", so duplicates go undetected. | Open |
| 26 | Low | The real-run loaders abort on one malformed file; there is no per-file error accounting. | Open |
| 27 | Low | `_contract(task_id)` interpolates the task id into contract expressions without escaping; `]` or a quote breaks the grammar. | Open |
| 28 | Low | Attribution confidences are fixed constants, not calibrated probabilities. | Open |
| 29 | Low | `extract_claims` is deliberately conservative: a sentence mixing success and failure is not counted as a success claim. | By design |
| 30 | Low | `run_agent_demo` does not close storage on an exception path. | Open |

## What was fixed, and how

- **Evidence paths (#1):** tenant ids must match `[A-Za-z0-9][A-Za-z0-9._-]{0,63}` with no `..`; digests must be 64 lowercase hex characters. Local writes now use exclusive create (`xb`), so two writers cannot interleave on the same digest.
- **ClickHouse (#2):** trace ids must match `[A-Za-z0-9][A-Za-z0-9._:-]{0,127}`; invalid ids raise before a query is built.
- **SQLite (#3):** a re-entrant lock serialises every public method; the store is also a context manager.
- **OTLP (#4):** TLS is disabled only for explicit `http://` endpoints or loopback hosts without a scheme.
- **Dashboard (#5):** only report-like suffixes are served, dotfiles are denied, directory listings are disabled, and `/` maps to the report.
- **Postgres (#6):** every transaction rolls back on failure before re-raising.
- **Contracts (#7):** `[n]` tokens now index lists and tuples, including negative indexes.
- **Redaction (#8):** keys are redacted like values, recursion is bounded at 64 levels, and using the development key raises a `RuntimeWarning`.
- **Certificate key (#19):** the demo uses `certificate_key`, `TRACEEDGE_CERT_KEY` or an ephemeral per-run secret instead of the public constant.
- **Async instrumentation (#20):** `@instrument` detects coroutine functions and awaits them inside the trace.
- **Parallel tool results (#21):** results are matched to calls by `call_id`/`tool_call_id`/`id`, falling back to the most recent open call.
- **Metrics (#22):** F1 is `0.0` when precision and recall are both zero, mismatched sequences raise, and AUROC uses average ranks in O(n log n).
- **AgentDojo calls (#23):** dict-shaped `function` entries keep their name and arguments.
- **Success audit (#9):** a write counts only when `ok is True`; an unobserved result now fails closed.
- **Negated claims (#10):** the keyword extractor ignores a phrase negated in its own clause and still finds an unnegated later occurrence.
- **Evaluator version:** one constant (`EVALUATOR_VERSION = "0.5.0"`) is used by the evaluator, CLI and benchmark runners instead of three hardcoded values.
- **Regeneration:** the real-run analysis was rerun against pinned upstream commits and reproduces the published pooled metrics (see `benchmark/results/reproducibility.json`); the synthetic experiments were rerun with the new evaluator.
- **Tenant isolation (#14):** one shared `validate_tenant_id` guards events, SQLite, ClickHouse, Postgres and evidence keys; SQLite/ClickHouse stores reject events from another tenant and scope reads by tenant.
- **WriteGuard policy + tiers (#15):** `WritePolicy` (allowed tools/domains, forbidden keys/tools, amount limit) blocks regardless of provenance; risk tiers make `confirm` mode ask only for high-risk writes; the guard is lock-protected. RQ8 replay in `benchmark/policy_guard_replay.py`.

Regression tests live in `tests/test_hardening.py` and `tests/test_storage_backends.py`.

## Recommended next steps, in order

1. **Regenerate research outputs before changing engine semantics.** Fix #9 and #10 behind an evaluator version bump, rerun the benchmarks, and update every published number in one commit. Do not mix semantic changes with cleanup.
2. **Make the verifier's contract explicit.** Preempt the probe budget (thread/timeout or a probe API with its own limit) and document exactly what is snapshotted; or take a full process-level snapshot in the replay environment.
3. **Finish the certificate chain.** Ed25519 with key ids is in place; an expiry and a revocation list are still missing.
4. **Tenant isolation — done.** SQLite/ClickHouse stores reject cross-tenant events and scope reads by tenant; Postgres uses per-transaction `SET LOCAL` (#12). All covered by tests, including a tenant-A-cannot-read-tenant-B case.
5. **Add static analysis to CI.** `ruff` plus `mypy --strict` on the core modules would have caught several of these before review.
6. **Resolve licensing.** The repo is private and the upstream corpora are MIT, but local files have no licence and there is no `LICENSE` file.

## Architecture notes

- Keep the core dependency-free boundary; it is enforced by `tests/test_core_boundary.py` and is the project's main portability asset.
- Prefer explicit capability objects (`VerifierIdentity`, `Transport`) over monkeypatching in tests; the existing seams are good.
- Every persisted artifact should carry a schema version and a content hash. Most already do; the evidence store and the certificate should follow.
