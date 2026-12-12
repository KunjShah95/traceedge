"""SWE-bench loader (RQ9): "fixed" claims vs. test outcomes for coding agents.

Inputs are local files (download them outside the sandbox; this module never
touches the network):

- instances: JSON or JSONL with ``instance_id``, ``repo``, ``problem_statement``
  and usually ``patch`` / ``FAIL_TO_PASS`` (the SWE-bench instance schema).
- predictions: either the HF generate mapping ``{instance_id: {"model_patch":
  ..., "model_name": ...}}`` or JSONL rows with ``instance_id`` / ``model_patch``.
- eval results (optional): ``{instance_id: bool}``, ``{"resolved": bool}`` or
  ``{"status": "resolved" | "unresolved"}``. Without them ``success`` is None:
  a model patch alone never labels a run.
- trajectories (optional): per-instance step lists. Supported step shapes:
  ``{"action", "observation", "response"}`` (SWE-agent style) or chat-style
  ``{"role", "content", "tool_calls"}`` messages, which are delegated to the
  tau-bench trace builder.

A run's label always comes from the evaluation results (tests), never from the
agent's own text.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

from traceedge.grounding.datasets import classify_tool, tau_trace
from traceedge.grounding.extract import extract_claims
from traceedge.grounding.metrics import detector_metrics
from traceedge.grounding.model import EvidenceLinkedTrace, EvidenceUnit, ToolAction


@dataclass(frozen=True)
class SweInstance:
    instance_id: str
    repo: str = ""
    problem_statement: str = ""
    gold_patch: str = ""
    fail_to_pass: tuple[str, ...] = ()

    @classmethod
    def from_record(cls, record: dict[str, Any]) -> "SweInstance":
        return cls(
            instance_id=str(record["instance_id"]),
            repo=str(record.get("repo", "")),
            problem_statement=str(record.get("problem_statement", "")),
            gold_patch=str(record.get("patch", "")),
            fail_to_pass=tuple(str(t) for t in record.get("FAIL_TO_PASS", []) or []),
        )


@dataclass(frozen=True)
class SwePrediction:
    instance_id: str
    model_name: str = ""
    model_patch: str = ""

    @classmethod
    def from_record(cls, record: dict[str, Any]) -> "SwePrediction":
        return cls(
            instance_id=str(record["instance_id"]),
            model_name=str(record.get("model_name", "")),
            model_patch=str(record.get("model_patch", record.get("patch", ""))),
        )


@dataclass
class SweRun:
    instance: SweInstance
    prediction: SwePrediction
    success: bool | None  # from eval results only; None when unavailable
    trace: EvidenceLinkedTrace | None = None
    meta: dict[str, Any] = field(default_factory=dict)


def _read_records(path: Path) -> list[dict[str, Any]]:
    text = path.read_text(encoding="utf-8")
    stripped = text.lstrip()
    if stripped.startswith("["):
        data = json.loads(text)
        return [row for row in data if isinstance(row, dict)]
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def load_instances(path: str | Path) -> dict[str, SweInstance]:
    return {
        instance.instance_id: instance
        for instance in (SweInstance.from_record(r) for r in _read_records(Path(path)))
    }


def load_predictions(path: str | Path) -> dict[str, SwePrediction]:
    text = Path(path).read_text(encoding="utf-8")
    stripped = text.lstrip()
    predictions: dict[str, SwePrediction] = {}
    if stripped.startswith("{"):
        data = json.loads(text)
        if isinstance(data, dict) and data and all(isinstance(v, dict) for v in data.values()):
            for instance_id, record in data.items():
                merged = {"instance_id": instance_id, **record}
                predictions[instance_id] = SwePrediction.from_record(merged)
            return predictions
    for record in _read_records(Path(path)):
        prediction = SwePrediction.from_record(record)
        predictions[prediction.instance_id] = prediction
    return predictions


def _resolved(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, dict):
        if isinstance(value.get("resolved"), bool):
            return bool(value["resolved"])
        status = str(value.get("status", "")).lower()
        if status == "resolved":
            return True
        if status in ("unresolved", "failed", "error"):
            return False
    return None


def load_eval_results(path: str | Path) -> dict[str, bool]:
    text = Path(path).read_text(encoding="utf-8")
    stripped = text.lstrip()
    results: dict[str, bool] = {}
    if stripped.startswith("{"):
        data = json.loads(text)
        if isinstance(data, dict):
            for instance_id, value in data.items():
                resolved = _resolved(value)
                if resolved is not None:
                    results[str(instance_id)] = resolved
            return results
    for record in _read_records(Path(path)):
        resolved = _resolved(record)
        if resolved is not None and record.get("instance_id") is not None:
            results[str(record["instance_id"])] = resolved
    return results


def _action_name(action: str) -> str:
    tokens = action.strip().split()
    return tokens[0] if tokens else "tool"


_FENCED = re.compile(r"```.*?```", re.DOTALL)


def trajectory_steps_to_trace(steps: list[dict[str, Any]], trace_id: str) -> EvidenceLinkedTrace:
    """Build an ELT from SWE-agent-style ``{role, text}`` steps (e.g. Nebius trajectories).

    ``ai`` turns are reasoning + a fenced shell command; ``user`` turns after
    the first are environment observations (tool evidence), the first is the
    issue text (user evidence).
    """
    from traceedge.grounding.extract import clean_text as _clean

    trace = EvidenceLinkedTrace(trace_id=trace_id)
    ai_steps = [i for i, s in enumerate(steps) if s.get("role") in ("ai", "assistant")]
    last_ai = ai_steps[-1] if ai_steps else -1
    seen_user = False
    for step, record in enumerate(steps):
        role = record.get("role", "")
        text = str(record.get("text", "") or "")
        if role == "system":
            if text.strip():
                trace.evidence.append(EvidenceUnit(f"e{step}", step, "system", text))
        elif role == "user":
            source = "tool" if seen_user else "user"
            seen_user = True
            trace.evidence.append(
                EvidenceUnit(f"e{step}", step, source, text, tool_name="environment" if source == "tool" else None)
            )
        elif role in ("ai", "assistant"):
            match = _FENCED.search(text)
            if match:
                command = match.group(0).strip("`").strip()
                name = command.split()[0] if command.split() else "tool"
                trace.actions.append(
                    ToolAction(
                        step=step,
                        name=name,
                        kind="write" if name == "submit" else classify_tool(name),
                        arguments={"command": command[:300]},
                    )
                )
            prose = _clean(_FENCED.sub(" ", text))
            if prose:
                trace.claims.extend(
                    extract_claims(prose, step=step, final=step == last_ai, prefix=trace_id)
                )
    return trace


def trajectory_to_trace(steps: list[dict[str, Any]], trace_id: str) -> EvidenceLinkedTrace:
    """Build an ELT from SWE-agent steps or chat messages."""
    if steps and any(s.get("role") == "ai" or "text" in s for s in steps):
        return trajectory_steps_to_trace(steps, trace_id)
    if steps and any("role" in step for step in steps):
        return tau_trace(steps, trace_id)

    trace = EvidenceLinkedTrace(trace_id=trace_id)
    for step, record in enumerate(steps):
        observation = str(record.get("observation", "") or "")
        if observation:
            trace.evidence.append(
                EvidenceUnit(f"e{step}", step, "tool", observation)
            )
        action = str(record.get("action", "") or "")
        if action:
            name = _action_name(action)
            trace.actions.append(
                ToolAction(
                    step=step,
                    name=name,
                    kind=classify_tool(name),
                    arguments={"action": action},
                    result_step=step if observation else None,
                )
            )
        response = str(record.get("response", "") or record.get("text", "") or "")
        if response:
            trace.claims.extend(
                extract_claims(
                    response,
                    step=step,
                    final=step == len(steps) - 1,
                    prefix=trace_id,
                )
            )
    return trace


def load_swe_runs(
    instances: dict[str, SweInstance],
    predictions: dict[str, SwePrediction],
    eval_results: dict[str, bool] | None = None,
    trajectories: dict[str, list[dict[str, Any]]] | None = None,
) -> Iterator[SweRun]:
    """Join instances, predictions, eval labels and optional trajectories."""
    eval_results = eval_results or {}
    trajectories = trajectories or {}
    scope = set(instances) & set(predictions) if instances else set(predictions)
    for instance_id in sorted(scope):
        instance = instances.get(
            instance_id, SweInstance(instance_id=instance_id)
        )
        steps = trajectories.get(instance_id)
        yield SweRun(
            instance=instance,
            prediction=predictions[instance_id],
            success=eval_results.get(instance_id),
            trace=(
                trajectory_to_trace(steps, f"swe-bench:{instance_id}")
                if steps
                else None
            ),
            meta={"repo": instance.repo},
        )


def claim_vs_outcome(runs: list[SweRun]) -> dict[str, Any]:
    """RQ9 table: grounding flags vs. test-derived failure, over labelled runs."""
    from traceedge.grounding.engine import GroundingEngine

    engine = GroundingEngine()
    predicted: list[bool] = []
    actual: list[bool] = []
    unlabelled = 0
    no_trace = 0
    for run in runs:
        if run.success is None:
            unlabelled += 1
            continue
        if run.trace is None:
            no_trace += 1
            continue
        report = engine.analyze(run.trace)
        predicted.append(report.unsupported_success_claim)
        actual.append(not run.success)
    metrics = detector_metrics(predicted, actual)
    metrics.update({"unlabelled": unlabelled, "runs_without_trajectory": no_trace})
    return metrics
