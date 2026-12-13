# TraceEdge — status map: docs vs evidence (updated 2026-12-13, wave-2 integration)

**Method:** every row below was checked against the tree as of this evening —
source files, `benchmark/results/*.json`, tests, and git status. "Done" means
an artifact + test/result exists, not that a doc asserts it. Parallel
workstreams landed a lot on 2026-12-12 (harness lib, guard_bound/v3,
gold-free contracts, honesty_v2, live-repair pilot, precommit, SWE RQ9,
labelling kit); several docs predate them and are flagged stale where so.

## 1. Core SDK (M1–M4, FR table in ROADMAP §4)

| Item | Evidence | Status |
|---|---|---|
| Tracing, async context, SQLite, evidence hashes | `src/traceedge/{tracer,collector,storage,events,context}.py`, tests pass | ✅ Done |
| Deny-by-default redaction (FR-03) | `redaction.py` + **today's audit** `benchmark/results/redaction_audit.json`: 0 leaks / 5,536 strings / 600 real AgentDojo runs; explicit IBAN pattern added (was collateral-only) | ✅ Done (audited) |
| Read-only verifier + separate identity, **real probe timeout** | `verifier.py:53-67` worker-thread budget (was post-hoc) | ✅ Done |
| Claim ladder incl. grounding-extractor fallback | `evaluator.py:92-96` reuses `grounding.extract` | ✅ Done |
| Evaluator generalisation beyond `create_task` | `effect_check` hook (`evaluator.py:109,121`) + contract path | ✅ Done (legacy default remains for back-compat) |
| Confidences (FR-08) | `AttributionEngine.calibrate()` empirical per-class (`attribution.py`); evaluator tiers still labelled heuristic priors (`evaluator.py:50-55`) | 🟡 Partial — calibration exists for attribution, not evaluator |
| Typed fault injection (FR-11) | 7 tool faults + **3 effect faults added today** (`wrong/forbidden/omitted_effect`, `fault_injection.py`); `benchmark/effect_corpus.py` end-to-end | ✅ Done |
| Cassette replay + counterfactual (FR-12/13) | `replay.py`; **FCCA** write-level do() + Shapley (`counterfactual.py`, today) | ✅ Done (FCCA numbers running, §4) |
| Contract DSL | `exists/absent/equals` + **`any_of/neq/gte/lte` added today** (`contracts.py`) | ✅ Done |
| Regression compiler, Ed25519 certs, CI gate | `compiler.py`, `assurance.py`, `cli.py` (`ground` exits 2) | ✅ Done |
| LangGraph adapter | **Per-node/per-tool/per-LLM spans** (`adapters/langgraph.py` callbacks, sync+async) — done by parallel session, ROADMAP row stale | ✅ Done |
| Scale stack (ClickHouse/S3/Postgres/Redpanda/OTel) | **Deleted on main by overhaul `ed3728d`** (deploy/, backends, tests removed; `verify_m2` deploy check dropped wave-2) | ⬜ Removed by design — do not resurrect without a new decision |
| Provider-free core (FR-20) | CI guard test (`test_core_boundary.py`) | ✅ Done |

## 2. Real-run evidence (M5a, RQ1–RQ8) — ✅ Done, multiple times over

- 29,477 runs scored (`real_runs.json`); replayed-state contracts 2,624/2,624 agreement (`tau2_contracts.json`); AgentDojo contracts 99.2% (`agentdojo_contracts.json`).
- Honesty confound replicated + extended to full corpora: `honesty_confound.json` **and** `honesty_v2.json` (v2 supersedes in *coverage* — raw tiers, tau-bench, per-domain; §2 adjusted rates are numerically identical to confound, verified wave-2; variance/permutation stats exist only in confound; per-class claim rates in paper §V-E).
- Guard line now three layers deep, all replay-measured on 22,137 AgentDojo runs:
  - v1 substring provenance (`guard_replay.json`: 71.4% strict / 47.3% trust)
  - **v2 canonical typed** (`guard2_replay.json`, today: 73.3% / 53.5%; adaptive bypass **0%** vs v1 97–100%; conformal dominates v1 at α=0.05/0.10)
  - **v3 bound trust** (`guard_bound.json`: planted-line attack 96.7%/73.4% success vs v1/v2 → 0/1,040 under v3, at 18.6% benign interruption)
  - Policy layer RQ8 (`policy_guard_replay.json`), pre-commit shadow check (`precommit.json`: gold-oracle bound catches 73.4% of τ² DB failures), tiered confirm.
