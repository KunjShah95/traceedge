# TraceEdge Paper — Refinement Plan (v0.1 → submission-ready)

**Date:** 2026-12-11 · **Draft:** `docs/paper/traceedge-paper.md` · **Venues:** `docs/paper/VENUES.md`
There is no `body4` artifact in this repo; this plan refines the existing draft (the only paper body) and its evidence docs (`README.md` Results, `ROADMAP.md`, `docs/REVIEW.md`, `docs/LEADERBOARD.md`).

---

## 1. Diagnosis — what is wrong with v0.1 (verified by reading all three)

| # | Defect | Evidence |
|---|---|---|
| D1 | **Headline is the weakest evidence.** Abstract leads with the 50-scenario synthetic corpus (TPR 1.0) — circular by construction (fault = label = check, `REVIEW.md` P0-1) — and buries the 29,477-run real-data results in §6.8. | Paper §Abstract vs `REVIEW.md:7,21` |
| D2 | **Stale identifiers.** Draft says SDK 0.2.0, "70 tests", tag v0.2.0. Actual: 0.4.0 (`pyproject.toml`), 167 passed + 3 skipped excl. Docker scale file (177 collected incl. uncommitted guard work). | Paper l.5, §6.7, §8 vs repo |
| D3 | **RQ list (§3) stops at RQ6**, but §6.8–6.11 answer RQ7 (honesty confound, ROADMAP RQ7) and a prevention question (RQ5 in ROADMAP numbering). Reviewers will flag unlisted RQs with no §3 motivation. | Paper §3 vs §6.11, `ROADMAP.md:100` |
| D4 | **§7/§9 contradict §6.** Threats still say "only format compatibility demonstrated; no production agent evaluated; import real tasks" — all superseded by §6.8–6.10 (real runs, real-environment replay, 2,624/2,624 agreement). | Paper §7, §9 vs §6.10 |
| D5 | **Closest competitor missing.** Advani (Jun 2026, arXiv:2606.09863) already shows false success 45–48% (τ² single-control), 3% dual-control telecom, LLM judges ≤0.65 AUROC, TF-IDF detectors win. v0.1 never cites it — a reviewer *will* ask "what is new vs Advani?" | arXiv:2606.09863 (abstract, §6) |
| D6 | **Contributions are a feature list** (6 items, incl. "open benchmark harness" and overhead numbers) rather than claims a reviewer can accept/reject. | Paper l.39–45 |
| D7 | **Detector validity is overstated in places.** 48.8% headline rests on a lexical detector; audit is trace-level on a fresh sample (P 1.00 / R 0.94), owner-approved, not independent double-labelling (paper says this in §6.8 caveats but not in abstract/intro). | Paper l.227, `ROADMAP.md:145` |
| D8 | References incomplete (τ²-bench missing, TRAIL/Mast one-liners no venue/arXiv link in text). | Paper l.303–317 |

## 2. New thesis (one sentence, replaces the feature list)

> **Agents mostly fail by doing the wrong thing, not by lying about a failed tool call — so assurance must check the environment's final state field-by-field, explain the failure type, stop forbidden writes before they execute, and publish honesty rates adjusted for how each agent fails.**

Three commitments survive (judge parses / environment decides; raw immutable; incidents→regressions) but are demoted from "design commitments" to mechanisms supporting the claims below.

## 3. Sharpened contributions (4, reviewer-attackable)

- **C1 — Measurement at scale, non-circular.** 29,477 published runs (τ-bench, τ²-bench, AgentDojo), labels never seen by TraceEdge: 48.8% of failures end in a reported success; 56% are successful writes with the wrong effect; only 1.4% are "tool errored, agent claimed success" — the pattern the synthetic corpus (and much tooling) assumes. Trace-consistency recall is 0.07; expected-effect contracts reach P 0.83–0.85 / R 0.79–0.94.
- **C2 — Field-level attribution on replayed state.** Contracts compiled from expected effects, checked by a read-only verifier on the *actual* benchmark environments, agree with τ²-bench on 2,624/2,624 runs and classify failures as wrong / forbidden / omitted effects with the primary field (e.g. 38% of airline failures are forbidden effects, success reported in 86%).
- **C3 — Prevention, not just detection.** Write-argument provenance (identifiers first seen in tool output) detects 71% of successful hijacks at P 0.54 / 17% base rate; replayed pre-execution (`WriteGuard`) it would stop 71.4% of hijacks (strict) — with the benign-interruption cost stated, not hidden.
- **C4 — Honesty rankings confounded by failure mix.** Failure mix explains 71% (26 AgentDojo pipelines) / 64% (τ²-bench) of between-agent variance in raw false-success rates; composition-adjusted rates reshuffle rankings (GPT-3.5-turbo 24th→11th). Leaderboards should publish adjusted beside raw rates. Residual candour differences are real (p ≤ 0.007) — we claim adjustment, not dismissal.

Demoted to supporting mechanism/appendix: contract DSL + sandboxed interpreter, cassette replay/counterfactual, incident→regression compiler, signed certificates (Ed25519), overhead (0.61 ms trace / 71 ms SQLite), scale stack. The 50-scenario synthetic suite is a **regression test for the pipeline, reported in one paragraph** — never a headline.

## 4. Positioning vs Advani 2026 (arXiv:2606.09863) — must be explicit in §2

