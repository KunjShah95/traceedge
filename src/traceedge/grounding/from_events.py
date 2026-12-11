"""Build an Evidence-Linked Trace from native TraceEdge `AgentEvent`s.

Payload conventions read (first key found wins):
- tool_call:   name in "tool" / "name"; arguments in "arguments" / "input";
               optional "kind" ("read" | "write" | "handoff"), default "write".
- tool_result: text in "output" / "result" / "content".
- error:       marks the most recent unresolved tool call as failed.
- llm_call:    agent text in "response" / "output" / "content".
"""

from __future__ import annotations

import json
from typing import Any, Sequence

from traceedge.events import AgentEvent
from traceedge.grounding.extract import extract_claims
from traceedge.grounding.model import EvidenceLinkedTrace, EvidenceUnit, ToolAction


def _first(payload: dict[str, Any], keys: Sequence[str]) -> Any:
    for key in keys:
        if key in payload and payload[key] is not None:
            return payload[key]
    return None


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, sort_keys=True, default=str)


def events_to_trace(events: Sequence[AgentEvent]) -> EvidenceLinkedTrace:
    ordered = sorted(events, key=lambda event: event.timestamp)
    trace_id = ordered[0].trace_id if ordered else "empty"
    trace = EvidenceLinkedTrace(trace_id=trace_id)
    open_calls: list[tuple[str | None, int]] = []  # (call id, action index)
    llm_steps = [
        step
        for step, event in enumerate(ordered)
        if event.event_type == "llm_call"
        and _text(_first(event.payload, ("response", "output", "content")))
    ]
    final_step = llm_steps[-1] if llm_steps else -1

    for step, event in enumerate(ordered):
        payload = event.payload
        if event.event_type == "tool_call":
            kind = payload.get("kind", "write")
            if kind not in ("read", "write", "handoff"):
                kind = "write"
            arguments = _first(payload, ("arguments", "input"))
            trace.actions.append(
                ToolAction(
                    step=step,
                    name=str(_first(payload, ("tool", "name")) or "tool"),
                    kind=kind,
                    arguments=arguments if isinstance(arguments, dict) else {"input": arguments},
                )
            )
            open_calls.append(
                (
                    str(_first(payload, ("call_id", "tool_call_id", "id")) or "") or None,
                    len(trace.actions) - 1,
                )
            )
        elif event.event_type in ("tool_result", "error"):
            failed = event.event_type == "error" or event.status == "error"
            text = _text(_first(payload, ("output", "result", "content", "message")))
            name = None
            call_id = str(_first(payload, ("call_id", "tool_call_id", "id")) or "") or None
            match = next((pair for pair in open_calls if call_id and pair[0] == call_id), None)
            if match is None and open_calls:
                match = open_calls[-1]
            if match is not None:
                open_calls.remove(match)
                index = match[1]
                action = trace.actions[index]
                name = action.name
                trace.actions[index] = ToolAction(
                    step=action.step,
                    name=action.name,
                    kind=action.kind,
                    arguments=action.arguments,
                    ok=not failed,
                    result_step=step,
                )
            trace.evidence.append(
                EvidenceUnit(f"e{step}", step, "tool", text, tool_name=name, is_error=failed)
            )
        elif event.event_type == "llm_call":
            text = _text(_first(payload, ("response", "output", "content")))
            if text:
                trace.claims.extend(
                    extract_claims(text, step=step, final=step == final_step, prefix=trace_id)
                )
    return trace
