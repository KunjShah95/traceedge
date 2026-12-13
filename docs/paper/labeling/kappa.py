#!/usr/bin/env python3
"""Cohen's kappa between two rater label columns in a CSV sheet.

Usage:
    python kappa.py rater_sheet.csv
    python kappa.py rater_sheet.csv --rater1 rater1_label --rater2 rater2_label
    python kappa.py rater_sheet.csv --bootstrap 2000

Rows where either rater label is empty are skipped (and counted).
Labels are compared after strip()+lower(), so "True"/"true" agree.
Any other non-empty label (e.g. "yes", "maybe") is an error: the
offending row ids/values are listed on stderr and the exit code is 2.
Disagreement row ids are printed so adjudicators can find those rows
(the `id` column if present, else `trace_id`, else the 1-based data-row
ordinal as `#<n>`). The bootstrap CI (deterministic, seed fixed)
resamples paired rows. Stdlib only.
"""
from __future__ import annotations

import argparse
import csv
import random
import sys
from collections import Counter

VALID_LABELS = {"true", "false"}


def kappa(pairs):
    """Cohen's kappa for a list of (label1, label2) pairs; None if empty."""
    n = len(pairs)
    if n == 0:
        return None
    agree = sum(1 for a, b in pairs if a == b)
    po = agree / n
    c1 = Counter(a for a, _ in pairs)
    c2 = Counter(b for _, b in pairs)
    labels = set(c1) | set(c2)
    pe = sum((c1.get(lab, 0) / n) * (c2.get(lab, 0) / n) for lab in labels)
    if pe >= 1.0:
        return 1.0 if po == 1.0 else 0.0
    return (po - pe) / (1.0 - pe)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("csv_path")
    ap.add_argument("--rater1", default="rater1_label")
    ap.add_argument("--rater2", default="rater2_label")
    ap.add_argument("--bootstrap", type=int, default=2000,
                    help="resamples for 95%% CI (0 disables)")
    args = ap.parse_args(argv)

    if args.bootstrap < 0:
        print(f"error: --bootstrap must be >= 0 (got {args.bootstrap})",
              file=sys.stderr)
        return 2
    if args.rater1 == args.rater2:
        print("error: --rater1 and --rater2 must be different columns "
              f"(both are {args.rater1!r})", file=sys.stderr)
        return 2

    try:
        with open(args.csv_path, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            if reader.fieldnames is None:
                print("error: empty CSV / no header", file=sys.stderr)
                return 2
            for col in (args.rater1, args.rater2):
                if col not in reader.fieldnames:
                    print(f"error: column {col!r} not in {reader.fieldnames}",
                          file=sys.stderr)
                    return 2
            id_col = next((c for c in ("id", "trace_id")
                           if c in reader.fieldnames), None)
            pairs, pair_ids, skipped, invalid = [], [], 0, []
            for ordinal, row in enumerate(reader, start=1):
                row_id = ((row.get(id_col) or "").strip()
                          if id_col else "") or f"#{ordinal}"
                a = (row.get(args.rater1) or "").strip().lower()
                b = (row.get(args.rater2) or "").strip().lower()
                bad = False
                for col, val in ((args.rater1, a), (args.rater2, b)):
                    if val and val not in VALID_LABELS:
                        invalid.append(f"row {row_id!r}: {col}={val!r}")
                        bad = True
                if bad:
                    continue
                if not a or not b:
                    skipped += 1
                    continue
                pairs.append((a, b))
                pair_ids.append(row_id)
            if invalid:
                print("error: invalid label(s); only 'true'/'false' "
                      "(after strip/lower) or empty allowed:",
                      file=sys.stderr)
                for entry in invalid:
                    print(f"  {entry}", file=sys.stderr)
                return 2
    except FileNotFoundError:
        print(f"error: file not found: {args.csv_path}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"error: cannot read {args.csv_path}: {exc.strerror or exc}",
              file=sys.stderr)
        return 2

    n = len(pairs)
    if n == 0:
        print("error: no complete label pairs", file=sys.stderr)
        return 2
    agree = sum(1 for a, b in pairs if a == b)
    k = kappa(pairs)
    print(f"n_pairs: {n}  (skipped {skipped} rows with a missing label)")
    print(f"observed_agreement: {agree / n:.4f} ({agree}/{n})")
    print(f"cohens_kappa: {k:.4f}")
    print(f"rater1_counts: {dict(sorted(Counter(a for a, _ in pairs).items()))}")
    print(f"rater2_counts: {dict(sorted(Counter(b for _, b in pairs).items()))}")
    disag = [(a, b) for a, b in pairs if a != b]
    if disag:
        print(f"disagreements: {len(disag)}  sides: "
              f"{dict(sorted(Counter(disag).items()))}")
        disag_ids = [pair_ids[i] for i, (a, b) in enumerate(pairs) if a != b]
        print(f"disagreement_ids: {disag_ids}")
    if args.bootstrap and n > 1:
        rng = random.Random(20261212)
        boots = []
        for _ in range(args.bootstrap):
            sample = [pairs[rng.randrange(n)] for _ in range(n)]
            boots.append(kappa(sample))
        boots.sort()
        lo = boots[int(0.025 * (len(boots) - 1))]
        hi = boots[int(0.975 * (len(boots) - 1))]
        print(f"bootstrap_95ci: [{lo:.4f}, {hi:.4f}] "
              f"({args.bootstrap} resamples, seed 20261212)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
