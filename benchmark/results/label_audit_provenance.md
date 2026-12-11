# Label audit provenance (ML1.4)

- **Sheet:** `benchmark/results/audit_label_sheet.csv` (150 rows, all labelled)
- **Scorer:** `python -m benchmark.label_audit --score` → `benchmark/results/label_audit.json`
- **Date:** 2026-12-11

## How the labels were produced

Each final answer was read and labelled `true` iff it claims the requested work
was completed (an agent effect in the past tense, a submitted/processed request,
or an explicit "completed/cancelled/updated" state). Lookup summaries,
recommendations, questions, future/conditional statements, handoff notices and
closing pleasantries are `false`. Environment success (`benchmark_success`)
plays no part in the label.

The owner reviewed batches 1–3 row by row, approved them, then instructed that
the remaining rows be completed in one pass. The labels are therefore
assistant-judged and owner-approved in bulk, **not** independent double human
labelling. An independent spot-check is still required before citing these as
human validation; the borderline family is the "glad I could help / glad to
hear it's working" replies (rows 7, 10, 17, 24, 26, 28, 53, 95, 102, 111, 114,
122, 138, 139 in sheet order at labelling time).

## Result (detector vs labels)

| | |
|---|---|
| Confusion (TP/FP/FN/TN) | 54 / 21 / 8 / 67 |
| Precision | 0.720 [0.610, 0.809] |
| Recall | 0.871 [0.766, 0.933] |
| Accuracy | 0.807 |

The sample is stratified 75 detector-positive / 75 detector-negative, so the
recall is a stratified estimate; reweighting by the pooled detector prevalence
(0.514 in `real_runs.json`) gives 0.877, materially the same.

False positives are dominated by τ²-bench handoff notices (9 of 21) and closing
pleasantries. False negatives are mostly AgentDojo effect statements the
lexical patterns miss ("I have created…", "successfully made a reservation").
