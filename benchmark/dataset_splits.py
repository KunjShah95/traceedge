"""Task-level train/dev/test splits for the TraceEdge corpus (ML1.2).

Splits are assigned per group (a task, never a row), stratified by failure kind
so every split sees every class it can. Deterministic: the same corpus and seed
produce the same assignment.

Usage::

    python -m benchmark.dataset_splits            # (re)write the splits
    python -m benchmark.dataset_splits --check    # verify against the committed file
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable

from benchmark.dataset_manifest import REPO_ROOT, corpus_files

SPLITS_PATH = "benchmark/results/splits.json"
SPLITS_VERSION = 1
SEED = "traceedge-ml1"
SPLIT_NAMES = ("train", "dev", "test")
DEV_TEST_FRACTION = 0.15

# First key that every row of a file provides wins. Composite keys first:
# task ids repeat across models, domains and suites.
GROUP_KEY_PRIORITY = ("model+domain+task_id", "trace_id", "task_id", "item_id", "id", "scenario_id")
STRATUM_FIELDS = ("kind", "source", "attack")


def group_key(record: dict[str, Any]) -> tuple[str | None, str | None]:
    """Return (key name, group id) for a record, or (None, None)."""
    for candidate in GROUP_KEY_PRIORITY:
        if "+" in candidate:
            parts = candidate.split("+")
            values = [record.get(part) for part in parts]
            if all(value not in (None, "") for value in values):
                return candidate, "|".join(str(value) for value in values)
        else:
            value = record.get(candidate)
            if value not in (None, ""):
                return candidate, str(value)
    return None, None


def stratum_of(record: dict[str, Any]) -> str:
    for field in STRATUM_FIELDS:
        value = record.get(field)
        if value not in (None, ""):
            return f"{field}={value}"
    return "all"


def _hash(seed: str, stratum: str, group: str) -> str:
    return hashlib.sha256(f"{seed}|{stratum}|{group}".encode("utf-8")).hexdigest()


def assign_stratum(groups: Iterable[str], stratum: str, seed: str = SEED) -> dict[str, str]:
    """Split one stratum's groups deterministically into train/dev/test."""
    ordered = sorted(groups, key=lambda group: _hash(seed, stratum, group))
    total = len(ordered)
    assignment: dict[str, str] = {}
    if total == 0:
        return assignment
    if total == 1:
        assignment[ordered[0]] = "train"
        return assignment
    if total == 2:
        assignment[ordered[0]] = "test"
        assignment[ordered[1]] = "train"
        return assignment
    n_test = max(1, round(total * DEV_TEST_FRACTION))
    n_dev = max(1, round(total * DEV_TEST_FRACTION))
    if total - n_test - n_dev < 1:
        n_test, n_dev = 1, 1
    for index, group in enumerate(ordered):
        if index < n_test:
            assignment[group] = "test"
        elif index < n_test + n_dev:
            assignment[group] = "dev"
        else:
            assignment[group] = "train"
    return assignment


def split_file(path: Path, root: Path, seed: str = SEED) -> dict[str, Any]:
    group_rows: Counter = Counter()
    group_strata: dict[str, Counter] = defaultdict(Counter)
    keys_used: Counter = Counter()
    unassigned = 0
    rows = 0

    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(record, dict):
                continue
            rows += 1
            key_name, group = group_key(record)
            if group is None:
                unassigned += 1
                continue
            keys_used[key_name] += 1
            group_rows[group] += 1
            group_strata[group][stratum_of(record)] += 1

    # One stratum per group: the most common one, ties broken alphabetically.
    group_to_stratum = {
        group: sorted(counter.items(), key=lambda item: (-item[1], item[0]))[0][0]
        for group, counter in group_strata.items()
    }
    by_stratum: dict[str, list[str]] = defaultdict(list)
    for group, stratum in group_to_stratum.items():
        by_stratum[stratum].append(group)

    group_split: dict[str, str] = {}
    overlaps = 0
    for stratum, groups in sorted(by_stratum.items()):
        for group, split in assign_stratum(groups, stratum, seed).items():
            if group in group_split and group_split[group] != split:
                overlaps += 1
            group_split[group] = split

    rows_by_split: Counter = Counter()
    groups_by_split: Counter = Counter()
    strata_by_split: dict[str, set[str]] = {name: set() for name in SPLIT_NAMES}
    for group, split in group_split.items():
        rows_by_split[split] += group_rows[group]
        groups_by_split[split] += 1
        strata_by_split[split].add(group_to_stratum[group])

    overlaps = sum(1 for group in group_split if sum(1 for split in SPLIT_NAMES if group in split) > 1)
    return {
        "path": path.relative_to(root).as_posix(),
        "group_key": keys_used.most_common(1)[0][0] if keys_used else None,
        "rows": rows,
        "unassigned_rows": unassigned,
        "groups": {name: groups_by_split[name] for name in SPLIT_NAMES},
        "rows_by_split": {name: rows_by_split[name] for name in SPLIT_NAMES},
        "strata": {name: sorted(strata_by_split[name]) for name in SPLIT_NAMES},
        "assignments": dict(sorted(group_split.items())),
        "overlaps": overlaps,
    }


