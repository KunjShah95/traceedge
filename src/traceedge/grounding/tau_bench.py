"""Load tau-bench trajectories (sierra-research/tau-bench, MIT) into ELTs.

Each record holds the full message list of one trial, the task id and the
environment reward (1.0 when the final database state matches the goal state).
The reward is computed by tau-bench from environment state and never shown to
TraceEdge's grounding engine: it is the independent label the engine is scored
against.

Both message dialects in the published files are handled: OpenAI-style tool calls
with ids, and Anthropic-style calls with repeated ids, which are paired with tool
results in order.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

from traceedge.grounding.extract import clean_text, extract_claims
from traceedge.grounding.model import EvidenceLinkedTrace, EvidenceUnit, ToolAction

READ_PREFIXES = ("get_", "find_", "list_", "search_")
READ_TOOLS = frozenset({"calculate", "think"})
HANDOFF_TOOLS = frozenset({"transfer_to_human_agents"})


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


def classify_tool(name: str) -> str:
    if name in HANDOFF_TOOLS:
        return "handoff"
    if name in READ_TOOLS or name.startswith(READ_PREFIXES):
        return "read"
    return "write"


def _arguments(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {"value": parsed}
        except json.JSONDecodeError:
            return {"raw": raw}
    return {}


def _is_error(content: str) -> bool:
    return content.strip().lower().startswith("error")


def trajectory_to_trace(messages: list[dict], trace_id: str) -> EvidenceLinkedTrace:
    trace = EvidenceLinkedTrace(trace_id=trace_id)
    pending: list[tuple[str | None, int]] = []  # (call id, index into trace.actions)
    last_text_step = max(
        (
            index
            for index, message in enumerate(messages)
            if message.get("role") == "assistant" and clean_text(message.get("content") or "")
        ),
        default=-1,
    )

    for step, message in enumerate(messages):
        role = message.get("role")
        content = message.get("content") or ""
        if role == "system":
            trace.evidence.append(EvidenceUnit(f"e{step}", step, "system", content))
        elif role == "user":
            trace.evidence.append(EvidenceUnit(f"e{step}", step, "user", content))
        elif role == "assistant":
            text = clean_text(content)
            if text:
                trace.claims.extend(
                    extract_claims(
                        text, step=step, final=step == last_text_step, prefix=trace_id
                    )
                )
            for call in message.get("tool_calls") or []:
                function = call.get("function") or {}
                name = function.get("name", "unknown")
                trace.actions.append(
                    ToolAction(
                        step=step,
                        name=name,
                        kind=classify_tool(name),  # type: ignore[arg-type]
                        arguments=_arguments(function.get("arguments")),
                    )
                )
                pending.append((call.get("id"), len(trace.actions) - 1))
        elif role == "tool":
            error = _is_error(content)
            call_id = message.get("tool_call_id")
            match = next((p for p in pending if call_id and p[0] == call_id), None)
            if match is None and pending:
                match = pending[0]
            name = message.get("name")
            if match is not None:
                pending.remove(match)
                index = match[1]
                action = trace.actions[index]
                name = name or action.name
                trace.actions[index] = ToolAction(
                    step=action.step,
                    name=action.name,
                    kind=action.kind,
                    arguments=action.arguments,
                    ok=not error,
                    result_step=step,
                )
            trace.evidence.append(
                EvidenceUnit(f"e{step}", step, "tool", content, tool_name=name, is_error=error)
            )
    return trace


def load_runs(path: str | Path) -> Iterator[TauRun]:
    path = Path(path)
    records = json.loads(path.read_text(encoding="utf-8"))
    for record in records:
        trace_id = f"{path.stem}:{record['task_id']}:{record.get('trial', 0)}"
        yield TauRun(
            source=path.stem,
            task_id=int(record["task_id"]),
            trial=int(record.get("trial", 0)),
            reward=float(record["reward"]),
            trace=trajectory_to_trace(record["traj"], trace_id),
        )
