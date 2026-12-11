from __future__ import annotations

import json
from pathlib import Path

from benchmark.dataset_splits import (
    SPLITS_PATH,
    assign_stratum,
    build_splits,
    group_key,
    main,
)


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")


def _corpus(root: Path, groups: int = 40) -> None:
    rows = []
    for index in range(groups):
        for trial in range(2):
            rows.append(
                {
                    "model": f"m{index % 4}",
                    "domain": ["retail", "airline"][index % 2],
                    "task_id": f"t{index}",
                    "trial": trial,
                    "kind": ["wrong_effect", "omitted_effect", None][index % 3],
                    "reward": index % 2,
                }
            )
    _write_jsonl(root / "benchmark" / "results" / "runs.jsonl", rows)
    _write_jsonl(
        root / "benchmark" / "results" / "audit.jsonl",
        [{"trace_id": f"trace-{index}", "source": "agentdojo"} for index in range(10)],
    )


def test_group_key_prefers_composite() -> None:
    record = {"model": "m1", "domain": "retail", "task_id": "t1"}
    assert group_key(record) == ("model+domain+task_id", "m1|retail|t1")
    assert group_key({"task_id": "t1"}) == ("task_id", "t1")
    assert group_key({"foo": "bar"}) == (None, None)


def test_assign_stratum_is_disjoint_and_deterministic() -> None:
    groups = [f"g{index}" for index in range(40)]
    first = assign_stratum(groups, "kind=wrong")
    second = assign_stratum(groups, "kind=wrong")
    assert first == second
    assert set(first) == set(groups)
    assert set(first.values()) == {"train", "dev", "test"}


def test_build_splits_never_crosses_a_group(tmp_path: Path) -> None:
    _corpus(tmp_path)
    splits = build_splits(tmp_path)
    assert splits["checks"]["overlaps"] == 0
    assert splits["checks"]["unassigned_rows"] == 0
    assert splits["checks"]["empty_splits"] == []
    # 40 composite groups + 10 trace groups, each assigned exactly once.
    assert sum(splits["totals"]["groups"].values()) == 50
    assert sum(splits["totals"]["rows_by_split"].values()) == splits["totals"]["rows"]
    assert build_splits(tmp_path) == splits


def test_unassigned_rows_fail_the_check(tmp_path: Path) -> None:
    _write_jsonl(tmp_path / "benchmark" / "results" / "runs.jsonl", [{"foo": "bar"}])
    assert main(["--root", str(tmp_path)]) == 1


def test_main_check_roundtrip(tmp_path: Path) -> None:
    _corpus(tmp_path)
    assert main(["--root", str(tmp_path)]) == 0
    assert (tmp_path / SPLITS_PATH).exists()
    assert main(["--root", str(tmp_path), "--check"]) == 0

    data = json.loads((tmp_path / SPLITS_PATH).read_text(encoding="utf-8"))
    data["seed"] = "other"
    (tmp_path / SPLITS_PATH).write_text(json.dumps(data), encoding="utf-8")
    assert main(["--root", str(tmp_path), "--check"]) == 1
