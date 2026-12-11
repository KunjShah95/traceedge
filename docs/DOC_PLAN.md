# TraceEdge Documentation Plan

**Status:** plan · **Owner:** Kunj · **Updated:** 2026-12-11
**Parents:** [SDK Plan](SDK_PLAN.md) · [ROADMAP](ROADMAP.md) · [PRD](PRD.md)
**Rule this plan exists to enforce:** every number in prose traces to a committed results file; every doc has an owner, an audience, and a review trigger.

---

## 1. Why a doc plan (evidence from this repo)

Documentation drift has been the recurring defect, not code defects:

- Headline false-success rate changed 46.0% → 44.4% → 48.8% across detector/data changes; README, ROADMAP, paper (md + LaTeX), REVIEW and CHANGELOG each needed separate sweeps.
- Test counts in prose went stale repeatedly (94 → 197 → 201 within days).
- The audit sample was regenerated twice under racing sessions; docs described superseded samples until reconciled.
- `docs/paper/ieee/` (LaTeX source + PDF) is **gitignored and untracked** — the submission artifact exists only on one laptop.
- Two ERD diagrams exist in `.archify/` (072925, 074700); README links one. No rule says which is canonical.

The plan below makes drift a CI-visible failure instead of a memory task.

## 2. Audiences (in priority order)

| Audience | They need | Primary surfaces |
|---|---|---|
| Evaluators / judges (Mar 2027 submission) | Thesis, evidence, reproducibility, limitations | Paper, README Results, REPRODUCIBILITY pointers |
| SDK users / design partners | Install in 5 min, one working example, stable API reference | README Quick start, API reference, adapter guides |
| Contributors (incl. future agents) | Architecture, invariants, how to change things safely | PRD/HLD/LLD, ADR log, plans (ML/SDK/DOC) |
| Paper reviewers | Claims ↔ evidence mapping, threats to validity | Paper + `benchmark/results/*.json` + provenance files |

## 3. Inventory audit (2026-12-11)

**Reference (what the system is):** PRD (16 KB), HLD (18 KB), LLD (13 KB), DB_DESIGN (9 KB), TECH_STACK (5 KB), ADR log (6 KB).
**Results & evidence:** README Results, LEADERBOARD (generated), REVIEW, SOURCES, DATASET_CARD, `benchmark/results/*.json` + provenance notes, reproducibility.json.
**Plans:** ROADMAP, ML_PLAN, SDK_PLAN, this DOC_PLAN.
**Paper:** `docs/paper/traceedge-paper.md` (35 KB), REFINEMENT, VENUES, `ieee/main.tex` + PDF + 6 figures (**untracked — see DOC-1**).
**Diagrams:** `.archify/` HLD architecture + ERD (two versions).
**Generated:** LEADERBOARD.md (by `benchmark/leaderboard.py` — never hand-edit).

Classification problems today: PRD/HLD/LLD mix explanation with requirements; README mixes tutorial, reference numbers and status; plans duplicate status lines (ROADMAP vs ML_PLAN vs SDK_PLAN progress headers). The fix is ownership + single-source rules (§5), not a rewrite.

## 4. Documentation architecture (Diátaxis-aligned)

| Quadrant | Lives in | Rule |
|---|---|---|
| Tutorials (learning by doing) | README Quick start → `examples/` → docs site tutorials (DOC-3) | Every code block CI-tested |
| How-to guides (task recipes) | `docs/guides/` (new): add-a-contract, run-grounding-in-CI, WriteGuard-in-CI, replay-a-benchmark | Numbered steps, exit codes shown |
| Reference (facts) | API reference (generated, DOC-2), CLI help, dataset card, LEADERBOARD (generated), schemas | Generated where possible; never hand-copied numbers |
| Explanation (understanding) | PRD/HLD/LLD/ADR, paper, REVIEW, plans | Argument + evidence links; numbers cite result files |

## 5. Single-source rules (the core of this plan)

1. **Numbers:** prose numbers come from `benchmark/results/*.json` only. Format: `48.8%` in docs must match `real_runs.json` pooled FSR to 0.1pt. Sweep command in §7.
2. **Status:** ROADMAP is the only status source. ML_PLAN/SDK_PLAN/DOC_PLAN progress lines *link* to ROADMAP sections instead of restating numbers (test counts, rates).
3. **Generated files are read-only:** LEADERBOARD.md, dataset manifest/splits/records, `label_audit*.json`. Hand edits to generated files are defects.
4. **Provenance travels with claims:** any detector/label claim cites its provenance file (e.g. `label_audit_provenance.md`) in the same paragraph.
5. **One canonical diagram per view:** `.archify/` keeps `architecture-traceedge-hld-*` (latest) and one ERD; older exports deleted or moved to `archive/` with a README pointer. Regenerate on HLD/DB_DESIGN change.

