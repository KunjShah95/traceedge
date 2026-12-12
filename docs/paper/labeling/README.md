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
   from `label_audit_trace_level.csv`; prior labels withheld). Discuss
   pilot disagreements against the construct, amend this README if the
   construct wording needs it, then freeze the wording before the main run.
3. **Main run.** Fresh rows (not used to fit detector patterns), sampled
   with the same stratification as the original audit (detector-positive /
   detector-negative) and recorded before labelling. Each rater fills only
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
5. **Adjudication.** Disagreements go to a third adjudicator (or structured
   consensus discussion of the two raters, with the adjudicator breaking
   remaining ties). Only then is `adjudicated_label` filled.
   Adjudication notes go in `notes`. Detector precision/recall are then
   recomputed against `adjudicated_label` — never against rater1 alone.
6. **Release.** Keep the sheet, this protocol, and the kappa output
   together. Any paper number derived from these labels must say
   "two independent human raters, Cohen's kappa = … (n = …)" — and nothing
   less specific.

## Files

- `rater_sheet.csv` — 30 pilot example rows (`id` = trace id,
  `claim_text` = post-write claims) with columns
  `id, claim_text, rater1_label, rater2_label, adjudicated_label, notes`.
  Rater/adjudicated columns are intentionally blank.
- `kappa.py` — stdlib-only Cohen's kappa between two label columns.
  Usage: `python kappa.py rater_sheet.csv`
  (`--rater1/--rater2` to change columns, `--bootstrap N` for the CI).
  Rows with a missing label on either side are skipped and counted.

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
