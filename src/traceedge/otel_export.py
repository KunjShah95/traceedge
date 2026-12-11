from __future__ import annotations

import os
import urllib.parse
from typing import Any

from traceedge.events import AgentEvent

# Attribute budget: never export full payloads. Only bounded, non-sensitive fields.
MAX_VALUE_CHARS = 200

_OPERATION = {
    "agent_start": "invoke_agent",
    "agent_end": "invoke_agent",
    "llm_call": "chat",
    "tool_call": "execute_tool",
    "tool_result": "execute_tool",
    "error": "error",
    "verification": "verification",
    "recovery": "recovery",
}


def span_name(event: AgentEvent) -> str:
    operation = _OPERATION.get(event.event_type, event.event_type)
    return f"{operation} {event.event_type}"


def _bounded(value: Any) -> str:
    text = str(value)
    return text[:MAX_VALUE_CHARS]


def to_otel_attributes(event: AgentEvent) -> dict[str, str | int | float]:
    """Map an AgentEvent onto OTel GenAI semantic conventions + traceedge.*."""
    attributes: dict[str, str | int | float] = {
        "gen_ai.operation.name": _OPERATION.get(event.event_type, event.event_type),
        "gen_ai.agent.name": _bounded(event.payload.get("name", "unknown")),
        "traceedge.event_type": event.event_type,
        "traceedge.trace_id": event.trace_id,
        "traceedge.span_id": event.span_id,
        "traceedge.status": event.status,
        "traceedge.tenant_id": event.tenant_id,
        "traceedge.schema_version": event.schema_version,
        "traceedge.payload_keys": ",".join(sorted(event.payload)[:20]),
        "traceedge.payload_size": len(event.canonical_json()),
    }
    if event.parent_span_id:
        attributes["traceedge.parent_span_id"] = event.parent_span_id
    if event.duration_ms is not None:
        attributes["traceedge.duration_ms"] = float(event.duration_ms)
    return attributes


def export_event(event: AgentEvent, provider: Any | None = None) -> None:
    """Emit the event through an OTel TracerProvider when one is available.

    Import is deferred so the core stays dependency-free; without OTel this is
    a no-op and the SQLite/JSONL path remains authoritative.
    """
    if provider is None:
        return
    tracer = provider.get_tracer("traceedge")
    with tracer.start_as_current_span(span_name(event)) as span:
        for key, value in to_otel_attributes(event).items():
            span.set_attribute(key, value)


def insecure_endpoint(endpoint: str) -> bool:
    """True only for explicit http:// or a loopback host without a scheme."""
    parsed = urllib.parse.urlparse(endpoint)
    if parsed.scheme == "http":
        return True
    if parsed.scheme == "https":
        return False
    return endpoint.split(":")[0] in ("localhost", "127.0.0.1", "::1")


def build_provider(endpoint: str | None = None) -> Any:
    """Create an OTLP-exporting TracerProvider from the environment.

    Requires the optional `scale` extras (opentelemetry-exporter-otlp).
    """
    try:
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import (
            OTLPSpanExporter,
        )
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise RuntimeError(
            "OTLP export needs the 'scale' extras: "
            "uv pip install -e '.[scale]'"
        ) from exc
    provider = TracerProvider(
        resource=Resource.create(
            {"service.name": os.getenv("OTEL_SERVICE_NAME", "traceedge-sdk")}
        )
    )
    endpoint = endpoint or os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4317")
    # Never downgrade a remote collector to plaintext.
    insecure = insecure_endpoint(endpoint)
    provider.add_span_processor(
        BatchSpanProcessor(
            OTLPSpanExporter(endpoint=endpoint, insecure=insecure)
        )
    )
    return provider
