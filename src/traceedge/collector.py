from __future__ import annotations

from traceedge.events import AgentEvent
from traceedge.redaction import redact_payload


class EventCollector:
    """Validates, redacts and forwards events to storage."""

    def __init__(self, storage, redaction_key: str = "dev-key") -> None:
        self.storage = storage
        self.redaction_key = redaction_key
        self.dropped = 0

    def emit(self, event: AgentEvent) -> None:
        if event.schema_version != 1:
            self.dropped += 1
            raise ValueError(f"unsupported event schema version: {event.schema_version}")
        redacted = event.model_copy(
            update={"payload": redact_payload(event.payload, self.redaction_key)}
        )
        self.storage.save(redacted)

    def get_trace(self, trace_id: str) -> list[AgentEvent]:
        return self.storage.get_trace(trace_id)
