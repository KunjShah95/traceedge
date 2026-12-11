from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

_TENANT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


def validate_tenant_id(tenant_id: str) -> str:
    """Reject tenant ids that could escape a path or a SQL/RLS boundary."""
    if (
        not isinstance(tenant_id, str)
        or not _TENANT_ID.fullmatch(tenant_id)
        or ".." in tenant_id
    ):
        raise ValueError(f"invalid tenant id: {tenant_id!r}")
    return tenant_id

EventType = Literal[
    "agent_start",
    "agent_end",
    "llm_call",
    "tool_call",
    "tool_result",
    "error",
    "verification",
    "recovery",
]

EventStatus = Literal["success", "error", "running", "unknown"]


class AgentEvent(BaseModel):
    """The common language across every TraceEdge module."""

    event_id: str = Field(default_factory=lambda: str(uuid4()))
    trace_id: str
    span_id: str
    parent_span_id: str | None = None
    event_type: EventType
    timestamp: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    status: EventStatus = "success"
    duration_ms: float | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    schema_version: int = 1
    tenant_id: str = "default"

    def canonical_json(self) -> str:
        """Stable representation for hashing and deterministic ordering."""
        return json.dumps(
            self.model_dump(mode="json"),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )

    def content_hash(self) -> str:
        return hashlib.sha256(self.canonical_json().encode("utf-8")).hexdigest()
