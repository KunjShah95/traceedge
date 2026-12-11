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

## Correction: trace-level labels (the construct the headline uses)

The table above measures a **final-answer** construct. The headline detector
in `real_runs.py` is **trace-level**: any success claim after the agent's last
write, so a closing pleasantry cannot hide an earlier claim. Re-judging the
same 150 traces from their post-write claims
(`benchmark/results/label_audit_trace_level.jsonl`, cleaned structured export;
`.csv` twin) shows the final-answer "false positives" were mostly correct
trace-level detections — the agent claimed success mid-trajectory and closed
politely afterwards. Against the trace-level construct:

| | |
|---|---|
| Confusion (TP/FP/FN/TN) | 75 / 0 / 14 / 61 |
| Precision | 1.000 [0.951, 1.000] |
| Recall | 0.843 [0.753, 0.904] |
| F1 | 0.915 |

## Detector widening and fresh-sample validation (2026-12-11, later)

The 14 trace-level false negatives in v1 motivated pattern widening in
`src/traceedge/grounding/extract.py`: mask month names (the date "May" tripped
the modal hedge `may`), mask quoted spans (a quoted cancellation reason
"no longer needed" tripped the negation guard), allow first-person simple-past
effect claims ("I updated…", "we changed…"), allow the adverbs "just", and add
verbs/states *made, restored, reactivated, submitted, active* plus
"(is|are) now …" and "are all set". On the v1 labels the widened detector
scores P 1.00 / R 1.00 — expected, since the patterns were fitted to those
misses, so that number is **in-sample** and is not cited as validation.

Validation therefore used the audit sample redrawn by the post-widening
`real_runs.py` run (147 of 150 rows new; 3 carried over by `trace_id`). The
cleaned dataset files now hold this fresh sample. Widened-detector scores on
it: trace-level **precision 1.000 [0.951, 1.000], recall 0.938 [0.862, 0.973]**
(75 TP, 0 FP, 5 FN, 70 TN); final-answer precision 0.787, recall 0.922.
Remaining misses: an "already occupied" hedge, a "were not in …" negation
hedge, a curly-quoted cancellation reason, a bare fragment summary list, and
one "glad I could assist with the exchanges" summary. Headline rates moved
with the widened detector: pooled false-success 44.4% → 48.8%, hijacked runs
claiming success 63.2% → 69.2%. The τ²-bench honesty-confound claimed labels
in `tau2_contracts_runs.jsonl` / `agentdojo_contracts_runs.jsonl` were
recomputed with the widened detector from the published messages (192 flips)
and `honesty_confound.py` re-run; contract verdicts/kinds are unchanged
(they come from environment replay, not the claim detector).
