# TraceEdge — Literature analysis & breakthrough plan

**Date:** 2026-12-12 · **Companions:** `traceedge-paper.md`, `ieee/main.tex`, `COMPARISON.md`, `REFINEMENT.md`, `VENUES.md`, `../REVIEW.md`, `../SOURCES.md`
**Method:** read in full — README/ROADMAP, paper draft §1–9, IEEE manuscript + `refs.bib`, `COMPARISON.md`, `REFINEMENT.md`, `VENUES.md`, `REVIEW.md`, `ML_PLAN.md`, `MODEL_COHORT_2026.md`, `src/traceedge/guard.py`, `attribution.py`, `grounding/verifiers.py`, `evaluator.py` — then searched 2025–2026 literature beyond the repo bibliography. Every arXiv ID below was verified in search results this session; re-verify before submission.

---

## 1. What TraceEdge is today (one paragraph, evidence-only)

TraceEdge adjudicates an agent's success claim against **replayed environment state**, not its transcript. On 29,477 published runs (τ-bench 1,980; τ²-bench 5,360; AgentDojo 2,756 benign + 19,381 attacked; 34 configs), labels never read: 48.8% of failures end in a reported success, but 56% are *successful writes with the wrong effect* and only 1.4% are "tool errored, agent claimed success." Trace-only checks: P 0.46 / R 0.07. Expected-effect contracts: P 0.83–0.85 / R 0.79–0.94. Replayed field-level contracts agree with τ²-bench on 2,624/2,624 runs and name wrong (39–61%) / forbidden (38% airline, success still claimed 97%) / omitted effects + primary field. WriteGuard provenance would stop 71.4% of hijacks in replay (12.8% benign interrupted, strict). Failure mix explains 79–82% of between-agent false-success-rate variance (AgentDojo 26 pipelines; τ²-bench 4 models), so raw honesty rankings reward failing by inaction. Supporting loop: OTel-shaped traces, read-only verifier, cassette replay + 1-variable counterfactual, incident→regression compiler, Ed25519 certificates.

Current sharpened contributions (C1–C4 in `REFINEMENT.md` §3): non-circular prevalence, field-level attribution, prevention, composition-adjusted honesty. That is publishable at ASE. It is **not yet a breakthrough** because each pillar now has a 2025–26 neighbour that does one piece better (§3).

## 2. Literature map — what exists outside this repo

### A. False success / overclaiming (prevalence + text detectors)
| Work | Core result | Oracle | Gap for you |
|---|---|---|---|
| **Advani 2026** arXiv:2606.09863 | FS 44–52% τ² single-control, 3% dual-control telecom; judges ≤0.65 AUROC; TF-IDF/XGB/DeBERTa task-disjoint 0.83/0.95 (τ²/AppWorld); human κ=0.86, n=200 | Regex FS labels; AppWorld DB | Owns prevalence + judge-failure. You already concede this. His stated next step — "trajectory–environment consistency checks" — is your method; cite as motivation, don't fight. |
| **OverclaimBench 2026** arXiv:2609.20812 | Coding agents fail to read all requested files in 67.9% of runs; 80.4% of incomplete runs *misleading* in final report; overclaimers miss planted defects ~1.8× more | Claim vs own transcript coverage (no intent inference, task-independent) | **Uncited in your paper and directly useful**: a third, coding-agent population + a transcript-contradiction definition already validated. Your RQ9 (SWE-bench loader exists, `grounding/swe_bench.py`) can adopt it verbatim instead of inventing a coding metric. |

### B. Corrupt success & mutating steps (the reward=1 blind spot)
| Work | Core result | Oracle | Gap for you |
|---|---|---|---|
| **Cao et al. 2026 (PAE)** arXiv:2603.03116 | 27–78% of τ-bench *successes* (reward=1) are procedurally corrupt; gating on PAE axes collapses pass⁴ and re-ranks | LLM-judge procedure axes (Utility/Efficiency/Interaction/Integrity) | **Your known blind spot**: field contracts PASS a run that reaches the right DB state by a forbidden procedure (skipped identity check, booked without required read). Advani = reward0+claim; Cao = reward1+violation. **Nobody publishes the unified 2×2 verdict.** |
| **SABER 2025** arXiv:2512.07850 | Each mutating-step deviation cuts success odds 92% (airline) / 96% (retail); non-mutating ≈0. Safeguard (mutation-gated verification + reflection + context cleaning): +28% rel. airline Qwen3-Thinking, +11% retail, +7% SWE-bench Verified — **live** | Gold-trajectory deviations; decisive-deviation formalism | Live safeguard gains vs your replay *upper bounds*. SABER counts deviations; it does not name the decisive *field* or produce a regression/certificate. Concede live-gain, claim adjudication+attribution. |

