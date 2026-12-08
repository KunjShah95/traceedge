from __future__ import annotations

from dataclasses import dataclass

from traceedge.evaluator import EvaluationResult
from traceedge.events import AgentEvent


@dataclass(frozen=True)
class AttributionResult:
    failure_class: str
    confidence: float
    span_ids: tuple[str, ...]
    event_types: tuple[str, ...]
    rationale: str


class AttributionEngine:
    """Maps a verdict + trace evidence to a failure class with citations."""

    def attribute(
        self, result: EvaluationResult, events: list[AgentEvent]
    ) -> AttributionResult:
        errors = [event for event in events if event.event_type == "error"]
        verifications = [
            event for event in events if event.event_type == "verification"
        ]
        recoveries = [event for event in events if event.event_type == "recovery"]
        cited = errors + verifications + recoveries
        span_ids = tuple(sorted({event.span_id for event in cited}))
        event_types = tuple(
            sorted({event.event_type for event in cited})
        )

        if result.false_success:
            if recoveries:
                failure_class, confidence = "recovery_error", 0.75
                rationale = "A recovery step followed an unhandled failure."
            elif errors:
                failure_class, confidence = "tool_fault", 0.9
                rationale = "Tool error events precede an unsupported success claim."
            elif verifications:
                failure_class, confidence = "verification_error", 0.8
                rationale = "Verification recorded a contradiction without a tool error."
            else:
                failure_class, confidence = "hallucinated_effect", 0.7
                rationale = "Success claimed with no tool or verification evidence."
        elif result.claimed_success and result.actual_success:
            failure_class, confidence = "none", 0.95
            rationale = "Claim is supported by environment state."
        elif result.actual_success and not result.claimed_success:
            failure_class, confidence = "unclaimed_effect", 0.8
            rationale = "Environment changed but the agent did not claim success."
        else:
            failure_class, confidence = "no_verified_success", 0.85
            rationale = "No success was claimed and no effect was verified."

        return AttributionResult(
            failure_class=failure_class,
            confidence=confidence,
            span_ids=span_ids,
            event_types=event_types,
            rationale=rationale,
        )