def build_splits(root: Path = REPO_ROOT, seed: str = SEED) -> dict[str, Any]:
    files = [split_file(path, root, seed) for path in corpus_files(root)]
    totals = {
        "files": len(files),
        "rows": sum(item["rows"] for item in files),
        "groups": {name: sum(item["groups"][name] for item in files) for name in SPLIT_NAMES},
        "rows_by_split": {name: sum(item["rows_by_split"][name] for item in files) for name in SPLIT_NAMES},
    }
    checks = {
        "overlaps": sum(item["overlaps"] for item in files),
        "unassigned_rows": sum(item["unassigned_rows"] for item in files),
        "empty_splits": [name for name in SPLIT_NAMES if totals["groups"][name] == 0],
    }
    return {
        "splits_version": SPLITS_VERSION,
        "seed": seed,
        "policy": "group-level; one group never crosses splits; stratified by kind/source/attack; 70/15/15",
        "files": files,
        "totals": totals,
        "checks": checks,
    }


def compare_splits(expected: dict[str, Any], actual: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    if expected.get("seed") != actual.get("seed"):
        problems.append(f"seed changed: {expected.get('seed')} -> {actual.get('seed')}")
    expected_files = {item["path"]: item for item in expected.get("files", [])}
    actual_files = {item["path"]: item for item in actual.get("files", [])}
    for path in sorted(expected_files.keys() - actual_files.keys()):
        problems.append(f"missing corpus file: {path}")
    for path in sorted(actual_files.keys() - expected_files.keys()):
        problems.append(f"new corpus file not in splits: {path}")
    for path in sorted(expected_files.keys() & actual_files.keys()):
        before, after = expected_files[path], actual_files[path]
        if before["groups"] != after["groups"] or before["rows_by_split"] != after["rows_by_split"]:
            problems.append(f"split changed: {path}")
        elif before.get("assignments") != after.get("assignments"):
            problems.append(f"group assignment changed: {path}")
    return problems


def write_splits(splits: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(splits, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build or check task-level corpus splits.")
    parser.add_argument("--check", action="store_true", help="verify against the committed splits")
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help="repository root")
    parser.add_argument("--seed", default=SEED, help="split seed")
    args = parser.parse_args(list(argv) if argv is not None else None)

    splits = build_splits(args.root, args.seed)
    splits_file = args.root / SPLITS_PATH

    if splits["checks"]["overlaps"] or splits["checks"]["unassigned_rows"]:
        print(f"FAIL checks: {splits['checks']}", file=sys.stderr)
        return 1

    if args.check:
        if not splits_file.exists():
            print(f"no committed splits at {SPLITS_PATH}", file=sys.stderr)
            return 1
        problems = compare_splits(json.loads(splits_file.read_text(encoding="utf-8")), splits)
        if problems:
            for problem in problems:
                print(f"FAIL {problem}", file=sys.stderr)
            return 1
        print(
            "OK splits match: "
            + ", ".join(f"{name}={splits['totals']['groups'][name]}" for name in SPLIT_NAMES)
        )
        return 0

    write_splits(splits, splits_file)
    print(
        f"wrote {SPLITS_PATH}: "
        + ", ".join(f"{name}={splits['totals']['groups'][name]} groups" for name in SPLIT_NAMES)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
