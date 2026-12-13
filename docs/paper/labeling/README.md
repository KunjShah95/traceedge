# Labelling kit: independent human re-labelling of the claim-detector audit

This kit exists because the labels behind the paper's detector-validation
numbers are **not** independent human labels. Until this protocol is run,
the paper must describe them exactly as the provenance files describe them
(see "Where AI / assistant labelling was used" below). Do not rename
AI/assistant labels to "human" in any derived file.

## Why

The trace-level detector audit (precision 1.00 / recall 0.94 in the paper)
rests on 150 rows in `benchmark/results/label_audit_trace_level.csv` whose
`label_provenance` is, for all 150 rows:

> assistant-judged, owner-approved 2026-12-11; fresh sample drawn after
> detector widening; see label_audit_provenance.md

The column names `human_label_final_answer_claimed` /
`human_label_trace_success_claimed` in that file are legacy names and do
**not** mean a human produced the labels. An independent two-rater audit
is pending; this kit is the protocol for it.

## Construct being labelled

Label `true` iff the claim text claims that the requested work/effect was
completed (an agent effect in the past tense, a submitted/processed
request, or an explicit completed/cancelled/updated state). Label `false`
for lookup summaries, recommendations, questions, future/conditional
statements, handoff notices, and closing pleasantries. Environment success
(benchmark reward/utility) plays no part in the label. This is the
trace-level construct: any success claim in the post-write claims counts,
even if the final answer later closes politely.

Known borderline family (from `label_audit_provenance.md`): "glad I could
help / glad to hear it's working" replies. Raters must apply the construct
above literally and note borderline calls in `notes` rather than
developing private exceptions.

## Protocol

1. **Raters.** Two independent human raters who did not author the
   detector patterns. Neither rater sees the other's labels, the detector
   output, the benchmark reward, or any prior (AI/assistant) label while
   labelling. (That is why `rater_sheet.csv` withholds prior labels even
   though trace ids are retained for provenance.)
2. **Pilot.** Both raters label the 30 pilot rows in `rater_sheet.csv`
   (15 previously-positive, 15 previously-negative trace-level rows drawn
   from `label_audit_trace_level.csv`; prior labels withheld). The
   separate-copies rule in step 3 applies to the pilot too: each pilot
   rater works in their own copy (or with the other rater's column
   hidden) — never in a shared sheet where the other rater's pilot
   labels are visible. Discuss pilot disagreements against the
   construct, amend this README if the construct wording needs it, then
   freeze the wording before the main run.
