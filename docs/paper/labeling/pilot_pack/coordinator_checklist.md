# Coordinator checklist — TraceEdge labelling pilot (30 rows)

> **Coordinator only. Never send this file to a rater.**
> The same applies to `coordinator_key.csv` (see warning below). Raters
> receive only `instructions.md` plus their own single sheet.

## Contents of this pack

| File | Send to raters? |
|---|---|
| `instructions.md` | Yes — to both raters |
| `rater1_sheet.csv` | Yes — to rater 1 only |
| `rater2_sheet.csv` | Yes — to rater 2 only |
| `coordinator_key.csv` | **No. Never.** |
| `coordinator_checklist.md` (this file) | **No.** |

`coordinator_key.csv` columns: `id`, `claim_text`, `detector_label`,
`prior_trace_label` (first line is the CSV header — no warning rows in
the file; this checklist is the warning). Its labels come from
`benchmark/results/label_audit_trace_level.csv`, joined by `trace_id`
to the pilot `id` (`detector_says_success_claimed` -> `detector_label`,
`human_label_trace_success_claimed` -> `prior_trace_label`, normalised
to lower-case `true`/`false`). Verified at pack creation: 30/30 pilot
rows matched that file by id, and 30/30 matched by `claim_text`
(= its `post_write_claims`), with no mismatches (15 `true` / 15
`false` on both label columns). Keep `coordinator_key.csv` stored
separately from anything sent out, and do not attach or zip this whole
folder for sending.

## 1. Send

- [ ] Send rater 1 **only** `instructions.md` + `rater1_sheet.csv`.
- [ ] Send rater 2 **only** `instructions.md` + `rater2_sheet.csv`.
- [ ] Send each file individually — never the whole `pilot_pack/`
      folder, never both sheets together, and never
      `coordinator_key.csv` or this checklist.
- [ ] Remind each rater (without discussing any row): work
      independently, fill only their own label column, use `notes`
      only for borderline rows, return the same filename.

## 2. Receive and check returns

- [ ] Confirm each returned sheet still has 30 rows in the original
      order, with `id`/`claim_text` unchanged.
- [ ] Confirm every label is exactly `true` or `false` (lower case);
      chase up blanks or any other values before merging.

## 3. Merge

- [ ] Create one merged CSV with columns:
      `id,claim_text,rater1_label,rater2_label,adjudicated_label,notes`
      (leave `adjudicated_label` blank at this stage).
- [ ] Join the two returned sheets **by `id`** (do not assume row
      position alone is safe): take `rater1_label` from
      `rater1_sheet.csv` and `rater2_label` from `rater2_sheet.csv`;
      check both sheets' `id`/`claim_text` agree row-for-row.
- [ ] Combine rater notes into `notes` without losing either
      (e.g. `R1: ... | R2: ...`).
- [ ] Sanity-check the merged file: 30 rows, no missing ids, no
      duplicate ids, no missing paired labels.

## 4. Agreement (`kappa.py`, before adjudication)

Run from the repository root (`C:\TRACEBUILD`), on the merged file:

```
python docs/paper/labeling/kappa.py <merged.csv>
```

- [ ] Run it **before** any adjudication, and save the full output
      (e.g. as `kappa_output.txt` next to the merged file).
- [ ] Record n pairs, observed agreement, Cohen's kappa and the
      bootstrap CI.
- [ ] Note the `disagreement_ids:` line exactly — it lists the ids
      the adjudicator must resolve.

## 5. Adjudication

- [ ] Give a third person (the adjudicator) the merged sheet and the
      `disagreement_ids` list — **without** `coordinator_key.csv`
      columns or any other label information.
- [ ] The adjudicator fills `adjudicated_label` for **all 30 rows**:
      for disagreed rows, their own label; for agreed rows, the agreed
      label copied through. Borderline reasons go in `notes`.
- [ ] Check afterwards: 30/30 `adjudicated_label` values present, each
      exactly `true` or `false`.

## 6. Return artefacts (keep together)

- [ ] Returned `rater1_sheet.csv` (rater 1's completed copy)
- [ ] Returned `rater2_sheet.csv` (rater 2's completed copy)
- [ ] Merged CSV (`id,claim_text,rater1_label,rater2_label,adjudicated_label,notes`)
- [ ] Saved `kappa.py` output (`kappa_output.txt`)
- [ ] `coordinator_key.csv` — retained by the coordinator only; store
      it with the artefacts above but never circulate it to raters or
      the adjudicator
- [ ] This checklist and `instructions.md` as sent

## Quick send summary

Rater 1 gets `instructions.md` + `rater1_sheet.csv` only. Rater 2 gets
`instructions.md` + `rater2_sheet.csv` only. `coordinator_key.csv` and
this checklist stay with the coordinator at all times.