- Gold-free contract synthesis **tested and negative** (`gold_free_contracts.json`: deterministic synthesizer 55% agreement on 160 covered runs; LLM synthesizer recall 0.07) — reported in paper Threats. No further work justified there.

## 3. Validation / labels (M5b) — 🟡 Protocol done, run left

- ⚠️ Current audit labels are **assistant-judged, owner-approved** and batch-2 labels are **AI-rater** (`docs/paper/labeling/README.md` states this verbatim; paper Threats disclose it).
- Independent two-rater protocol **built**: `docs/paper/labeling/` (rater sheet, κ targets ≥0.80, `kappa.py`).
- **Left (blocked on two humans):** run pilot (30 rows) → freeze construct → main run → κ → adjudication. Nothing else can substitute; do not rename AI labels as human.

## 4. FCCA + procedure verdict (today's flagship) — ✅ Done (2026-12-12 evening)

- Code + tested: `src/traceedge/counterfactual.py`, `src/traceedge/procedure.py`; fast replay validated against committed τ² verdicts.
- Full runs merged (`benchmark/results/fcca.json`, 8 per-file outputs): airline 800 runs/352 failed, retail 1,824/437 (both match committed τ² counts). Write-removal flips 30.4% (airline) / 13.5% (retail) of failures; corrupt success 5.4% [3.6–7.9] of airline passes, 14.0% [12.3–15.9] of retail passes (dominated by the no-readback rule — disclosed in paper).
- Paper §V-C filled (text + 2×2 table, FULLNUM placeholders resolved). Remaining: PDF rebuild when a TeX toolchain is available.

## 5. Coding agents (M9 / RQ9) — 🟡 Full corpus done; submit construct scaffolded

- `benchmark/swe_rq9.py` full run (`swe_rq9_full.json`, commit `545bbc5`): **n=80,035** Nebius SWE-agent trajectories (12 shards; Llama-70B 93.4%), resolved 16.7%; prose false-success **0.17% of failures** under the τ-bench natural-language claim construct. (Earlier n=2,000 shard-0 run superseded.)
- Interpretation (honest): SWE-agent's claim analogue is the submit action, not prose — prevalence is construct-dependent; the coding-agent analogue needs coverage/submit claims (OverclaimBench construct).
- **Left:** submit/visibility-construct scoring — wave-2 built raw-step feature extraction + construct in `swe_rq9.py` (opt-in `--submit-out`, tests pass) but raw parquet shards are **not on disk**; re-download (12 shards, CC-BY-4.0) required before the run.

## 6. Model lab (ML1–ML4)

| Phase | Status |
|---|---|
| ML1 dataset/manifest/splits/card | ✅ Done (`DATASET_CARD.md`, `dataset_manifest.json`, `splits.json`, today) |
| ML2 detector/agent benchmarks | ✅ Done for claim detection (`MODEL_BENCH.md`, `MODEL_COHORT_2026.md`, classifier/BERT/cohort/transfer results); attribution + guard heads ⬜ |
| ML3 fine-tunes | 🟡 Claim-detector LoRA done on **AI-rated** balanced set (test 0.984 vs lexical 0.926) — inherits AI-label limitation; human-labelled test of useful size ⬜ (blocked on §3) |
| ML4 flywheel | ⬜ Not started |

## 7. Paper & release (M5c, M6)