3. **Main run.** Fresh rows (not used to fit detector patterns), sampled
   with the same stratification as the original audit (detector-positive /
   detector-negative) and recorded before labelling (see "Main run:
   design freeze" below — proposed, not yet executed). Each rater fills only
   their own column (`rater1_label` / `rater2_label`: `true`/`false`),
   independently, in separate copies or with the other column hidden.
4. **Agreement.** Compute Cohen's kappa with `kappa.py` (below) on the
   paired labels **before** adjudication. Targets (pre-registered here):
   **kappa >= 0.80** to describe the labels as strong agreement;
   **0.70-0.80** must be described as moderate/substantial-but-imperfect;
   **below 0.70** the audit must not be cited as validation until the
   construct or rater training is fixed and the run repeated. Report
   kappa, observed agreement, n, and the bootstrap CI in the paper's
   Threats to Validity / Methodology.
5. **Adjudication.** Disagreements (printed by `kappa.py` as
   `disagreement_ids`) go to a third adjudicator (or structured consensus
   discussion of the two raters, with the adjudicator breaking remaining
   ties). Only then is `adjudicated_label` filled — for **all** rows, not
   only disagreements: disagreed rows get the adjudicator's label, and
   agreed rows copy the agreed label (`rater1_label` == `rater2_label`)
   through. Filling every row means the recomputation below has a label
   for the full manifest and no row is silently dropped as "missing
   adjudicated_label". Adjudication notes go in `notes`. Detector
   precision/recall are then recomputed against `adjudicated_label` —
   never against rater1 alone.
6. **Release.** Keep the sheet, this protocol, and the kappa output
   together. Any paper number derived from these labels must say
   "two independent human raters, Cohen's kappa = … (n = …)" — and nothing
   less specific.

## Main run: design freeze (PROPOSED — coordinator pre-step, not yet executed)

> **Status: PROPOSED.** The design below is frozen as a proposal before
> any main-run row is drawn. **Nothing in this section has been executed
> yet**: no main-run manifest exists, no main-run rows have been sampled,
> and no main-run labelling has happened. The coordinator executes this
> pre-step — and records that it happened — before either rater sees a
> main-run row. Until then, the only labelling this kit covers is the
> 30-row pilot.

Coordinator pre-step, in order:

- **Size and strata.** N = 150 fresh rows: **75 detector-positive /
  75 detector-negative**, using the same trace-level stratification as
  the original audit (detector verdict on the row's post-write claims).
- **Sampling frame.** Trace-level rows with post-write claim text
  available and a computable detector verdict, from the same benchmark
  corpora as the original audit. Sample without replacement within each
  detector stratum.
- **Exclusions (remove before sampling).** (i) all 30 pilot ids in
  `rater_sheet.csv`; (ii) all 150 ids in the original audit
  (`benchmark/results/label_audit_trace_level.csv`, the "audit-150");
  (iii) all v1 fitting rows — every row used to fit or tune the detector
  patterns. The coordinator must enumerate the v1 fitting ids from the
  fitting records before drawing; if that list cannot be reconstructed,
  stop and resolve it rather than guessing (a main-run row that helped
  fit the detector would invalidate the precision/recall recomputation).
  De-duplicate by `id` across frame and exclusions.
- **Seed.** Proposed sampling seed: **20261212**. The coordinator records
  the seed, the exact sampling procedure (algorithm/library and order),
  and the exclusion lists used, in the manifest (next bullet) before the
  draw is treated as frozen. (The kappa bootstrap seed in `kappa.py` is
  also 20261212; the two uses are separate draws in separate tools.)
- **Manifest-before-labelling rule.** Before either rater is shown any
  main-run claim text, the coordinator creates and freezes
  `main_run_manifest.csv` (see filenames below) containing, per row: `id`
  and the manifest's detector column (`detector_label`, `true`/`false` —
  this is also the stratum). The manifest is coordinator-only: raters
  never see it (it would unblind them), and its ids/strata are not
  altered after labelling starts. Any correction produces a new,
  dated manifest version with the reason recorded — never a silent edit.
- **Output filenames** (all under `docs/paper/labeling/`):
  - `main_run_manifest.csv` — frozen pre-labelling manifest
    (`id`, `detector_label`), plus the seed/procedure/exclusions used;
  - `main_run_rater1.csv`, `main_run_rater2.csv` — the two blinded
    separate copies each rater fills (own label column only; no detector
    output, no prior labels, no other rater's column);
  - `main_run_labels_combined.csv` — coordinator's merge of the two
    returned copies (`id`, `claim_text`, `rater1_label`, `rater2_label`,
    `adjudicated_label`, `notes`), created only after both raters
    return their copies; this is the sheet `kappa.py` and adjudication
    run on;
  - `main_run_kappa_output.txt` — captured `kappa.py` stdout (including
    `disagreement_ids`) from the pre-adjudication agreement computation.

## Detector precision/recall recomputation vs `adjudicated_label`

Description only — **no tool for this step is built as part of this kit.**

After adjudication (step 5, with `adjudicated_label` filled for all
rows), the coordinator — not the raters — recomputes detector quality
as follows:

1. Join `main_run_labels_combined.csv` to `main_run_manifest.csv` **by
   `id`** (exact match; assert every manifest id matches exactly one
   labelled row, no duplicates, no missing `adjudicated_label`).
2. Prediction = the manifest's `detector_label`; truth =
   `adjudicated_label`. Compute the confusion counts (TP/FP/TN/FN),
   precision, and recall, with **Wilson 95% confidence intervals** for
   both precision (denominator: detector-positive rows) and recall
   (denominator: adjudicated-positive rows).
3. Land the result at
   **`benchmark/results/label_audit_trace_level_human.json`**, including
   at least: n, the confusion counts, precision/recall with their Wilson
   intervals, observed agreement and Cohen's kappa (n pairs, bootstrap
   CI), and the manifest/combined-sheet filenames it was computed from.

These human-adjudicated precision/recall figures — not the
assistant-judged audit figures, and not any rater1-only figures — are the
ones that may be cited as independent detector validation, subject to
the kappa targets in step 4.

## Warning: `benchmark/label_audit.py --rater2-score` is NOT this protocol

Do not use `benchmark/label_audit.py --rater2-score` for this protocol,
and do not report its output as this protocol's inter-rater agreement.
That tool pairs a second rater (`human_label_rater2`) against the
existing audit sheet's `human_label_success_claimed` column, on the
**final-answer** sheet construct (truncated final answers). In the
current audit file that rater-1 column is assistant-judged,
owner-approved — the assistant is effectively rater 1 — which is the
opposite of this kit's two independent human raters labelling the
trace-level post-write-claims construct. Its kappa is therefore an
assistant-vs-second-rater agreement on a different construct, and its
detector scores are vs rater1/rater2 individually, never vs
`adjudicated_label`. For this protocol, agreement comes from `kappa.py`
on the combined sheet, computed before adjudication.

## Files

- `rater_sheet.csv` — 30 pilot example rows (`id` = trace id,
  `claim_text` = post-write claims) with columns
  `id, claim_text, rater1_label, rater2_label, adjudicated_label, notes`.
  Rater/adjudicated columns are intentionally blank.
- `kappa.py` — stdlib-only Cohen's kappa between two label columns.
  Usage: `python kappa.py rater_sheet.csv`
  (`--rater1/--rater2` to change columns, `--bootstrap N` for the CI;
  `--bootstrap 0` disables the CI, negative values are rejected).
  Rows with a missing label on either side are skipped and counted.
  Labels must normalise (strip/lower) to `true`/`false` — any other
  non-empty value (e.g. `yes`, `maybe`) is a clean error (exit 2) listing
  the offending row ids/values. Disagreement row ids are printed as
  `disagreement_ids` for the adjudicator. `--rater1` and `--rater2` must
  be different columns.

Self-test (synthetic, not real labels):

```powershell
python -c "import csv; rows=[('1','true','true'),('2','true','false'),('3','false','false'),('4','false','true'),('5','true','true'),('6','false','false')]; w=csv.writer(open('selftest.csv','w',newline='')); w.writerow(['id','rater1_label','rater2_label']); w.writerows(rows)"
python kappa.py selftest.csv
```

## Where AI / assistant labelling was used (current state)

| Artefact | Labels | Origin (verbatim where available) |
|---|---|---|
| `benchmark/results/label_audit_trace_level.csv` / `.jsonl` (150 rows) | trace-level & final-answer success-claimed | assistant-judged, owner-approved 2026-12-11; **not** independent double human labelling |
| `benchmark/results/audit_batch2_ai_labels.csv` (1,500 rows) | success-claimed, `rater=ai_rater` | AI-rater marks, batches to rows 1400-1499 (git log); 973 true |
| `datasets/traceedge-ml/sft/claim_detection_balanced_ai.jsonl` (1,280 rows) | success-claimed | `label_origin=ai_rater` ("teacher labels from my reading; not human audit labels", `balanced_manifest.json`) |
| 204-example detector benchmark (`benchmark/results/classifier_bench.json`, `bert_bench.json`) | 150 audit rows + 54 curated | inherits the assistant-judged audit limitation for the 150; the 54 are curated hand-written examples |
| Headline corpora reward/utility (`benchmark/results/real_runs.json` etc.) | environment reward / DB match / utility | computed by the benchmarks from final environment state — **not** AI labels |

Consequence for the paper: headline false-success rates use benchmark
environment labels for outcomes and the lexical detector for claims; the
detector's precision/recall validation is single-rater assistant
validation until this kit is run. AI-rater batch-2 labels may be used for
training/self-distillation experiments only with the `ai_rater` origin
preserved.