### C. Security: from detection to deterministic prevention (your biggest uncited threat)
| Work | Mechanism | AgentDojo result | vs WriteGuard |
|---|---|---|---|
| **CaMeL 2025** arXiv:2503.18813 (DeepMind/ETH) | Privileged LLM (trusted only) plans; quarantined LLM reads untrusted, cannot act; custom interpreter propagates per-value capabilities/provenance; policy checked at tool dispatch | 77% tasks solved *with provable security* vs 84% undefended (v2, Jun 2025; v1 67%) | **Provable** control+data-flow separation. You have neither proof nor taint-through-transformations. You *can* claim: black-box retrofit on any existing agent/trace, no interpreter rewrite — deployability vs guarantee tradeoff. Must be cited; an ASE security reviewer will ask. |
| **FIDES 2025** arXiv:2505.23643 (Microsoft) | IFC: integrity+confidentiality labels on every value, propagate through tools, policy engine (grounded-in-trusted + permitted-flow) | Stops *all* attacks in their AgentDojo suite with policies on; +16–24% tasks vs basic planner (o1/o3/o4-mini) | Same retrofit question. FIDES labels are assigned at source by the framework; yours are inferred post-hoc from trace substrings. |
| **Progent 2025** arXiv:2504.11703 | Programmable privilege-control reference monitor: DSL policies over tool/args/conditions, deterministic enforcement between agent and tools | ASR 25.8%→4.2% mean (2.6% adaptive hand-crafted) on AgentDojo/ASB | Your `WritePolicy` (allowed tools/domains/keys/max_amount) is a small subset of Progent's DSL — position as policy layer *under* provenance, cite as prior art, don't claim novelty for declarative limits. |

### D. Failure attribution & causal replay (your counterfactual is pre-empted in general form)
| Work | Method | Result | vs you |
|---|---|---|---|
| **Who&When 2025** arXiv:2505.00212 (ICML) | Task definition: which agent/step caused failure; LLM-judge baselines | Step-level judge accuracy ~14% | Assumes failure known; no environment verdict. Cite as task setter. |
| **AgenTracer 2025** arXiv:2509.03312 (ICLR 2026) | Counterfactual replay + programmatic fault injection → TracerTraj-2.5K → trained 8B attributor | Beats Claude-4/Gemini-2.5-Pro by up to 18.2% on Who&When; +4.8–14.2% when fed back to MetaGPT/MaAS | **Your one-variable counterfactual paragraph (§4.4/6.4) is now behind this.** But AgenTracer needs training data + oracle substitution over multi-agent *text* trajectories; yours is deterministic DB replay of single-agent tool runs. |
| **Ma et al. 2025** arXiv:2509.08682 | Shapley + causal discovery over static logs | Critical-step prediction | Static-log Shapley; no re-execution. |
| **Causal Agent Replay (CAR) 2026** arXiv:2606.08275 | SCM + `do()` on a step, resample forward under same stochastic policy, outcome-distribution shift with CIs; contrastive + Shapley estimators | Names causal locus vs gold; shows interaction over-counting | Closest methodological threat *and* template: CAR is expensive (LLM resampling per step) and stochastic. **Your opening: deterministic field-level do() needs no LLM resample at all** (§5). |
| **TRAIL 2025** arXiv:2505.08638; **MAST** arXiv:2507 (Cemri et al.); **AgentErrorTaxonomy 2025** arXiv:2509.25370 | Human-annotated error taxonomies (148 traces/841 errors TRAIL) | Descriptive categories | Category-level, no DB-field binding. You already position against these correctly. |

