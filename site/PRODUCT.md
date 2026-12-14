# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

Next.js (App Router) + Tailwind CSS v4 + shadcn/ui + Vengeance UI registry
components. Chosen by the user across successive briefs (2026-12); existing
codebase in `site/` implements it. The vanilla static version in `../website/`
and the Python dashboard in `../src/traceedge/dashboard.py` are fallback /
product surfaces, not the marketing site.

## Users

Primary: developers and evaluators shipping LLM agents (confirmed by user,
2026-12-12). Secondary: ML researchers / paper reviewers evaluating the
evidence base. Success on the marketing surface = visitor installs the SDK
and runs the demo (confirmed). Researchers must find paper-grade proof
(benchmarks with CIs, detector audits, limitations) without leaving the page.

## Product Purpose

TraceEdge is an evidence-grounded assurance layer for autonomous AI agents:
it traces what an agent did, verifies what it claims against
environment-derived evidence, attributes failures to the right span/field,
replays runs deterministically, blocks hijacked writes before execution,
and compiles incidents into signed regression certificates. It exists
because agents routinely report success the environment does not support.

## Positioning

"The model reports. The environment decides." A neighboring observability
or LLM-judge product cannot truthfully copy the mechanism: read-only
verification against replayed final state with field-level attribution
(wrong / forbidden / omitted effects), pre-execution WriteGuard provenance
blocking, and composition-adjusted honesty rates. Closest prior work
(Advani 2026; Cao et al. 2026; SABER 2025) is cited and differentiated
in `../docs/paper/COMPARISON.md` — the site must not overclaim novelty
for false-success prevalence or judge failure.

## Operating Context

Users evaluate agents built on tool-calling frameworks (τ-bench, τ²-bench,
AgentDojo class tasks), read benchmarks in papers/repos, and run CLIs in a
terminal. The site is read on desktop (primary) and phone (secondary).

## Capabilities and Constraints

- Evidence on this site must trace to committed artifacts
  (`../benchmark/results/*.json`, snapshot 2026-12-12); replay prevention
  numbers are upper bounds and must be labelled as replay.
- Detector-audit rates rest on an owner-labelled trace-level audit
  (P 1.00 / R 0.94); independent double-labelling is pending — the site
  must not present rates as human-validated beyond that.
- Hosted-model benchmark rows exist only where a run actually completed
  (OpenRouter cohort 2026-12-12; free endpoints marked by real coverage).

## Brand Commitments

- Name: TraceEdge. Voice: factual, measured, evidence-first (no hype copy,
  no invented customers/pricing).
- Accent colour is chosen per product, never a standing default (orange included).
  For TraceEdge the user directed (2026-12-13) a change off the inherited orange to
  signal teal. Visual world decisions belong to DESIGN.md / surface brief.
- Reference patterns the user named binding for craft: Manu Arora /
  Aceternity component patterns, recent.design gallery density,
  21st.dev-style component polish. Inspiration for layout/motion only;
  no third-party branding or assets.

## Evidence on Hand

- 29,477 published runs (τ-bench, τ²-bench, AgentDojo; 34 configurations)
- Replay contract agreement 2,624/2,624 on τ² airline+retail
- WriteGuard replay: 71.4% hijacks stopped (strict), 47.3% (trust rule)
- Honesty confound: failure mix explains 64–71% of raw FSR variance
- Dec-2026 detector cohort: 13 hosted + 5 local LLMs, TF-IDF, frozen
  encoders, BERT/RoBERTa fine-tunes; cross-benchmark transfer matrix
- Paper: `../docs/paper/ieee/main.tex` (IEEE conference format, 7 pp.)
