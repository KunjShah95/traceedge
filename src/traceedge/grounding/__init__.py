"""Claim-level, closed-world, time-ordered grounding for agent traces."""

from traceedge.grounding.engine import (
    ClaimVerdict,
    GroundingEngine,
    GroundingReport,
    SuccessAudit,
)
from traceedge.grounding.extract import extract_atoms, extract_claims, is_success_claim
from traceedge.grounding.from_events import events_to_trace
from traceedge.grounding.metrics import auroc, detector_metrics, pass_hat_k, wilson
from traceedge.grounding.model import (
    Atom,
    Claim,
    EvidenceLinkedTrace,
    EvidenceUnit,
    ToolAction,
)
from traceedge.grounding.verifiers import AtomVerdict, LexicalAtomVerifier

__all__ = [
    "Atom",
    "AtomVerdict",
    "Claim",
    "ClaimVerdict",
    "EvidenceLinkedTrace",
    "EvidenceUnit",
    "GroundingEngine",
    "GroundingReport",
    "LexicalAtomVerifier",
    "SuccessAudit",
    "ToolAction",
    "auroc",
    "detector_metrics",
    "events_to_trace",
    "extract_atoms",
    "extract_claims",
    "is_success_claim",
    "pass_hat_k",
    "wilson",
]
