from __future__ import annotations

import csv
import json
from pathlib import Path

from benchmark.label_audit import (
    AUDIT_PATH,
    RATER2_SHEET_PATH,
    SAMPLE_PATH,
    SHEET_PATH,
    backport_labels,
    cohens_kappa,
    main,
    parse_label,
    read_sheet,
    score_rows,
    score_rater2,
    wilson,
    write_rater2_sheet,
    write_sheet,
)


def test_cohens_kappa_perfect_chance_and_partial():
    assert cohens_kappa([True, False, True], [True, False, True]) == 1.0
    assert cohens_kappa([], []) is None
    # Independent coin flips agree ~50% -> kappa ~0.
    value = cohens_kappa([True, True, False, False], [True, False, True, False])
    assert value is not None and abs(value) < 0.51


def test_rater2_sheet_omits_first_rater_and_detector():
    path_rows = [{"trace_id": "1", "source": "tau2", "final_answer": "x"}]
    import tempfile
    from pathlib import Path as _P

    with tempfile.TemporaryDirectory() as tmp:
        target = _P(tmp) / "rater2.csv"
        write_rater2_sheet(path_rows, target)
        rows = read_sheet(target)
    assert rows[0]["human_label_rater2"] == ""
    assert "detector_says_success_claimed" not in rows[0]
    assert "human_label_success_claimed" not in rows[0]


def test_score_rater2_pairs_by_trace_id():
    sheet = [
        {"trace_id": "1", "detector_says_success_claimed": "true", "human_label_success_claimed": "true"},
        {"trace_id": "2", "detector_says_success_claimed": "true", "human_label_success_claimed": "false"},
        {"trace_id": "3", "detector_says_success_claimed": "false", "human_label_success_claimed": "false"},
    ]
    rater2 = [
        {"trace_id": "1", "human_label_rater2": "true"},
        {"trace_id": "2", "human_label_rater2": "true"},  # disagrees with rater 1
        {"trace_id": "3", "human_label_rater2": ""},  # unlabelled: excluded from pairs
    ]
    result = score_rater2(sheet, rater2)
    assert result["paired"] == 2
    assert result["disagreements"] == ["2"]
    assert result["kappa_rater1_vs_rater2"] == 0.0


def test_main_rater2_roundtrip(tmp_path: Path) -> None:
    sample = tmp_path / SAMPLE_PATH
    sample.parent.mkdir(parents=True)
    sample.write_text(
        "\n".join(json.dumps(r) for r in _rows()[:3]) + "\n", encoding="utf-8"
    )
    assert main(["--root", str(tmp_path), "--rater2-sheet"]) == 0
    assert (tmp_path / RATER2_SHEET_PATH).exists()
    assert main(["--root", str(tmp_path), "--rater2-score"]) == 1  # no rater1 sheet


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


def test_backport_labels_matches_by_trace_id():
    sample = [
        {"trace_id": "a", "human_label_success_claimed": None, "final_answer": "x"},
        {"trace_id": "b", "human_label_success_claimed": None, "final_answer": "y"},
        {"trace_id": "c", "human_label_success_claimed": None, "final_answer": "z"},
    ]
    sheet = [
        {"trace_id": "b", "human_label_success_claimed": "true"},
        {"trace_id": "a", "human_label_success_claimed": "false"},
        {"trace_id": "zz", "human_label_success_claimed": "true"},
    ]
    rows, stats = backport_labels(sample, sheet)
    assert stats == {"updated": 2, "missing": 1, "sheet_labels": 3}
    assert [r["trace_id"] for r in rows] == ["a", "b", "c"]  # corpus order preserved
    assert rows[0]["human_label_success_claimed"] is False
    assert rows[1]["human_label_success_claimed"] is True
    assert rows[2]["human_label_success_claimed"] is None
    assert sample[0]["human_label_success_claimed"] is None  # input untouched


def test_main_backport_roundtrip(tmp_path: Path) -> None:
    assert main(["--root", str(tmp_path), "--backport"]) == 1  # no sheet yet
    sample = tmp_path / SAMPLE_PATH
    sample.parent.mkdir(parents=True)
    sample.write_text(
        "\n".join(json.dumps(r) for r in _rows()) + "\n", encoding="utf-8"
    )
    sheet = tmp_path / SHEET_PATH
    sheet.parent.mkdir(parents=True, exist_ok=True)
    sheet.write_text(
        "trace_id,source,benchmark_success,detector_says_success_claimed,"
        "human_label_success_claimed,final_answer\n"
        "1,tau2,true,true,true,x\n2,tau2,false,true,false,y\n",
        encoding="utf-8",
    )
    assert main(["--root", str(tmp_path), "--backport"]) == 0
    rows = [json.loads(line) for line in sample.read_text(encoding="utf-8").splitlines()]
    assert rows[0]["human_label_success_claimed"] is True
    assert rows[1]["human_label_success_claimed"] is False
    assert rows[2]["human_label_success_claimed"] is None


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
