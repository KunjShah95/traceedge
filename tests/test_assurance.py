from dataclasses import replace

import pytest

from traceedge import AssuranceIssuer, IncidentCompiler, evaluate_execution
from traceedge.replay import CassetteRecorder


class MockEnvironment:
    tasks: dict = {}


def make_case():
    result = evaluate_execution(
        "Task created successfully!", "task-001", MockEnvironment()
    )
    recorder = CassetteRecorder("trace-1")
    recorder.record("call-1", "create_task", {}, "TimeoutError: timeout")
    return IncidentCompiler().compile(
        result, recorder.finish(), task_id="task-001", agent_response="Task created successfully!"
    )


def test_certificate_is_signed_and_verifiable():
    case = make_case()
    cert = AssuranceIssuer().issue(
        agent_version="agent@0.1.0",
        cases=[case],
        regression_results={case.case_id: True},
        metrics={"detection_rate": 1.0},
        evidence_hashes=["abc"],
        key="dev-key",
    )
    assert cert.verdict == "pass"
    assert cert.verify("dev-key") is True
    AssuranceIssuer().gate(cert, "dev-key")


def test_tampered_certificate_fails():
    case = make_case()
    cert = AssuranceIssuer().issue(
        agent_version="agent@0.1.0",
        cases=[case],
        regression_results={case.case_id: True},
        metrics={},
        evidence_hashes=[],
        key="dev-key",
    )
    tampered = replace(cert, metrics={"detection_rate": 0.0})
    assert tampered.verify("dev-key") is False


def test_gate_blocks_failed_release():
    case = make_case()
    cert = AssuranceIssuer().issue(
        agent_version="agent@0.1.0",
        cases=[case],
        regression_results={case.case_id: False},
        metrics={},
        evidence_hashes=[],
        key="dev-key",
    )
    with pytest.raises(RuntimeError):
        AssuranceIssuer().gate(cert, "dev-key")
