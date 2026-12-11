from __future__ import annotations

import json
from pathlib import Path

from benchmark.dataset_manifest import (
    MANIFEST_PATH,
    build_manifest,
    compare_manifests,
    main,
    summarise_jsonl,
    write_manifest,
)


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")


def _corpus(root: Path) -> None:
    _write_jsonl(
        root / "benchmark" / "data" / "runs.jsonl",
        [
            {"model": "m1", "domain": "retail", "task_id": "t1", "success": True},
            {"model": "m1", "domain": "retail", "task_id": "t2", "success": False},
            {"model": "m2", "domain": "airline", "task_id": "t2", "success": True},
        ],
    )
    _write_jsonl(
        root / "benchmark" / "results" / "audit.jsonl",
        [{"trace_id": "x1", "human_label_success_claimed": True}],
    )


def test_summarise_counts_rows_groups_and_labels(tmp_path: Path) -> None:
    path = tmp_path / "runs.jsonl"
    _write_jsonl(
        path,
        [
            {"task_id": "t1", "success": True, "model": "m1"},
            {"task_id": "t1", "success": False, "model": "m1"},
            {"success": True, "model": "m2"},
        ],
    )
    summary = summarise_jsonl(path)
    assert summary["rows"] == 3
    assert summary["bad_lines"] == 0
    assert summary["group_keys"]["task_id"] == {
        "unique": 1,
        "missing": 1,
        "sha256": summary["group_keys"]["task_id"]["sha256"],
    }
    assert summary["labels"]["success"] == {"false": 1, "true": 2}
    assert summary["by_model"] == {"m1": 2, "m2": 1}


def test_summarise_counts_bad_lines(tmp_path: Path) -> None:
    path = tmp_path / "bad.jsonl"
    path.write_text('{"task_id": "t1"}\nnot json\n[1, 2]\n', encoding="utf-8")
    summary = summarise_jsonl(path)
    assert summary["rows"] == 1
    assert summary["bad_lines"] == 2


def test_build_manifest_is_deterministic(tmp_path: Path) -> None:
    _corpus(tmp_path)
    first = build_manifest(tmp_path)
    second = build_manifest(tmp_path)
    assert first == second
    assert first["totals"]["files"] == 2
    assert first["totals"]["rows"] == 4
    assert first["totals"]["by_model"] == {"m1": 2, "m2": 1}


def test_compare_detects_changed_and_new_files(tmp_path: Path) -> None:
    _corpus(tmp_path)
    expected = build_manifest(tmp_path)

    (tmp_path / "benchmark" / "data" / "runs.jsonl").write_text('{"task_id": "t9"}\n', encoding="utf-8")
    _write_jsonl(tmp_path / "benchmark" / "results" / "new.jsonl", [{"task_id": "t3"}])
    problems = compare_manifests(expected, build_manifest(tmp_path))

    assert any("changed bytes" in problem for problem in problems)
    assert any("new corpus file" in problem for problem in problems)


def test_main_check_roundtrip(tmp_path: Path) -> None:
    _corpus(tmp_path)
    assert main(["--root", str(tmp_path)]) == 0
    assert (tmp_path / MANIFEST_PATH).exists()
    assert main(["--root", str(tmp_path), "--check"]) == 0

    manifest = json.loads((tmp_path / MANIFEST_PATH).read_text(encoding="utf-8"))
    manifest["files"] = manifest["files"][:-1]
    write_manifest(manifest, tmp_path / MANIFEST_PATH)
    assert main(["--root", str(tmp_path), "--check"]) == 1
