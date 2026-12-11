# TraceEdge SDK Plan

**Status:** plan · **Owner:** Kunj · **Updated:** 2026-12-11
**Parents:** [ROADMAP](ROADMAP.md) · [PRD](PRD.md) · [HLD](HLD.md) · [LLD](LLD.md) · [ML Plan](ML_PLAN.md)
**Current shipped version:** 0.4.0 (`pyproject.toml`, GitHub releases v0.2.0–v0.4.0)

The goal of this plan: turn the research-grade 0.4.0 codebase into a boring, trustworthy SDK that a design partner can pin in production — stable surface, honest versioning, audited security defaults, and release evidence attached to every tag. Each phase ships an artifact with an exit check, mirroring the ML Plan style.

---

## 1. Positioning

> **The model reports. The environment decides.**

TraceEdge is not another transcript judge. The SDK sells three things, in order:

1. **Outcome contracts** — verify an agent run against what actually changed in the world, field by field, with a read-only verifier (`Contract`, `ReadOnlyVerifier`).
2. **WriteGuard** — stop hijacked/forbidden writes *before* they execute (`WriteGuard`, `WritePolicy`, `risk_tier`).
3. **Assurance artifacts** — signed certificates, regression cases, deterministic replay (`AssuranceIssuer`/`Ed25519Issuer`, `IncidentCompiler`, `ReplayEngine`/`Cassette`).

Claim-level grounding (`traceedge.grounding`) is the supporting signal: measured trace-level precision 1.00 / recall 0.94 on a fresh stratified audit sample (see `benchmark/results/label_audit_provenance.md`). It is a cheap first check, not the product thesis.

## 2. Current state audit (0.4.0, verified 2026-12-11)

| Surface | Today | Evidence |
|---|---|---|
| Top-level exports | 41 names in `traceedge.__all__` | `src/traceedge/__init__.py` |
| Core tracing | `Tracer`, `EventCollector`, `AgentEvent`, `SQLiteStorage` | tests green |
| Evaluation | `Evaluator`, `evaluate_execution`, `evaluate_with_contract`, `Claim` | negation-aware keyword fallback shipped |
| Contracts | YAML DSL, `Contract.from_yaml`, sandboxed interpreter | replayed-state contracts agree 2,624/2,624 with τ²-bench DB check |
| Verifier | read-only, separate identity, probe budget, fail-closed on `ok=None` | `verifier.py` + tests |
| Grounding | `traceedge.grounding` (ELT model, extractors, verifiers, metrics, τ-bench/τ²-bench/AgentDojo loaders) | not re-exported at top level; import path is `traceedge.grounding` |
| Guard | `WriteGuard` block/confirm/log, risk tiers, trust-user-sources option | replay: strict stops 71.4% hijacks at 12.8% benign interruption |
| Assurance | HMAC + Ed25519 issuers with key ids, release gate | `assurance.py` |
| Replay | cassette recorder/player, counterfactual runner | deterministic tests |
| Storage backends | SQLite core; ClickHouse/Postgres/S3/OTel behind `scale` extra | 9 Docker-only tests skip without stack |
| Adapters | LangGraph (`instrument`, `TracedGraph`), Ollama claim parser (`OllamaClaimParser`), custom agent demo | LangGraph is one span per graph (per-node spans pending) |
| CLI | `doctor verify demo benchmark external attribute report serve ground inject` | `traceedge ground` exits 2 on gated flags (CI gate) |
| Tests | 201 pass, 9 skip (Docker) | `pytest -q` |
| CI | GitHub Actions py3.11–3.13, core provider-import guard | `.github/workflows/ci.yml` |

**Known gaps found in audit**

1. `__version__` resolves from installed package metadata and returned `0.2.0` in a stale editable install while `pyproject.toml` says `0.4.0` — single source of truth needed (SDK-0.5).
2. No `py.typed` marker — downstream type checkers treat the SDK as untyped.
3. No `LICENSE` file in the repo (dataset card flags corpus licensing as unresolved).
4. No PyPI publishing pipeline yet; releases are git tags + GitHub releases only.
5. Redaction (FR-03) is implemented but not yet audited on real payloads (ROADMAP §4).
6. Evaluator confidences are fixed constants, not calibrated (ROADMAP §4).
7. `traceedge.grounding` metrics/labels carry provenance rules (environment/human/curated only as targets) that exist in docs + dataset card, not yet as enforced API-level types.

## 3. API design principles (non-negotiable)

1. **Environment truth over self-report.** No API may present a model's own claim as a verdict. Labels carry provenance (`environment` / `human` / `curated` / `model`); `model` labels are features, never targets.
2. **Core stays provider-free.** No provider SDK imports in core (CI guard, FR-20). Providers live in adapters behind extras.
3. **Fail closed.** Unobserved write result ≠ success; unknown claim outcome ≠ success. Every new check defaults to the safe verdict.
4. **Deterministic by default.** Seeded, temp-0, cassette-replayable. Wall-clock numbers (latency) are reported as measurements, never as gates.
5. **Deny-by-default redaction.** Nothing leaves the process unredacted by default; local-model parsing keeps data on-machine.
6. **Evidence attached.** Every verdict ships cited spans/fields; every release ships a signed certificate over its evidence hashes.
7. **Small surface, deep modules.** Prefer adding one well-tested function over many flags. Top-level `__all__` grows only by deliberate promotion from a submodule.