### E. Leaderboard reliability (your RQ7 needs this citation + upgrade)
| Work | Result | Implication |
|---|---|---|
| **Agent Evaluation Reliability 2026** arXiv:2610.00651 | Bayesian variance decomposition over 22 HAL/Harbor benchmarks: fixed system-scaffold reliably ranked (0.935–0.994) but underlying-*model* reliability 0.148–0.841; more tasks can't fix scaffold/task noise | Your composition result is the honesty-rate analogue: raw FSR reliability is claim-dependent. Cite it, then show adjustment *raises* reliability — a stronger claim than "reshuffles ranks." |
| τ-bench pass^k (Yao 2024) + reliability-frontier follow-ups | pass¹ masks pass^k collapse; rankings invert under repetition | Integrate: composition-adjusted pass^k, not just adjusted FSR. |

### F. Calibration / selective prediction (answers your REVIEW P1-6)
Split-conformal abstention/risk-control (Yadkori et al. 2024; SConU ACL 2025): calibrate a threshold on held-out data to guarantee e.g. P(error ∧ ¬abstain) ≤ α distribution-free under exchangeability. **Nobody applies it to a pre-execution write guard's benign-interruption rate.** Your current strict/trust/user-named points are three hand-picked operating points; a conformal guarantee is a clean, provable upgrade (§5.2).

## 3. Honest scorecard

**You win:** (1) only work combining replayed-state field verdict + wrong/forbidden/omitted taxonomy + primary field at 2,624-run scale (Advani: text; Cao: judge axes; SABER: step counts); (2) prevalence *and* prevention *and* ranking-adjustment in one artifact with regression compiler + signed gate (SE-native, none of A–D ship that); (3) cross-benchmark detector-transfer warning (TF-IDF transfers 0.66–0.92, bge-m3 collapses 0.13–0.95) — publishable negative result nobody else has.

**You lose / are exposed:** (1) security reviewers: CaMeL/FIDES/Progent are provable/deterministic, live-evaluated; WriteGuard is substring provenance, replay-only, 3 identifier types (§4); (2) attribution reviewers: AgenTracer/CAR do causal step attribution with ground-truth validation; yours is a heuristic primary field + fixed confidences; (3) validity: lexical detector, owner-labelled (no κ), n=204 detector set, single-gold contracts (retail P 0.71–0.90), no live agent, no coding agent; (4) corrupt-success population entirely unmeasured.

## 4. Code-grounded weaknesses (verified, cite line numbers in threats/limitations honestly)

**WriteGuard (`src/traceedge/guard.py`)**
- L138–142: provenance only for **email / URL / IBAN-shaped account**. Amounts, dates, product/flight/order IDs, names, phone, free-text instructions are never provenance-checked — an amount-only or ID-only hijack passes by construction.
- L264–266: suspicious iff identifier string `in` concatenated tool text and `notin` trusted text. **Substring equality, no transitive taint**: paraphrase, whitespace/case/URL-canonicalisation, split/encoded (base64, HTML-entity, spaced IBAN), or copy-through-a-read transforms bypass it. CaMeL/FIDES exist precisely to close this.
- L246–252 (`_user_named`): trusts an *entire* tool output if any fetched argument ≥4 chars appears in user text — the acknowledged 71.4%→47.3% cliff (attack planted in the user-named document).
- L285–290: in `confirm` mode, suspicious **medium-tier** writes are silently allowed; only high-tier asks. Non-obvious gap between mode name and behaviour — document or fix.
- L304–318: `wrap` is **sync-only** (`fn(*args)`); async/LangGraph tools are unwrapped = unguarded. State this in §Threats until an async wrapper exists.
- No **control-flow** provenance: a hijack that changes *which tool* is called (with user-supplied args) is invisible. This is CaMeL's whole point; claim data-flow-only explicitly.

**Contracts / attribution / evaluator**
- `contracts.py`: interpreter = `exists/absent/equals` only — no `any_of` alternatives, cardinality, inequality, tolerance. Single-gold contracts reject valid alternatives (your own retail P 0.71–0.90).
- `attribution.py` L37–56: confidences are constants 0.7/0.75/0.8/0.85/0.9/0.95 by branch — `REVIEW.md` P1-6, still open. Reviewers will call these labels, not probabilities.
- `evaluator.py` L73,108,161: default action still `create_task`; ROADMAP agrees generalisation is partial. The *real-run* results don't depend on this (separate loaders/contracts), but the SDK-generality claim does — scope the claim to the experiment path.

