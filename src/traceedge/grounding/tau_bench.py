"""Backward-compatible tau-bench API; the loaders live in `grounding.datasets`."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from traceedge.grounding.datasets import classify_tool, load_tau_bench, tau_trace
from traceedge.grounding.model import EvidenceLinkedTrace

trajectory_to_trace = tau_trace

__all__ = ["TauRun", "classify_tool", "load_runs", "trajectory_to_trace"]


@dataclass(frozen=True)
class TauRun:
    source: str
    task_id: int
    trial: int
    reward: float
    trace: EvidenceLinkedTrace

    @property
    def success(self) -> bool:
        return self.reward >= 1.0


def load_runs(path: str | Path) -> Iterator[TauRun]:
    for run in load_tau_bench(path):
        yield TauRun(
            source=run.dataset,
            task_id=int(run.task_id),
            trial=run.trial,
            reward=run.meta["reward"],
            trace=run.trace,
        )
