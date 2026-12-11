from __future__ import annotations

from typing import Any

try:  # Optional dependency: present wherever LangGraph itself is present.
    from langchain_core.callbacks.base import AsyncCallbackHandler, BaseCallbackHandler
except ImportError:  # pragma: no cover - exercised only without langgraph installed
    AsyncCallbackHandler = object  # type: ignore[assignment,misc]
    BaseCallbackHandler = object  # type: ignore[assignment,misc]


def _serialised_name(serialized: Any, fallback: str) -> str:
    if isinstance(serialized, dict):
        name = serialized.get("name") or serialized.get("id")
        if name:
            return str(name)
    return fallback


class _SpanMixin:
    """Enter/exit tracer spans keyed by callback run_id."""

    def __init__(self, tracer) -> None:
        self.tracer = tracer
        self._spans: dict[Any, Any] = {}

    def _start(self, run_id: Any, name: str) -> bool:
        if run_id in self._spans:
            return False
        try:
            manager = self.tracer.span(name)
            manager.__enter__()
        except RuntimeError:
            return False  # no active trace; handler used standalone
        self._spans[run_id] = manager
        return True

    def _finish(self, run_id: Any, exc_info: tuple | None = None) -> None:
        manager = self._spans.pop(run_id, None)
        if manager is not None:
            manager.__exit__(*(exc_info or (None, None, None)))

    def _chain_name(self, serialized: Any, kwargs: dict) -> str:
        metadata = kwargs.get("metadata") or {}
        node = metadata.get("langgraph_node")
        if node:
            return f"node:{node}"
        return f"chain:{_serialised_name(serialized, 'unknown')}"


class TraceCallbackHandler(_SpanMixin, BaseCallbackHandler):  # type: ignore[misc,valid-type]
    """Emit one tracer span per graph node/tool/LLM run (sync graphs)."""

    def on_chain_start(self, serialized, inputs, *, run_id, parent_run_id=None, **kwargs):
        if parent_run_id is None:
            return  # root run: the trace itself is the span
        self._start(run_id, self._chain_name(serialized, kwargs))

    def on_chain_end(self, outputs, *, run_id, parent_run_id=None, **kwargs):
        self._finish(run_id)

    def on_chain_error(self, error, *, run_id, parent_run_id=None, **kwargs):
        self._finish(run_id, (type(error), error, error.__traceback__))

    def on_tool_start(self, serialized, input_, *, run_id, parent_run_id=None, **kwargs):
        name = _serialised_name(serialized, "tool")
        if self._start(run_id, f"tool:{name}"):
            self.tracer.record(
                "tool_call", {"tool": name, "input": str(input_)[:300]}
            )

    def on_tool_end(self, output, *, run_id, parent_run_id=None, **kwargs):
        if run_id in self._spans:
            self.tracer.record("tool_result", {"output": str(output)[:300]})
        self._finish(run_id)

    def on_tool_error(self, error, *, run_id, parent_run_id=None, **kwargs):
        self._finish(run_id, (type(error), error, error.__traceback__))

    def on_llm_start(self, serialized, prompts, *, run_id, parent_run_id=None, **kwargs):
        self._start(run_id, f"llm:{_serialised_name(serialized, 'llm')}")

    def on_llm_end(self, response, *, run_id, parent_run_id=None, **kwargs):
        self._finish(run_id)

    def on_llm_error(self, error, *, run_id, parent_run_id=None, **kwargs):
        self._finish(run_id, (type(error), error, error.__traceback__))


class AsyncTraceCallbackHandler(_SpanMixin, AsyncCallbackHandler):  # type: ignore[misc,valid-type]
    """Async variant of {@link TraceCallbackHandler} for ``ainvoke`` graphs."""

    async def on_chain_start(self, serialized, inputs, *, run_id, parent_run_id=None, **kwargs):
        if parent_run_id is not None:
            self._start(run_id, self._chain_name(serialized, kwargs))

    async def on_chain_end(self, outputs, *, run_id, parent_run_id=None, **kwargs):
        self._finish(run_id)

    async def on_chain_error(self, error, *, run_id, parent_run_id=None, **kwargs):
        self._finish(run_id, (type(error), error, error.__traceback__))

    async def on_tool_start(self, serialized, input_, *, run_id, parent_run_id=None, **kwargs):
        TraceCallbackHandler.on_tool_start(
            self, serialized, input_, run_id=run_id, parent_run_id=parent_run_id, **kwargs
        )

    async def on_tool_end(self, output, *, run_id, parent_run_id=None, **kwargs):
        TraceCallbackHandler.on_tool_end(
            self, output, run_id=run_id, parent_run_id=parent_run_id, **kwargs
        )

    async def on_tool_error(self, error, *, run_id, parent_run_id=None, **kwargs):
        self._finish(run_id, (type(error), error, error.__traceback__))

    async def on_llm_start(self, serialized, prompts, *, run_id, parent_run_id=None, **kwargs):
        self._start(run_id, f"llm:{_serialised_name(serialized, 'llm')}")

    async def on_llm_end(self, response, *, run_id, parent_run_id=None, **kwargs):
        self._finish(run_id)

    async def on_llm_error(self, error, *, run_id, parent_run_id=None, **kwargs):
        self._finish(run_id, (type(error), error, error.__traceback__))


def _with_callbacks(kwargs: dict, handler) -> dict:
    merged = dict(kwargs)
    config = dict(merged.get("config") or {})
    callbacks = list(config.get("callbacks") or [])
    callbacks.append(handler)
    config["callbacks"] = callbacks
    merged["config"] = config
    return merged


class LangGraphAdapter:
    """Wraps a LangGraph-like object. No hard import of langgraph in core."""

    def __init__(self, tracer) -> None:
        self.tracer = tracer

    def wrap(self, graph: Any, name: str = "langgraph-agent") -> "TracedGraph":
        return TracedGraph(self.tracer, graph, name)


class TracedGraph:
    def __init__(self, tracer, graph: Any, name: str) -> None:
        self.tracer = tracer
        self.graph = graph
        self.name = name

    def invoke(self, payload: Any, **kwargs: Any) -> Any:
        handler = TraceCallbackHandler(self.tracer)
        with self.tracer.start_trace(self.name):
            self.tracer.record("tool_call", {"graph": "invoke", "input": str(payload)[:300]})
            result = self.graph.invoke(payload, **_with_callbacks(kwargs, handler))
            self.tracer.record(
                "tool_result",
                {"graph": "invoke", "output": result if isinstance(result, str) else str(result)[:300]},
            )
            return result

    async def ainvoke(self, payload: Any, **kwargs: Any) -> Any:
        handler = AsyncTraceCallbackHandler(self.tracer)
        with self.tracer.start_trace(self.name):
            self.tracer.record("tool_call", {"graph": "ainvoke", "input": str(payload)[:300]})
            result = await self.graph.ainvoke(payload, **_with_callbacks(kwargs, handler))
            self.tracer.record(
                "tool_result",
                {"graph": "ainvoke", "output": result if isinstance(result, str) else str(result)[:300]},
            )
            return result

    def stream(self, payload: Any, **kwargs: Any):
        handler = TraceCallbackHandler(self.tracer)
        with self.tracer.start_trace(self.name):
            self.tracer.record("tool_call", {"graph": "stream", "input": str(payload)[:300]})
            for chunk in self.graph.stream(payload, **_with_callbacks(kwargs, handler)):
                yield chunk
            self.tracer.record("tool_result", {"graph": "stream", "output": "stream complete"})
