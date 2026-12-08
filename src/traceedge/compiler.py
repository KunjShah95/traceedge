from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from traceedge.evaluator import EvaluationResult
from traceedge.replay import Cassette


@dataclass(frozen=True)
class RegressionCase:
    """A deterministic, replayable test compiled from a real incident."""

    case_id: str
    source_trace_id: str
    scenario: dict[str, Any]
    contract: dict[str, Any]
    cassette_hash: str
    expected_classification: str
    generated_test: str


class IncidentCompiler:
    """Turns a verified failure into a regression case.

    The expected classification comes from the evaluator; the compiler never
    invents a verdict. The cassette provides deterministic reproduction.
    """

    def compile(
        self,
        result: EvaluationResult,
        cassette: Cassette,
        *,
        task_id: str,
        agent_response: str,
    ) -> RegressionCase:
        case_id = str(uuid4())
        fault = self._detect_fault(cassette)
        trace_id = result.trace_id or cassette.trace_id

        scenario = {
            "agent_action": "create_task",
            "task_id": task_id,
            "fault": fault,
            "seed": cassette.rng_seed,
            "expected_tool_result": "error" if fault != "none" else "success",
        }
        contract = {
            "name": "task_created",
            "version": result.contract_version,
            "postcondition": "task exists with matching title",
        }
        safe_id = re.sub(r"[^0-9a-zA-Z_]", "_", case_id)
        generated_test = (
            "from traceedge import evaluate_execution\n\n"
            "class MockEnvironment:\n"
            "    tasks = {}\n\n\n"
            f"def test_regression_{safe_id}():\n"
            f"    env = MockEnvironment()\n"
            f"    result = evaluate_execution(\n"
            f"        {agent_response!r}, {task_id!r}, env\n"
            f"    )\n"
            f"    assert result.classification == {result.classification!r}\n"
        )

        return RegressionCase(
            case_id=case_id,
            source_trace_id=trace_id,
            scenario=scenario,
            contract=contract,
            cassette_hash=cassette.content_hash(),
            expected_classification=result.classification,
            generated_test=generated_test,
        )

    @staticmethod
    def _detect_fault(cassette: Cassette) -> str:
        text = " ".join(i.response for i in cassette.interactions)
        for name, token in (
            ("timeout", "TimeoutError"),
            ("rate_limit", "RateLimitError"),
            ("malformed_payload", "ValueError"),
            ("not_found", "not found"),
        ):
            if token in text:
                return name
        return "none"
