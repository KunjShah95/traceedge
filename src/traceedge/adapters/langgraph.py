from __future__ import annotations

from typing import Any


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
        with self.tracer.start_trace(self.name):
            self.tracer.record("tool_call", {"graph": "invoke", "input": str(payload)[:300]})
            result = self.graph.invoke(payload, **kwargs)
            self.tracer.record(
                "tool_result",
                {"graph": "invoke", "output": result if isinstance(result, str) else str(result)[:300]},
            )
            return result

    def stream(self, payload: Any, **kwargs: Any):
        with self.tracer.start_trace(self.name):
            self.tracer.record("tool_call", {"graph": "stream", "input": str(payload)[:300]})
            for chunk in self.graph.stream(payload, **kwargs):
                yield chunk
            self.tracer.record("tool_result", {"graph": "stream", "output": "stream complete"})