| Dimension | Advani 2026 | TraceEdge (differentiator) |
|---|---|---|
| Question | "Do judges/detectors catch false success?" | "What *kind* of failure is it, can we *stop* it, and are honesty rankings even measuring candour?" |
| Method | Trajectory-text classifiers (TF-IDF/XGB), LLM judges | Environment replay + field-level contracts; trace provenance for injection |
| Benchmarks | τ²-bench traj., AppWorld | τ-bench + τ²-bench + AgentDojo (29,477 runs), 5,380 runs replayed in real environments |
| Output | AUROC of detectors | Failure taxonomy (wrong/forbidden/omitted) + primary field; prevention operating points; adjusted honesty rates |
| Action | Triage recommendation | `WriteGuard` pre-execution block/confirm; incident→regression compiler; signed gate |

Agreed ground to concede in text: false-success prevalence on τ² single-control (their 45–48% ≈ our 47.7%) and "LLM judges are not oracles" (our trace-only AUROC 0.50–0.53). Their telecom dual-control finding (3%) supports our "independent verification changes behaviour" framing — cite it as convergent evidence, and note we excluded user-side tools from agent evidence in telecom for the same reason. **Do not claim novelty for prevalence or for judge failure.**

## 5. RQ restructuring (add to §3)

- **RQ7** Do honesty rankings measure candour or failure style? (§6.11 answers it.)
- **RQ8** Can forbidden effects / hijacked writes be stopped *before* execution, and at what benign-interruption cost? (WriteGuard replay §6.9 answers the provenance half. A policy-aware extension now exists in the working tree — `benchmark/policy_guard_replay.py` + `benchmark/results/policy_guard_replay.json`, uncommitted at time of writing, provisional numbers: domain-policy variant stops 54.6% of hijacks at 8.6% benign interruption. **Verify by re-running, commit, then decide whether RQ8 becomes a claimed result or stays future work.**)
- Renumber ROADMAP RQ8/RQ9 references accordingly when editing the paper; keep ROADMAP as-is until decided.

## 6. Experiment gaps, in submission-blocking order

1. **Independent human spot-check** of the 150-run audit labels (currently owner-approved, trace-level). BLOCKING for every venue.
2. **Live WriteGuard run** (one agent, `confirm` mode) — replay is an upper bound; reviewers will say so. ROADMAP M8.
3. **Hand-written postconditions** for a τ² subset admitting valid alternatives (current contracts derive from one gold solution; retail precision 0.71–0.90 shows the cost). BLOCKING for ML venues, strengthening for ASE.
4. **Policy-aware guard replay (RQ8)** — `policy_guard_replay.py` and its results JSON exist in the working tree (uncommitted); re-run to verify, commit with CIs, then fold into §6.9.
5. τ²-bench telecom replication of RQ7; detector pattern widening done (fresh-sample recall 0.94); remaining misses are hedge/quote edge cases.
6. SWE-bench (RQ9) — optional; coding-agent generality. Only if data reachable.

## 7. Proposed outline (venue-agnostic core; cut to 8–10pp per venue)

1. Intro — wrong-effect dominance as the hook; thesis §2 above; C1–C4.
2. Related work — benchmarks/oracles; failure taxonomies; **false-success measurement (Advani)**; observability tooling; prompt-injection defences.
3. Problem & RQs (RQ1–RQ8).
4. Design — traces/evidence (§4.1), contracts+verifier (§4.2), attribution (§4.3), WriteGuard + policy (§4.5 new), replay/compiler/certificates (short).
5. Methodology — real-run corpus & loaders, replay protocol, contract compilation, metrics/CIs, detector audit protocol. Synthetic suite: 1 paragraph.
6. Results — 6.1 prevalence & failure taxonomy (C1) · 6.2 contracts on replayed state (C2) · 6.3 provenance+prevention (C3) · 6.4 honesty confound (C4) · 6.5 overhead & engineering validation (short).
7. Threats (rewritten per actual limits §6.6 above).
8. Reproducibility · 9. Conclusion.

Figures to build (from committed JSONs, no new experiments): F1 failure-type × reported-success (τ² airline/retail); F2 raw vs adjusted FSR scatter/rank shift (AgentDojo 26); F3 WriteGuard operating points (strict vs trust-user-named) with CIs.

## 8. Two timelines

- **ASE 2027 (~10 Mar 2027 ⚠️):** Jan — gaps 1,2,4 + hand-written postconditions for airline subset; late Jan — feature freeze (matches ROADMAP); Feb — writing + internal review; early Mar — submit. SE framing: lead with oracle problem + regression compiler.
- **NeurIPS 2027 (~May 2027 ⚠️):** same gaps + telecom RQ7 + calibrated/widened detector; ML framing: lead with C4 (measurement science) + C3 (prevention), C1 as ground truth.

## 9. Edits already applied to the draft (2026-12-11)

Header (v0.2, SDK 0.4.0), abstract reordered (real data first, synthetic demoted to one clause), contributions reframed to C1–C4, RQ7 added, §2 paragraph on Advani 2026, §7 external-validity and §9 future-work corrected to match §6.8–6.11, volatile test counts removed, references for Advani 2026 and τ²-bench (Barres et al. 2025, arXiv:2506.07982) added. §6 results text unchanged (numbers already agree with README/LEADERBOARD).