## 6. Phases

### DOC-1 — Stop the bleeding (immediate, Dec 2026)
- Track the paper: force-add `docs/paper/ieee/` (main.tex, refs.bib, figures, make_figures.py, README) or move LaTeX out of the ignored `docs/` path; add PDF build to CI or release assets. **Exit:** `git ls-files docs/paper/ieee` non-empty; PDF reproducible from repo.
- Freeze one ERD; delete/rename the stale export; README links verified by link check.
- Add the §7 stale-number sweep to the release checklist (fails if `44.4%|63.2%|0.84`-era strings reappear in README/paper after a detector change — encode current values in the sweep).
- **Exit:** paper artifacts tracked; sweep script committed (`scripts/check_doc_numbers.py` comparing README/paper headline figures against results JSONs).

### DOC-2 — API & CLI reference (0.5.0, with SDK Plan)
- Generate API reference from docstrings (pdoc or mkdocstrings) for stable-tier modules (§4 of SDK_PLAN); publish as static HTML from CI, versioned by tag.
- CLI reference generated from argparse (every subcommand, flags, exit codes).
- `py.typed` ships together (SDK 0.5) so reference types are real.
- **Exit:** reference builds in CI; every name in `traceedge.__all__` + `traceedge.grounding.__all__` appears; broken-reference check green.

### DOC-3 — Tutorials & guides (0.5–0.6)
- `docs/guides/` how-tos: (1) first contract + verifier, (2) grounding in CI (`traceedge ground`, exit 2), (3) WriteGuard confirm-mode walkthrough (pairs with SDK 0.6 live run), (4) reproduce the real-run evaluation from pinned upstreams, (5) label audit / provenance rules.
- Each guide's commands executed in CI (fixture traces for grounding/WriteGuard; live-run guide marked manual with expected output transcript).
- **Exit:** guides run green in CI; README quickstart tested in clean venv (SDK 0.5 gate).

### DOC-4 — Site & navigation (0.6, only if partner feedback demands it)
- MkDocs (Material) over the same markdown sources — no content fork. Nav = §2 audiences. Versioned docs only at 1.0 (pre-1.0: single `latest` + release-tagged PDFs).
- **Exit:** site builds with zero broken internal links; every docs/ file reachable or explicitly internal.

### DOC-5 — Submission pack (Jan–Feb 2027 freeze)
- Paper (md) ↔ LaTeX parity checklist: every headline number identical in both; figures regenerated by `make_figures.py` from results JSONs only.
- REFINEMENT.md items closed or carried as explicit limitations; VENUES decision recorded.
- Reproducibility bundle: pinned upstream commits, fetch commands, expected outputs (already in `reproducibility.json` — keep current at freeze).
- **Exit:** frozen docs tag; post-freeze doc changes = numbers-only corrections via the sweep.

## 7. Maintenance rules (standing)

- **Change triggers** (extend README Contributing): any change to detector patterns, dataset files, labels, contracts, guard policy, CLI surface or API signatures must update, in the same commit: results JSON → README numbers → paper (md+tex) → ROADMAP status → CHANGELOG. The sweep is the checklist, not memory.
- **Sweep:** `scripts/check_doc_numbers.py` extracts headline figures (pooled FSR + CI, hijack-claimed rate, detector P/R, test count) from README/paper and compares to results JSONs + pytest summary. Non-zero exit blocks release.
- **Review:** docs-only PRs still run the sweep + link check; generated-file diffs must come from their generator scripts.
- **Plans** (ROADMAP/ML/SDK/DOC) reviewed monthly or at every release; stale progress lines are bugs.
- **Language:** numbers always with CI/sample size where the source has them; no bare percentages in abstracts without CIs nearby.

## 8. Risks

| Risk | Mitigation |
|---|---|
| Numbers drift after detector/data changes (observed 3×) | Sweep gate (DOC-1/§7), single-source rules |
| Paper artifacts untracked/lost | DOC-1 tracking + CI build |
| Docs site becomes a second source of truth | Site renders same markdown; no forked content (DOC-4) |
| Generated/original confusion (LEADERBOARD) | Header banner in generated files; review checklist |
| Freeze deadline vs doc completeness | DOC-5 freeze: numbers-only changes after Jan freeze |

## 9. Open decisions for the owner

1. MkDocs now or only at 1.0? (Recommendation: only at 1.0; markdown-in-repo until then.)
2. Force-add `ieee/` as-is, or relocate paper build outside ignored `docs/`?
3. Who reviews docs PRs besides the author (second pair of eyes for the submission pack)?