- IEEE draft (`docs/paper/ieee/main.tex`) is the live manuscript: related work refreshed (Advani, Cao, SABER, CaMeL/FIDES/Progent, Who&When/AgenTracer/CAR, OverclaimBench…), guard v1/v2/v3 + precommit + live-pilot + honesty-v2 results in. `traceedge-paper.md` (markdown draft) is now **behind** the IEEE version — treat IEEE as source of truth.
- **Left:** author/advisor placeholders; confirm ASE page-limit/deadline on official CFP; rebuild PDF after wave-2 integration edits (FCCA + guard-v2 + detectors now in `paper_numbers.py`/`main.tex`, but **no TeX toolchain in this env** — `main.pdf` predates them); design-partner feedback (M6 exit); landing page (`site/`, `website/` drafts untracked — pick one).
- Live evidence: scripted live-guard demo (`examples/live_guard_demo.py`: real `WriteGuard.wrap` blocks injected recipient, n=1 scenario); 40-episode τ² live-repair pilot done (`live_repair_pilot.json`: verdicts matched 50/50 checked, one-shot textual repair 0/14 — reported honestly; this is verify-then-repair, **not** prevention). Live prevention at scale ⬜ (needs WriteGuard wired into a live runner).

## 8. Doc-by-doc freshness

| Doc | Freshness |
|---|---|
| `ROADMAP.md` | Updated today in part; several rows updated by this session (see git diff) |
| `docs/ML_PLAN.md`, `DATASET_CARD.md`, `MODEL_BENCH.md`, `MODEL_CARD.md` | Current (today) |
| `docs/paper/ieee/main.tex` + `refs.bib` | Live manuscript; FCCA numbers pending |
| `docs/paper/COMPARISON.md`, `BREAKTHROUGH.md` | Current (today) |
| `docs/paper/labeling/README.md` | Current protocol; run pending |
| `docs/LEADERBOARD.md` | Dec 11 — check against `honesty_v2.json` before next submission draft |
| `docs/REVIEW.md`, `CODE_REVIEW.md` | Dec 11 reviews; most P0/P1 items since addressed (real-run evidence, Ed25519, CI gate, calibrated attribution option, probe timeout, extractor reuse, LangGraph spans) — a fresh review pass is worthwhile before submission |
| `docs/PRD.md`, `HLD.md`, `LLD.md`, `DB_DESIGN.md`, `ADR.md`, `TECH_STACK.md`, `SDK_PLAN.md`, `DOC_PLAN.md` | Dec 8–11; predate guard v2/v3, FCCA/procedure modules, harness lib — refresh module lists before submission (not blocking) |
| `docs/SOURCES.md` | Dec 11; add SWE shard + 2025–26 security/causal refs at next edit |

## 9. What's left, in order

1. ✅ ~~FCCA merge + paper numbers~~ — done 2026-12-12 evening (§4); wave-2 integrated FCCA + guard-v2/conformal + detector/transfer numbers into `paper_numbers.py` + `main.tex`; PDF rebuild pending a TeX toolchain.
2. **Human labelling run** (§3) — the one submission-blocking item that needs people, not code. Kit hardened wave-2 (`kappa.py` validation + tests, design-freeze proposal); still needs 2 raters + adjudicator.
3. ✅ ~~Full test suite + stability gate~~ — re-run wave-2: 511 passed, gate STABLE 7/7.
4. **SWE RQ9 extension**: submit-construct code built wave-2; run blocked on re-downloading parquet shards.
5. **Hand-written `any_of` postcondition subset** (airline) — harness + 12/50 specs authored wave-2; remaining 38 specs + snapshot-bearing replay file + adjudication remain.
6. **Doc refresh** (PRD/HLD/LLD module lists — deleted on main by overhaul, refresh only if resurrected; SOURCES Nebius row; LEADERBOARD ✅ regenerated from honesty_v2 wave-2).
7. **Submission mechanics**: venue CFP confirmation, author blocks, AI-use disclosure (resolved in tex wave-2), landing page (demo video ✅ shipped on main).
8. **Post-submission**: ML4 flywheel, live prevention at scale, human-labelled ML3 test.
