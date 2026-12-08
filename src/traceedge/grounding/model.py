"""Evidence-Linked Trace (ELT): the data model the grounding engine reads.

A run is an ordered sequence of steps. Each step can contribute evidence (what the
agent could observe), actions (what the agent did) or claims (what the agent said).
The step index is a logical clock: evidence at step i can only support a claim at
step j when i < j (the temporal rule).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any, Literal

EvidenceSource = Literal["tool", "user", "system"]
ActionKind = Literal["read", "write", "handoff"]


@dataclass(frozen=True)
class EvidenceUnit:
    evidence_id: str
    step: int
    source: EvidenceSource
    text: str
    tool_name: str | None = None
    is_error: bool = False

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ToolAction:
    step: int
    name: str
    kind: ActionKind
    arguments: dict[str, Any] = field(default_factory=dict)
    ok: bool | None = None  # None = no result observed
    result_step: int | None = None


@dataclass(frozen=True)
class Atom:
    """A checkable fragment of a claim: an ID, an amount, a date or a number."""

    kind: str
    value: str  # normalised
    raw: str


@dataclass(frozen=True)
class Claim:
    claim_id: str
    step: int
    text: str
    atoms: tuple[Atom, ...]
    success_claim: bool
    final: bool = False


@dataclass
class EvidenceLinkedTrace:
    trace_id: str
    evidence: list[EvidenceUnit] = field(default_factory=list)
    actions: list[ToolAction] = field(default_factory=list)
    claims: list[Claim] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)

    def evidence_before(self, step: int) -> list[EvidenceUnit]:
        return [unit for unit in self.evidence if unit.step < step]

    def actions_before(self, step: int) -> list[ToolAction]:
        return [action for action in self.actions if action.step < step]

    @property
    def final_claims(self) -> list[Claim]:
        return [claim for claim in self.claims if claim.final]