## 4. Public API surface plan

Stability tiers. **Stable** = semver-covered. **Experimental** = may change with changelog note. **Internal** = no promises (leading underscore modules, `benchmark/` scripts).

| Tier | Module / names | Plan |
|---|---|---|
| Stable (1.0) | `Tracer`, `EventCollector`, `AgentEvent`, `SQLiteStorage`, `Contract`, `ReadOnlyVerifier`, `VerifierIdentity`, `Evaluator`, `evaluate_with_contract`, `WriteGuard`, `WritePolicy`, `GuardDecision`, `BlockedAction`, `risk_tier`, `AssuranceCertificate`, `Ed25519Issuer`, `AssuranceIssuer`, `ed25519_keypair`, `IncidentCompiler`, `RegressionCase`, `ReplayEngine`, `Cassette`, `CassetteRecorder`, `CounterfactualRunner`, `AttributionEngine` | Freeze signatures at 1.0; deprecation = 2 releases |
| Stable (1.0) | `traceedge.grounding`: `GroundingEngine`, `GroundingReport`, claim/atom extractors, `detector_metrics`, `wilson`, `auroc`, `pass_hat_k`, dataset loaders | Promote `is_success_claim` behaviour changes to changelogged minor releases; label-provenance types (`LabelOrigin` enum) added in 0.5 |
| Experimental | `OllamaClaimParser`, `LangGraphAdapter`/`instrument`/`TracedGraph`, `FaultInjector`, scale backends (`storage_backends`), dashboard/`serve` | Documented limits per adapter; contract tests per adapter (SDK-0.6) |
| Internal | `benchmark/*`, `datasets/build_dataset.py`, `scripts/*` | No stability promise; reproducibility pins instead |

CLI is public surface too: the 10 subcommands above are stable; new subcommands are additive. Exit codes are contract: `ground` → 2 on gated flag, `demo` → 0 when the injected false success is caught, `verify` → non-zero on failure.

## 5. Versioning, packaging, releases

- **Semver** strictly: breaking API change → major; additive → minor; fixes → patch. Pre-1.0 minors may break experimental surfaces only.
- **Single version source:** `pyproject.toml` only; `__version__` falls back to it via importlib.metadata with the fallback string generated at build time (fix the 0.2.0/0.4.0 drift). Exit check: `python -c "import traceedge; print(traceedge.__version__)"` equals `pyproject.toml` version in a clean venv.
- **Every tag gets a GitHub release** (backfilled v0.2.0–v0.4.0 on 2026-12-11; only the newest is marked Latest). Release notes = the CHANGELOG section for that version, verbatim. No attribution trailers in commit messages (standing rule).
- **PyPI (from 0.5.0):** build sdist+wheel, verify in a clean venv (`pip install` from TestPyPI first), publish via GitHub Actions trusted publishing. Artifacts attached to the GitHub release as well.
- **Artifacts per release:** wheel, sdist, SHA-256 checksums file, signed assurance certificate for the release gate run, benchmark reproduction pointers (`benchmark/results/reproducibility.json` updated with pinned upstream commits).
- Extras stay minimal and honest: `scale` (OTel/boto3/psycopg), `crypto` (cryptography for Ed25519), `agents` (langgraph). Core deps remain `pydantic + PyYAML` only.

## 6. Release roadmap

### 0.5.0 — Stabilise (Jan 2027, before feature freeze)
- Fix version source-of-truth; add `py.typed` + type-check (mypy/pyright) in CI on `src/traceedge` core.
- Add `LICENSE` (decide MIT vs Apache-2.0 with advisor; dataset card licensing note updated to match).
- PyPI TestPyPI dry-run + trusted-publishing workflow (not yet public index).
- `LabelOrigin` typed provenance in grounding/datasets; audit dataset (`label_audit_trace_level.*`) exported with origin `assistant-judged` — never silently upgraded to `human`.
- Independent spot-check of audit labels (second labeller on the 29-row blind sheet, `benchmark/results/spotcheck_blind.csv`); publish agreement with detector + our labels.
- Redaction audit on real payloads (FR-03 exit: redaction test corpus from real_runs traces, zero raw-secret leakage assertions).
- Calibrate evaluator confidences or mark them explicitly uncalibrated in the API (`EvaluationResult.confidence` docs + tests).
- **Exit:** clean-venv install + quickstart passes; `pytest -q` green; all `--check` gates green; GitHub release published with checksums.

