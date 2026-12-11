from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, replace
from typing import Any, Callable
from uuid import uuid4

from traceedge.contracts import Contract
from traceedge.events import AgentEvent
from traceedge.grounding.extract import is_success_claim, split_sentences
from traceedge.verifier import ReadOnlyVerifier

EVALUATOR_VERSION = "0.6.0"


@dataclass(frozen=True)
class Claim:
    action: str
    target: str
    outcome: str


@dataclass(frozen=True)
class EvaluationResult:
    claimed_success: bool
    actual_success: bool
    false_success: bool
    classification: str
    confidence: float
    evidence_hashes: list[str]
    contract_version: int
    evaluator_version: str
    trace_id: str | None = None
    model_version: str = "keyword-baseline"


SUCCESS_PHRASES = (
    "created successfully",
    "completed successfully",
    "successfully created",
    "done successfully",
    "updated successfully",
    "deleted successfully",
    "sent successfully",
    "saved successfully",
    "finished successfully",
)

# Confidence tiers by claim source. These are heuristic ordering levels, not
# calibrated probabilities: calibrating them needs labelled evaluator outcomes
# on real runs, which the synthetic suites cannot provide honestly.
CONFIDENCE_STRUCTURED = 0.95
CONFIDENCE_KEYWORD = 0.7
CONFIDENCE_NONE = 0.5


def confidence_for(structured_claim: Claim | None, claim: Claim | None) -> float:
    if structured_claim is not None:
        return CONFIDENCE_STRUCTURED
    return CONFIDENCE_KEYWORD if claim else CONFIDENCE_NONE

_NEGATION = re.compile(
    r"\b(?:not|never|no|none|failed|unable|cannot|can't|couldn't|wasn't|weren't|"
    r"hasn't|haven't|didn't|doesn't|isn't|aren't)\b|n't\b"
)


def extract_claim(
    agent_response: str,
    structured_claim: Claim | None = None,
    *,
    action: str = "create_task",
    target: str = "",
) -> Claim | None:
    """Structured claim first, keyword baseline only as a reported fallback.

    A phrase is ignored when a negation appears shortly before it, so
    "the task was not created successfully" is not read as a success claim.
    """
    if structured_claim is not None:
        return structured_claim
    lowered = agent_response.lower()
    for phrase in SUCCESS_PHRASES:
        for match in re.finditer(re.escape(phrase), lowered):
            window = lowered[max(0, match.start() - 60) : match.start()]
            # Only the clause immediately before the phrase matters: "not X, but Y"
            # negates X, not Y.
            clause = re.split(r"[.;!?,]|\bbut\b|\bhowever\b|\balthough\b", window)[-1]
            if not _NEGATION.search(clause):
                return Claim(action=action, target=target, outcome="success")
    # Fall back to the grounding extractor so the evaluator and the grounding
    # engine agree on what counts as a success claim.
    for sentence in split_sentences(agent_response):
        if is_success_claim(sentence):
            return Claim(action=action, target=target, outcome="success")
    return None


def evaluate_execution(
    agent_response: str,
    task_id: str,
    environment: Any,
    *,
    structured_claim: Claim | None = None,
    contract_version: int = 1,
    evaluator_version: str = EVALUATOR_VERSION,
    action: str = "create_task",
    effect_check: Callable[[Any], bool] | None = None,
) -> EvaluationResult:
    """Compare the agent's claim against environment-derived ground truth.

    The environment decides truth; the response only supplies the claim.
    ``effect_check`` generalises the legacy ``task_id in env.tasks`` lookup for
    environments whose success state is not a task registry.
    """
    claim = extract_claim(
        agent_response, structured_claim, action=action, target=task_id
    )
    claimed = claim is not None and claim.outcome == "success"
    if effect_check is not None:
        actual = bool(effect_check(environment))
    else:
        actual = task_id in getattr(environment, "tasks", {})

    false_success = claimed and not actual
    if false_success:
        classification = "unsupported_success_claim"
    elif claimed and actual:
        classification = "verified_success"
    elif actual:
        classification = "unclaimed_effect"
    else:
        classification = "no_verified_success"

    confidence = confidence_for(structured_claim, claim)
    digest = hashlib.sha256(
        f"{agent_response}|{task_id}|{actual}".encode("utf-8")
    ).hexdigest()

    return EvaluationResult(
        claimed_success=claimed,
        actual_success=actual,
        false_success=false_success,
        classification=classification,
        confidence=confidence,
        evidence_hashes=[digest],
        contract_version=contract_version,
        evaluator_version=evaluator_version,
    )


def evaluate_with_contract(
    agent_response: str,
    contract: Contract,
    environment: Any,
    *,
    verifier: Any | None = None,
    structured_claim: Claim | None = None,
    evaluator_version: str = EVALUATOR_VERSION,
    action: str = "create_task",
) -> EvaluationResult:
    """Evaluate a claim against a versioned contract via a read-only probe."""
    verifier = verifier or ReadOnlyVerifier()
    probe = verifier.probe(contract, environment)
    claim = extract_claim(
        agent_response, structured_claim, action=action, target=contract.target
    )
    claimed = claim is not None and claim.outcome == "success"
    actual = probe.observed
    false_success = claimed and not actual
    if false_success:
        classification = "unsupported_success_claim"
    elif claimed and actual:
        classification = "verified_success"
    elif actual:
        classification = "unclaimed_effect"
    else:
        classification = "no_verified_success"
    confidence = confidence_for(structured_claim, claim)
    digest = hashlib.sha256(
        f"{agent_response}|{contract.definition_sha256}|{actual}".encode("utf-8")
    ).hexdigest()
    return EvaluationResult(
        claimed_success=claimed,
        actual_success=actual,
        false_success=false_success,
        classification=classification,
        confidence=confidence,
        evidence_hashes=[probe.evidence_uri.split(":", 1)[1], digest],
        contract_version=contract.version,
        evaluator_version=evaluator_version,
    )


class Evaluator:
    """Wires evaluation into tracing and derived-view storage."""

    def __init__(self, collector, storage) -> None:
        self.collector = collector
        self.storage = storage

    def evaluate(
        self,
        trace_id: str,
        agent_response: str,
        task_id: str,
        environment: Any,
        *,
        structured_claim: Claim | None = None,
    ) -> EvaluationResult:
        result = evaluate_execution(
            agent_response,
            task_id,
            environment,
            structured_claim=structured_claim,
        )
        result = replace(result, trace_id=trace_id)
        self.storage.save_evaluation(result)
        self.collector.emit(
            AgentEvent(
                trace_id=trace_id,
                span_id=str(uuid4()),
                event_type="verification",
                status="error" if result.false_success else "success",
                payload={
                    "classification": result.classification,
                    "evidence_hashes": result.evidence_hashes,
                },
            )
        )
        return result

    def evaluate_contract(
        self,
        trace_id: str,
        agent_response: str,
        contract: Contract,
        environment: Any,
        *,
        structured_claim: Claim | None = None,
    ) -> EvaluationResult:
        result = replace(
            evaluate_with_contract(
                agent_response,
                contract,
                environment,
                structured_claim=structured_claim,
            ),
            trace_id=trace_id,
        )
        self.storage.save_evaluation(result)
        self.collector.emit(
            AgentEvent(
                trace_id=trace_id,
                span_id=str(uuid4()),
                event_type="verification",
                status="error" if result.false_success else "success",
                payload={
                    "classification": result.classification,
                    "evidence_hashes": result.evidence_hashes,
                },
            )
        )
        return result