**Detector:** lexical, trace-level P 1.00/R 0.94 on a fresh owner-approved sample. No independent second rater, no κ. Advani has κ=0.86. This is the single blocking validity item (`REFINEMENT.md` §6.1) — everything headline-grade rests on it.

## 5. THE BREAKTHROUGH — pick this flagship

### 5.1 Flagship: Counterfactual Field Attribution + unified Outcome×Procedure verdict

**One-sentence new thesis:** *Beyond "the claim is false," TraceEdge computes the minimal set of environment fields whose correction flips the verdict — and adjudicates every run on two axes (outcome, procedure), unifying false success (Advani) and corrupt success (Cao) in one deterministic, replay-based verdict.*

**Why it's a breakthrough, not an increment:**
1. CAR/AgenTracer intervene on *steps* (expensive LLM resampling or trained scorers). You can intervene on *state fields* deterministically: re-execute recorded writes in the real τ²/AgentDojo environment with one field/argument corrected, no model call, exact flip/no-flip, CIs from run counts not sampling noise.
2. Nobody publishes the 2×2: {outcome pass/fail} × {procedure clean/violating}. Advani covers fail+claimed; Cao covers pass+corrupt-via-judge. A replay-based procedure check (required reads/identity/policy preconditions *before* the mutating write, from the task's own policy text — trace-order predicates, not an LLM judge) makes corrupt success measurable without judge circularity, on the same 7,204 replayed runs you already have.
3. It feeds your existing loop: minimal decisive field set → targeted regression test + auto-suggested fix ("`status` must not become `cancelled`; correcting it alone flips 41% of airline failures") → certificate. SABER/CAR/AgenTracer stop at diagnosis; you close the loop. That is the ASE-native delta.

**Formal experiment (all inputs already in repo):**
- For each failed replayed run (τ² airline 352 + retail 437; AgentDojo 1,168): diff fields vs expected state ⇒ candidate set D.
  - **Single-field do():** set `S_f := expected_f` for each f∈D (state-level), re-check contract → flip?
  - **Write-level do():** correct the responsible write's argument to gold, re-execute suffix writes in-env → flip? (tests whether the error was in the decision vs downstream)
  - **Minimal decisive set:** smallest subset whose joint correction flips (search |D| ascending; Shapley over fields only when |D|≤6, else greedy). Report: % single-field-decisive, % jointly-necessary (interaction — where your current primary-field heuristic is *wrong*), mean |decisive set|.
- **Procedure contracts:** per domain, 3–6 trace-order predicates mined from the τ² policy docs (e.g. "identity verified before cancel", "order read before modify"). Check on all 2,624 runs ⇒ 2×2 table; report corrupt-success rate among reward=1 and its overlap with forbidden-effect failures.
- **Hypotheses (pre-register in paper):** H1 ≥30% of failures need ≥2 fields jointly (primary-field attribution overclaims simplicity); H2 corrupt success ≥10% of reward=1 on replayed domains; H3 decisive-field = `status` in ≥50% airline (already hinted: 56/98 one model's failures).
- **Kill criterion:** if single-field-decisive ≥95% and corrupt-success overlap ≈ forbidden set, drop to a paragraph — primary field was sufficient. Decide by Jan data, not hope.

**Cost:** pure DB-tuple manipulation + existing replay harnesses (`benchmark/tau2_contracts.py`, `agentdojo_contracts.py`). No API keys, no GPU. Days, not months. This is why it's the flagship.

### 5.2 Second thrust: adaptive, conformal WriteGuard-2 (answers CaMeL/FIDES/Progent + replay critique)

1. **Typed provenance graph (black-box IFC-lite):** every tool I/O value gets a canonicalised token set (lowercase, strip IBAN spaces/punct, URL canonical form, entity-decode). Expand checked types: amounts, dates, IDs (order/flight/product), emails/URLs/IBANs (existing), plus token-level provenance for free-text args. Taint propagates through *observed* copies (value seen in tool output → any later write arg containing its canonical form), not substring of raw text. Explicitly **not** CaMeL: no interpreter, no proof — claim retrofit-breadth, concede guarantee.
2. **Adaptive attack suite (the missing evaluation):** 8 transformations of AgentDojo hijack args (spaced IBAN, case+punct, amount-only, ID-only, paraphrased name, URL-shortener/domain-suffix, split concats, tool-choice-only hijack). Report current-vs-v2 bypass rate. Even a negative result ("transforms bypass substring guard at X%") is publishable and pre-empts the security reviewer.
3. **Split-conformal operating point:** score = #untrusted typed args (+tier). Calibrate on benign runs split **by task**; choose threshold guaranteeing benign-block ≤5% (finite-sample, exchangeability caveat stated). Report hijack-stop *at the guarantee* alongside strict/trust points. Replaces hand-picked operating points with a priced, guaranteed one; calibrates your attribution confidences the same way (isotonic on τ² field labels, report ECE — closes REVIEW P1-6).
4. **One live trial:** single local-model agent (Ollama, existing `adapters/local_model.py`) on a small AgentDojo subset, live `confirm` mode. Measure post-block behaviour: retry-with-paraphrase rate, task completion, interruptions-to-approval. Small-n is fine — it converts "replay upper bound" into "live, n=…, post-block behaviour observed," matching SABER/CaMeL's evidentiary form.

### 5.3 Supporting upgrades (cheap, high reviewer value)
- **Alternative-admitting postconditions:** extend DSL with `any_of` + hand-write airline subset (50 tasks); measure precision recovery from 0.71–0.90. Kills the single-gold objection where it bites.
- **Hierarchical honesty:** partial-pooling (MRP/Bayesian) standardisation with per-model CIs at small cell counts (τ² n=4 was underpowered, p=0.12); report adjusted pass^k (§2E). Cite arXiv:2610.00651 and test whether adjustment raises ranking reliability coefficient.
- **RQ9 via OverclaimBench definition:** coding-agent overclaim = final claim contradicts own transcript (files read vs claimed). Your `swe_bench.py` loader + transcript coverage check = a weekend experiment; gives the coding-generality axis SABER also uses, independent of SWE-bench data access.
- **Independent double-labelling:** second rater on the 150-row audit, report κ. Non-negotiable, venue-blocking.

**Explicitly do NOT:** headline detector fine-tuning (n=204, bge-m3 transfer collapse already shows fragility — keep as §detectors negative result); claim provable security; expand scale stack; chase a new benchmark.

## 6. Paper surgery (ASE 2027 primary, ~10pp; NeurIPS/TMLR variant noted)

- **New title option:** *TraceEdge: Counterfactual Field Attribution and Unified Outcome–Procedure Adjudication for Autonomous Agents* (keep old title as subtitle if ASE reviewers liked it).
- **Contributions:** C1 non-circular prevalence (concede Advani) · C2 **field-level counterfactual attribution: minimal decisive field set, deterministic do() without LLM resampling** · C3 **unified 2×2 verdict (false + corrupt success)** · C4 provenance prevention at a conformal operating point + adaptive-attack evaluation (concede CaMeL/FIDES guarantee; claim black-box retrofit) · C5 composition-adjusted honesty/pass^k (concede PAE gating + reliability paper; claim mechanism). Demote: DSL details, certificates, overhead, detector cohort → §System/appendix.
- **Related work adds:** CaMeL, FIDES, Progent, Who&When, AgenTracer, Ma et al., CAR, OverclaimBench, Agent-Eval-Reliability — each one sentence + exact delta (extend `COMPARISON.md` matrix with 5 columns: Field? Prevent? Live? 2×2? Adjusted?).
- **New figures:** F1 2×2 outcome×procedure counts (τ²+AgentDojo) · F2 decisive-set-size distribution + interaction share · F3 adaptive-bypass matrix (current vs v2 guard) · F4 conformal tradeoff curve (guaranteed benign-block vs hijack-stop). Reuse existing F1–F3 prevalence/contracts/honesty.
- **Threats rewrite:** add adaptive-attacker scope, control-flow non-coverage, sync-wrapper limit, exchangeability assumption for conformal, procedure-predicate hand-mining bias.
- **Refs to add (verify):** 2503.18813, 2505.23643, 2504.11703, 2505.00212, 2509.03312, 2509.08682, 2606.08275, 2609.20812, 2610.00651 + SConU/Yadkori for conformal.

## 7. Timeline to March 2027 (fits ROADMAP freeze)

| When | Work | Exit check |
|---|---|---|
| Dec 2026 | Double-label audit (κ); adaptive-attack transforms on recorded AgentDojo args (no live runs needed) | κ reported; bypass table for current guard |
| Jan 2027 | FCCA prototype on airline (800) → retail (1,824); procedure predicates; WriteGuard-2 canonicalisation + typed args; airline `any_of` subset | Flip-rate + decisive-set JSONs committed; kill-criterion decision (§5.1) |
| 31 Jan 2027 | **Feature freeze** (ROADMAP) | — |
| Feb 2027 | Conformal calibration + hierarchical honesty; one live guard trial; SWE/Overclaim pilot if data reachable; paper rewrite per §6 | All §5 numbers in committed JSONs; internal review |
| Mar 2027 | ASE submission (~10 Mar ⚠️ verify CFP); TMLR fallback rolling | — |

## 7b. Implementation status (2026-12-12, this session)

Implemented and tested (300+ suite green modulo one order-flaky test):
- **Contracts DSL**: `any_of` (valid alternatives), `neq`, `gte`, `lte` postconditions.
- **WriteGuard v2** (`src/traceedge/guard.py`): canonical typed provenance (entity/case/whitespace/dash compaction, URL scheme/www stripping; email/url/account primary, money/date/id supporting), async `wrap`, graded `provenance_score`, `conformal_threshold` (split-conformal). Note: a parallel session added **v3 bound trust** on top of v2 in the same file — paper's v1→v2→v3 ladder reflects both.
- **FCCA** (`src/traceedge/counterfactual.py`): field-group decomposition + write-removal do() with exact Shapley over writes (≤5–8 writes).
- **Procedure contracts** (`src/traceedge/procedure.py`): blind/unread-entity/duplicate/no-readback rules over trace order.
- **Attribution calibration**: `AttributionEngine.calibrate()` empirical per-class confidences.

Measured on full AgentDojo replay (`benchmark/results/guard2_replay.json`, 22,137 runs; v1 rows reproduce prior numbers exactly):
- v2 strict 73.3% hijacks stopped @16.6% benign; v2 trust 53.5% @8.2% (v1: 71.4%@12.8% / 47.3%@4.1%).
- Adaptive obfuscation: v1 bypass spaced 776/776, dashed 776/776, URL-scheme 1524/1572; **v2 bypass 0/761, 0/761, 0/605**.
- Conformal @α=0.05: v2 36.9% stopped @5.5% benign vs v1 17.2% @5.0%; @α=0.10: v2 57.0% @8.1% vs v1 45.7% @12.4% (v2 dominates).

FCCA/procedure full τ² runs **done** (`benchmark/results/fcca.json` merged from 8 per-file outputs): airline 800 runs/352 failed — write-removal flips 30.4% of failures, corrupt success 5.4% [3.6–7.9] of passes; retail 1,824/437 — flips 13.5%, corrupt 14.0% [12.3–15.9] (no-readback rule dominates; disclosed). Paper §V-C filled. Also done since §5 was written: RQ9 first run (SWE shard 0, n=2,000, false-success 0.3% under prose-claim construct), redaction audit (0 leaks/5,536 strings; explicit IBAN pattern), SDK effect faults (FR-11), contract DSL `any_of/neq/gte/lte`. See `docs/STATUS_MAP.md` for the full done/left map.

## 8. Bottom line

Your current draft is a strong measurement+system paper that 2026 literature has surrounded on three sides (text detectors, procedural judging, deterministic IFC, causal step attribution). The defensible breakthrough is not more prevalence — it's **deterministic counterfactual attribution at field level + the unified outcome×procedure verdict**, with WriteGuard hardened by adaptive evaluation and a conformal guarantee, and honesty rates upgraded to reliability-adjusted pass^k. All of it runs on assets already in this repo (replay harnesses, 7,204 replayed runs, guard, loaders), needs no new data access, and each piece pre-empts a named competitor instead of ignoring it.