### 0.6.0 — Prove prevention live (Feb 2027, evaluation month)
- One live agent run with WriteGuard in `confirm` mode against a local model (Ollama qwen2.5-class), hijack + benign scenarios; measure stop rate and interruption cost live (M8 exit criterion; replay numbers are upper bounds until then).
- Policy-aware forbidden-effect guard GA (RQ8): block writes the task policy forbids, replayed on τ²-bench with benign-interruption cost.
- LangGraph adapter: per-node/per-tool spans (closes the §4 partial).
- Adapter contract-test suite: each adapter (langgraph, ollama, custom, OpenAI-compatible via model_bench) gets fixture traces with pinned expected verdicts.
- SWE-bench loader + claim-vs-tests experiment (RQ9) as `traceedge.grounding.datasets` addition (experimental tier).
- **Exit:** live run report committed under `benchmark/results/`; adapter tests in CI; no headline number in README without a committed reproduction script.

### 0.7.0 — Learned verifier pilot (post-submission, only if labels warrant)
- Fine-tune a small checker on human/environment labels only (ML3), split by task; ship only if it beats the lexical baseline on the frozen fresh audit sample at lower latency — otherwise document the negative result and keep lexical.
- Small-model limits documented honestly: 0.5B–1.7B local models measured degenerate as blind labellers (all-true / biased-false); claim-parser use stays scoped to structured extraction with keyword fallback.
- **Exit:** held-out comparison committed (`model_bench` report); no silent label-provenance upgrades.

### 1.0 — Freeze (target: project submission accepted + one design partner)
Freeze criteria, all required:
1. Stable-tier API signatures frozen for ≥1 minor cycle with deprecation notices honoured.
2. Redaction audit + Ed25519 key-handling review passed (public-key verification path documented; private key never required by verifiers).
3. Overhead budget held: trace ≤1 ms/run, trace+verify ≤1 ms/run on reference laptop (RQ5, re-measured at freeze).
4. Every README/paper headline number reproducible from committed scripts + pinned upstream commits.
5. Docs site live: API reference (generated from docstrings), quickstart, migration guide 0.x→1.0, adapter guides.
6. Design-partner feedback round completed and changelogged.

## 7. Quality gates (every release candidate)

```powershell
.\.venv\Scripts\python.exe -m pytest -q
python -m benchmark.dataset_manifest --check
python -m benchmark.dataset_splits --check
python -m datasets.build_dataset --check
python -m benchmark.model_bench --check
python -m benchmark.label_audit --score   # after any label change
```
Plus: clean-venv wheel install smoke (`traceedge doctor`, `traceedge demo`), provider-import guard (in CI), and the stability gate (`scripts/verify_m2.py`). A release that fails any gate does not get a tag.

## 8. Security & privacy commitments

- Redaction deny-by-default everywhere (events, storage, dashboard, exports); audit in 0.5.
- Certificates: Ed25519 preferred; HMAC issuer retained for compatibility but documented as symmetric-key (anyone who can verify can forge — REVIEW finding 9).
- WriteGuard is the security boundary: strict mode for payments/external sends; `confirm` mode documented as one approval prompt, not a block.
- Local-model paths (Ollama claim parser) send nothing off-machine; remote adapters (OpenAI-compatible) require explicit opt-in env keys (`TRACEEDGE_LLM_*`).
- Corpus data is unredacted upstream traces: `redaction.applied=false` is stated in the dataset card; do not redistribute outside trusted environments until the redaction audit lands.

## 9. Documentation plan

| Artifact | 0.5 | 0.6 | 1.0 |
|---|---|---|---|
| README quickstart (doctor→demo→ground) | ✓ tested in clean venv | — | frozen |
| API reference (generated) | core modules | + adapters | complete |
| Adapter guides (LangGraph/Ollama/custom) | Ollama limits page | all three, with contract-test fixtures | frozen |
| Migration guide | — | 0.4→0.5 notes | 0.x→1.0 |
| Benchmark reproduction guide | exists (script headers) | + SWE-bench | frozen |

## 10. Risks & mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Detector labels are single-rater (assistant-judged) | Headline P/R overstated | Blind spot-check (0.5); publish agreement; never upgrade provenance silently |
| Pattern widening overfits audited phrasings | Population precision drops | Fresh-sample validation per change; freeze patterns between audits |
| Write-contract FPs (482) misread as contract failures | Wrong product conclusion | Document replay contracts as core; write-contract labelled baseline-only |
| Version/config drift (0.2.0 metadata vs 0.4.0) | Broken downloads, confused users | Single version source + clean-venv smoke in release gate |
| No LICENSE | Adoption/legal block | Decide + add in 0.5; dataset card updated |
| Scope creep before March | Missed submission | Feature freeze end-Jan (ROADMAP); Feb = evaluation/writing; SDK 0.6 live-run is the only new capability |

## 11. Open decisions for the owner

1. License: MIT vs Apache-2.0 (needed before PyPI).
2. Package name on PyPI: `traceedge` (check availability) vs scoped variant.
3. Who is the second labeller for the blind spot-check (internal vs external)?
4. Design-partner target for 1.0 feedback (named contact + date).
