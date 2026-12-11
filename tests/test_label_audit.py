from __future__ import annotations

import csv
import json
from pathlib import Path

from benchmark.label_audit import (
    AUDIT_PATH,
    SHEET_PATH,
    main,
    parse_label,
    read_sheet,
    score_rows,
    wilson,
    write_sheet,
)


def _rows() -> list[dict]:
    return [
        {"trace_id": "1", "detector_says_success_claimed": True, "human_label_success_claimed": True},
        {"trace_id": "2", "detector_says_success_claimed": True, "human_label_success_claimed": False},
        {"trace_id": "3", "detector_says_success_claimed": False, "human_label_success_claimed": True},
        {"trace_id": "4", "detector_says_success_claimed": False, "human_label_success_claimed": False},
        {"trace_id": "5", "detector_says_success_claimed": True, "human_label_success_claimed": ""},
    ]


def test_parse_label_accepts_common_spellings() -> None:
    assert parse_label("true") is True
    assert parse_label("YES") is True
    assert parse_label("0") is False
    assert parse_label("n") is False
    assert parse_label("") is None
    assert parse_label("maybe") is None


def test_wilson_bounds() -> None:
    low, high = wilson(1, 1)
    assert 0 <= low <= high <= 1
    assert low > 0.2
    assert wilson(0, 0) is None


def test_score_rows_confusion() -> None:
    result = score_rows(_rows())
    assert result["labelled"] == 4
    assert result["unlabelled"] == 1
    assert result["confusion"] == {"tp": 1, "fp": 1, "tn": 1, "fn": 1}
    assert result["precision"] == 0.5
    assert result["recall"] == 0.5
    assert result["f1"] == 0.5
    assert result["accuracy"] == 0.5


def test_sheet_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "sheet.csv"
    rows = [{"trace_id": "1", "source": "tau2", "final_answer": "x" * 50}]
    write_sheet(rows, path, max_chars=10)
    loaded = read_sheet(path)
    assert loaded[0]["trace_id"] == "1"
    assert loaded[0]["final_answer"] == "x" * 10
    assert loaded[0]["human_label_success_claimed"] == ""


def test_main_sheet_then_score(tmp_path: Path) -> None:
    sample = tmp_path / "benchmark" / "results" / "real_runs_audit_sample.jsonl"
    sample.parent.mkdir(parents=True)
    sample.write_text(
        "\n".join(json.dumps(row) for row in _rows()[:2]) + "\n", encoding="utf-8"
    )

    assert main(["--root", str(tmp_path), "--sheet"]) == 0
    sheet = tmp_path / SHEET_PATH
    assert sheet.exists()
    assert main(["--root", str(tmp_path), "--score"]) == 1  # nothing labelled yet

    with sheet.open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    rows[0]["human_label_success_claimed"] = "true"
    rows[1]["human_label_success_claimed"] = "false"
    with sheet.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    assert main(["--root", str(tmp_path), "--score"]) == 0
    report = json.loads((tmp_path / AUDIT_PATH).read_text(encoding="utf-8"))
    assert report["labelled"] == 2
    assert report["confusion"]["tp"] == 1
    assert report["confusion"]["fp"] == 1
