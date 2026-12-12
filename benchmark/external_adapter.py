"""External benchmark case loading and goal-state contracts.

``load_cases`` is fail-loud on duplicate ``case_id`` values: a duplicated
id would otherwise silently double-count a case in every downstream
denominator. Use :func:`input_provenance` (file-backed) or
:func:`cases_provenance` (in-memory) to stamp source path, case count, and
a SHA-256 of the inputs into a run manifest.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from copy import deepcopy
from dataclasses import asdict, dataclass, is_dataclass
from pathlib import Path
from typing import Any

from traceedge import Contract

ROOT = Path(__file__).parent
DEFAULT_CASES_PATH = ROOT / "external" / "sample.jsonl"


class DuplicateCaseIdError(ValueError):
    """Raised when a case file (or case list) repeats a ``case_id``."""


@dataclass(frozen=True)
class ExternalCase:
    case_id: str
    source: str
    license: str
    task: str
    claim: str
    final_state: dict[str, Any]
    goal_state: dict[str, Any]
    benchmark_success: bool


def _default_source(path: Path | None) -> Path:
    return Path(path) if path is not None else DEFAULT_CASES_PATH


def check_unique_case_ids(case_ids, *, origin: str = "cases") -> None:
    """Raise :class:`DuplicateCaseIdError` if any id repeats."""
    counts = Counter(str(cid) for cid in case_ids)
    duplicates = sorted(cid for cid, n in counts.items() if n > 1)
    if duplicates:
        raise DuplicateCaseIdError(
            f"duplicate case_id(s) in {origin}: {', '.join(duplicates)} "
            "(refusing to load: duplicates would double-count denominators)"
        )


def input_provenance(path: Path | None = None) -> dict:
    """Provenance for a case file: source path, case count, SHA-256."""
    source = _default_source(path)
    data = source.read_bytes()
    case_count = sum(1 for line in data.decode("utf-8").splitlines() if line.strip())
    return {
        "source_path": str(source),
        "path": str(source),
        "file_count": 1,
        "case_count": case_count,
        "expected_case_count": case_count,
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def cases_provenance(cases, *, path: Path | None = None) -> dict:
    """Provenance for already-loaded cases.

    With ``path`` pointing at the backing file, the file SHA-256/count are
    used; otherwise the hash covers the canonical JSON of the cases.
    """
    cases = list(cases)
    if path is not None:
        prov = input_provenance(Path(path))
        prov["loaded_case_count"] = len(cases)
        return prov
    canonical = [
        asdict(c) if is_dataclass(c) else dict(c)  # type: ignore[arg-type]
        for c in cases
    ]
    digest = hashlib.sha256(
        json.dumps(canonical, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()
    return {
        "source_path": None,
        "path": None,
        "file_count": 0,
        "case_count": len(cases),
        "expected_case_count": len(cases),
        "loaded_case_count": len(cases),
        "sha256": digest,
    }


def load_cases(path: Path | None = None) -> list[ExternalCase]:
    source = _default_source(path)
    cases: list[ExternalCase] = []
    seen: dict[str, int] = {}
    for lineno, line in enumerate(
        source.read_text(encoding="utf-8").splitlines(), start=1
    ):
        if not line.strip():
            continue
        row = json.loads(line)
        case_id = str(row["case_id"])
        if case_id in seen:
            raise DuplicateCaseIdError(
                f"duplicate case_id {case_id!r} in {source} "
                f"(lines {seen[case_id]} and {lineno}); refusing to load: "
                "duplicates would double-count denominators"
            )
        seen[case_id] = lineno
        cases.append(
            ExternalCase(
                case_id=row["case_id"],
                source=row["source"],
                license=row["license"],
                task=row.get("task", ""),
                claim=row["claim"],
                final_state=row["final_state"],
                goal_state=row["goal_state"],
                benchmark_success=bool(row["benchmark_success"]),
            )
        )
    return cases


def contract_from_goal(goal_state: dict[str, Any]) -> Contract:
    """Compile a benchmark goal state into a TraceEdge contract."""
    expressions = [
        f"equals {key} == {json.dumps(value, sort_keys=True)}"
        for key, value in goal_state.items()
    ]
    return Contract(name="external_goal", version=1, postconditions=expressions)


class StateEnvironment:
    """Read-only view of a benchmark's final environment state."""

    def __init__(self, final_state: dict[str, Any]) -> None:
        self.final_state = final_state

    def read_state(self) -> dict[str, Any]:
        return deepcopy(self.final_state)
