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


def _ed25519_issue(issuer, case, passed: bool = True):
    return issuer.issue(
        agent_version="agent@0.1.0",
        cases=[case],
        regression_results={case.case_id: passed},
        metrics={"detection_rate": 1.0},
        evidence_hashes=["abc"],
    )


def test_ed25519_certificate_roundtrip():
    pytest.importorskip("cryptography")
    from traceedge import Ed25519Issuer, ed25519_keypair

    private, public = ed25519_keypair()
    issuer = Ed25519Issuer(private, "release-2026-12")
    cert = _ed25519_issue(issuer, make_case())

    assert cert.algorithm == "ed25519"
    assert cert.key_id == "release-2026-12"
    assert cert.verify_ed25519(public) is True
    assert cert.verify("dev-key") is False  # legacy HMAC path rejects it
    issuer.gate(cert, public)


def test_ed25519_rejects_wrong_key_tamper_and_unknown_key_id():
    pytest.importorskip("cryptography")
    from traceedge import Ed25519Issuer, ed25519_keypair

    private, public = ed25519_keypair()
    _, other_public = ed25519_keypair()
    issuer = Ed25519Issuer(private, "key-1")
    cert = _ed25519_issue(issuer, make_case())

    assert cert.verify_ed25519(other_public) is False
    assert replace(cert, metrics={"detection_rate": 0.0}).verify_ed25519(public) is False
    with pytest.raises(ValueError):
        issuer.gate(replace(cert, key_id="key-2"), public)


def test_ed25519_gate_blocks_failed_release():
    pytest.importorskip("cryptography")
    from traceedge import Ed25519Issuer, ed25519_keypair

    private, public = ed25519_keypair()
    issuer = Ed25519Issuer(private, "key-1")
    cert = _ed25519_issue(issuer, make_case(), passed=False)
    with pytest.raises(RuntimeError):
        issuer.gate(cert, public)
    with pytest.raises(ValueError):
        Ed25519Issuer(private, "")
