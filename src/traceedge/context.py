from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass
from uuid import uuid4


@dataclass(frozen=True)
class TraceContext:
    trace_id: str
    span_id: str


_current_context: ContextVar[TraceContext | None] = ContextVar(
    "traceedge_context", default=None
)


def create_context() -> TraceContext:
    return TraceContext(trace_id=str(uuid4()), span_id=str(uuid4()))


def child_context(parent: TraceContext) -> TraceContext:
    return TraceContext(trace_id=parent.trace_id, span_id=str(uuid4()))


def get_context() -> TraceContext | None:
    return _current_context.get()


def set_context(context: TraceContext):
    return _current_context.set(context)


def reset_context(token) -> None:
    _current_context.reset(token)
