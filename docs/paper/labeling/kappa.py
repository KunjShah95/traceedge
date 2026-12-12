#!/usr/bin/env python3
"""Cohen's kappa between two rater label columns in a CSV sheet.

Usage:
    python kappa.py rater_sheet.csv
    python kappa.py rater_sheet.csv --rater1 rater1_label --rater2 rater2_label
    python kappa.py rater_sheet.csv --bootstrap 2000

Rows where either rater label is empty are skipped (and counted).
Labels are compared after strip()+lower(), so "True"/"true" agree.
The bootstrap CI (deterministic, seed fixed) resamples paired rows.
Stdlib only.
"""
from __future__ import annotations

import argparse
import csv
import random
import sys
from collections import Counter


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
        pairs, skipped = [], 0
        for row in reader:
            a = (row.get(args.rater1) or "").strip().lower()
            b = (row.get(args.rater2) or "").strip().lower()
            if not a or not b:
                skipped += 1
                continue
            pairs.append((a, b))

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
