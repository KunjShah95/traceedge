"""Tests for docs/paper/labeling/kappa.py (loaded by path; not a package)."""
from __future__ import annotations

import csv
import importlib.util
from pathlib import Path

import pytest

KAPPA_PATH = (
    Path(__file__).resolve().parents[1] / "docs" / "paper" / "labeling" / "kappa.py"
)


def _load_kappa():
    spec = importlib.util.spec_from_file_location("labeling_kappa", KAPPA_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


kappa_mod = _load_kappa()


def _write(tmp_path: Path, rows, fieldnames=("id", "rater1_label", "rater2_label")):
    path = tmp_path / "sheet.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(fieldnames))
        writer.writeheader()
        writer.writerows(rows)
    return path


def _run(capsys, path, *extra):
    code = kappa_mod.main([str(path), *extra])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_readme_selftest_kappa(tmp_path, capsys):
    # The 6-row synthetic example from docs/paper/labeling/README.md.
    rows = [
        {"id": "1", "rater1_label": "true", "rater2_label": "true"},
        {"id": "2", "rater1_label": "true", "rater2_label": "false"},
        {"id": "3", "rater1_label": "false", "rater2_label": "false"},
        {"id": "4", "rater1_label": "false", "rater2_label": "true"},
        {"id": "5", "rater1_label": "true", "rater2_label": "true"},
        {"id": "6", "rater1_label": "false", "rater2_label": "false"},
    ]
    code, out, _ = _run(capsys, _write(tmp_path, rows), "--bootstrap", "0")
    assert code == 0
    assert "n_pairs: 6" in out
    assert "observed_agreement: 0.6667 (4/6)" in out
    assert "cohens_kappa: 0.3333" in out
    assert "bootstrap_95ci" not in out  # --bootstrap 0 disables


def test_invalid_labels_rejected_with_row_ids(tmp_path, capsys):
    rows = [
        {"id": "ok-1", "rater1_label": "true", "rater2_label": "true"},
        {"id": "bad-yes", "rater1_label": "yes", "rater2_label": "true"},
        {"id": "bad-maybe", "rater1_label": "false", "rater2_label": "maybe"},
    ]
    code, out, err = _run(capsys, _write(tmp_path, rows))
    assert code == 2
    assert "bad-yes" in err and "'yes'" in err
    assert "bad-maybe" in err and "'maybe'" in err
    assert "cohens_kappa" not in out  # invalid values are not silently counted


@pytest.mark.parametrize("bad", ["yes", "no", "1", "TRUEE", "n/a"])
def test_various_invalid_labels_rejected(tmp_path, capsys, bad):
    rows = [{"id": "r1", "rater1_label": bad, "rater2_label": "true"}]
    code, _, err = _run(capsys, _write(tmp_path, rows), "--bootstrap", "0")
    assert code == 2
    assert "r1" in err


def test_label_normalisation_accepted(tmp_path, capsys):
    rows = [
        {"id": "1", "rater1_label": " True ", "rater2_label": "TRUE"},
        {"id": "2", "rater1_label": "False", "rater2_label": " false "},
    ]
    code, out, _ = _run(capsys, _write(tmp_path, rows), "--bootstrap", "0")
    assert code == 0
    assert "cohens_kappa: 1.0000" in out


def test_empty_cells_skipped(tmp_path, capsys):
    rows = [
        {"id": "1", "rater1_label": "true", "rater2_label": "true"},
        {"id": "2", "rater1_label": "", "rater2_label": "true"},
        {"id": "3", "rater1_label": "false", "rater2_label": ""},
        {"id": "4", "rater1_label": "false", "rater2_label": "false"},
    ]
    code, out, _ = _run(capsys, _write(tmp_path, rows), "--bootstrap", "0")
    assert code == 0
    assert "n_pairs: 2  (skipped 2 rows" in out
    assert "cohens_kappa: 1.0000" in out


def test_perfect_agreement(tmp_path, capsys):
    rows = [
        {"id": str(i), "rater1_label": a, "rater2_label": a}
        for i, a in enumerate(["true", "false", "true", "false"], start=1)
    ]
    code, out, _ = _run(capsys, _write(tmp_path, rows), "--bootstrap", "0")
    assert code == 0
    assert "observed_agreement: 1.0000 (4/4)" in out
    assert "cohens_kappa: 1.0000" in out
    assert "disagreement" not in out


def test_single_category_pe_guard(tmp_path, capsys):
    # pe == 1.0 would divide by zero without the guard.
    assert kappa_mod.kappa([("true", "true")] * 3) == 1.0
    assert kappa_mod.kappa([("false", "false")] * 3) == 1.0
    rows = [
        {"id": str(i), "rater1_label": "true", "rater2_label": "true"}
        for i in range(1, 4)
    ]
    code, out, _ = _run(capsys, _write(tmp_path, rows))
    assert code == 0
    assert "cohens_kappa: 1.0000" in out
    assert "bootstrap_95ci: [1.0000, 1.0000]" in out


def test_negative_bootstrap_rejected(tmp_path, capsys):
    rows = [{"id": "1", "rater1_label": "true", "rater2_label": "true"}]
    code, out, err = _run(capsys, _write(tmp_path, rows), "--bootstrap", "-5")
    assert code == 2
    assert "--bootstrap" in err
    assert "Traceback" not in err
    assert "cohens_kappa" not in out


def test_missing_file_clean_exit(tmp_path, capsys):
    missing = tmp_path / "does_not_exist.csv"
    code, out, err = _run(capsys, missing)
    assert code == 2
    assert "error" in err.lower()
    assert "does_not_exist.csv" in err
    assert "Traceback" not in err
    assert "FileNotFoundError" not in err
    assert out == ""


def test_same_rater_column_rejected(tmp_path, capsys):
    rows = [{"id": "1", "rater1_label": "true", "rater2_label": "true"}]
    code, _, err = _run(
        capsys, _write(tmp_path, rows),
        "--rater1", "rater1_label", "--rater2", "rater1_label",
    )
    assert code == 2
    assert "rater1_label" in err


def test_disagreement_ids_printed(tmp_path, capsys):
    rows = [
        {"id": "row-a", "rater1_label": "true", "rater2_label": "true"},
        {"id": "row-b", "rater1_label": "true", "rater2_label": "false"},
        {"id": "row-c", "rater1_label": "false", "rater2_label": "false"},
        {"id": "row-d", "rater1_label": "false", "rater2_label": "true"},
    ]
    code, out, _ = _run(capsys, _write(tmp_path, rows), "--bootstrap", "0")
    assert code == 0
    assert "disagreements: 2" in out
    assert "disagreement_ids: ['row-b', 'row-d']" in out


def test_disagreement_ids_without_id_column(tmp_path, capsys):
    rows = [
        {"rater1_label": "true", "rater2_label": "true"},
        {"rater1_label": "true", "rater2_label": "false"},
    ]
    path = _write(tmp_path, rows, fieldnames=("rater1_label", "rater2_label"))
    code, out, _ = _run(capsys, path, "--bootstrap", "0")
    assert code == 0
    assert "disagreement_ids: ['#2']" in out


def test_default_bootstrap_runs(tmp_path, capsys):
    rows = [
        {"id": "1", "rater1_label": "true", "rater2_label": "true"},
        {"id": "2", "rater1_label": "false", "rater2_label": "false"},
        {"id": "3", "rater1_label": "true", "rater2_label": "false"},
    ]
    code, out, _ = _run(capsys, _write(tmp_path, rows))
    assert code == 0
    assert "bootstrap_95ci:" in out
    assert "seed 20261212" in out
