from __future__ import annotations

from contextlib import contextmanager
from time import perf_counter
from typing import Iterator
from uuid import uuid4

from traceedge.context import (
    TraceContext,
    child_context,
    create_context,
    get_context,
    reset_context,
    set_context,
)
from traceedge.events import AgentEvent, EventType, EventStatus


class Tracer:
    """Developer-facing API: start_trace() and span()."""

    def __init__(self, collector) -> None:
        self.collector = collector

    def _emit(
        self,
        context: TraceContext,
        event_type: EventType,
        payload: dict,
        *,
        status: EventStatus = "success",
        duration_ms: float | None = None,
        parent: TraceContext | None = None,
    ) -> None:
        self.collector.emit(
            AgentEvent(
                trace_id=context.trace_id,
                span_id=context.span_id,
                parent_span_id=parent.span_id if parent is not None else None,
                event_type=event_type,
                status=status,
                duration_ms=duration_ms,
                payload=payload,
            )
        )

    @contextmanager
    def start_trace(self, name: str) -> Iterator[TraceContext]:
        context = create_context()
        token = set_context(context)
        self._emit(context, "agent_start", {"name": name})
        try:
            yield context
        except BaseException as exc:
            self._emit(
                context,
                "error",
                {"error_type": type(exc).__name__, "message": str(exc)},
                status="error",
            )
            self._emit(context, "agent_end", {"name": name}, status="error")
            raise
        else:
            self._emit(context, "agent_end", {"name": name})
        finally:
            reset_context(token)

    @contextmanager
    def span(self, name: str) -> Iterator[TraceContext]:
        parent = get_context()
        if parent is None:
            raise RuntimeError("tracer.span() requires an active trace")
        context = child_context(parent)
        token = set_context(context)
        started = perf_counter()
        self._emit(
            context,
            "agent_start",
            {"kind": "span", "name": name},
            parent=parent,
        )
        try:
            yield context
        except BaseException as exc:
            elapsed = (perf_counter() - started) * 1000
            self._emit(
                context,
                "error",
                {
                    "kind": "span",
                    "name": name,
                    "error_type": type(exc).__name__,
                    "message": str(exc),
                },
                status="error",
                duration_ms=elapsed,
                parent=parent,
            )
            self._emit(
                context,
                "agent_end",
                {"kind": "span", "name": name},
                status="error",
                duration_ms=elapsed,
                parent=parent,
            )
            raise
        else:
            elapsed = (perf_counter() - started) * 1000
            self._emit(
                context,
                "agent_end",
                {"kind": "span", "name": name},
                duration_ms=elapsed,
                parent=parent,
            )
        finally:
            reset_context(token)

    def record(
        self,
        event_type: EventType,
        payload: dict,
        *,
        status: EventStatus = "success",
    ) -> None:
        """Record an event inside the current trace (used by adapters)."""
        context = get_context()
        if context is None:
            raise RuntimeError("tracer.record() requires an active trace")
        self._emit(context, event_type, payload, status=status)

    def verification_event(
        self,
        trace_id: str,
        classification: str,
        evidence_hashes: list[str],
    ) -> None:
        self.collector.emit(
            AgentEvent(
                trace_id=trace_id,
                span_id=str(uuid4()),
                event_type="verification",
                payload={
                    "classification": classification,
                    "evidence_hashes": evidence_hashes,
                },
            )
        )
