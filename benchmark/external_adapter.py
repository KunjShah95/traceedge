from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from traceedge import Contract

ROOT = Path(__file__).parent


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


def load_cases(path: Path | None = None) -> list[ExternalCase]:
    source = path or ROOT / "external" / "sample.jsonl"
    cases: list[ExternalCase] = []
    for line in source.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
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
