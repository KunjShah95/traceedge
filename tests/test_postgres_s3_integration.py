"""Deep Postgres/S3 integration tests. Skip when the stack is down.

Start with: cd deploy && docker compose up -d
"""

import socket

import pytest

from traceedge import EvaluationResult
from traceedge.assurance import AssuranceCertificate
from traceedge.storage_backends import PostgresMetadataStore, S3EvidenceStore


def _reachable(host: str, port: int, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


POSTGRES_UP = _reachable("localhost", 55432)
S3_UP = _reachable("localhost", 8333)


def _result(false_success: bool = True) -> EvaluationResult:
    return EvaluationResult(
        claimed_success=True,
        actual_success=not false_success,
        false_success=false_success,
        classification="unsupported_success_claim",
        confidence=0.9,
        evidence_hashes=["a" * 64, "b" * 64],
        contract_version=1,
        evaluator_version="0.2.0",
    )


def _connect(tenant: str) -> PostgresMetadataStore:
    store = PostgresMetadataStore(
        dsn="postgresql://traceedge_app:traceedge_app@localhost:55432/traceedge",
        tenant_id=tenant,
    )
    store.ensure_tenant()
    return store


@pytest.mark.skipif(not POSTGRES_UP, reason="Postgres not running")
def test_postgres_roundtrip_and_rls_isolation():
    acme = _connect("acme")
    beta = _connect("beta")
    try:
        acme_before = acme.count_evaluations()
        evaluation_id = acme.save_evaluation(_result(), trace_id="trace-acme")
        assert evaluation_id

        # acme sees its own row
        assert acme.count_evaluations() == acme_before + 1

        # beta must not see acme's row (row-level security)
        assert beta.count_evaluations() == 0
    finally:
        acme.close()
        beta.close()


@pytest.mark.skipif(not POSTGRES_UP, reason="Postgres not running")
def test_postgres_certificate_roundtrip():
    store = _connect("acme")
    try:
        certificate = AssuranceCertificate(
            certificate_id="11111111-1111-1111-1111-111111111111",
            agent_version="agent@pg-test",
            contract_versions=["1"],
            metrics={"tpr": 1.0},
            evidence_hashes=["c" * 64],
            verdict="fail",
            signature="deadbeef",
            issued_at="2026-12-08T00:00:00+00:00",
        )
        store.save_certificate(certificate)
        latest = store.latest_certificate("agent@pg-test")
        assert latest is not None
        assert latest["verdict"] == "fail"
        assert latest["signature"] == "deadbeef"
    finally:
        store.close()


def _s3_client():
    import boto3
    from botocore.config import Config

    return boto3.client(
        "s3",
        endpoint_url="http://localhost:8333",
        aws_access_key_id="traceedge",
        aws_secret_access_key="traceedge",
        region_name="us-east-1",
        config=Config(s3={"addressing_style": "path"}),
    )


@pytest.mark.skipif(not S3_UP, reason="S3-compatible store not running")
def test_s3_evidence_roundtrip():
    client = _s3_client()
    bucket = "traceedge-evidence"
    existing = {b["Name"] for b in client.list_buckets().get("Buckets", [])}
    if bucket not in existing:
        client.create_bucket(Bucket=bucket)

    store = S3EvidenceStore(bucket=bucket, tenant_id="acme", client=client)
    payload = b"deep-verification-evidence"
    digest = store.put(payload)
    assert store.get(digest) == payload

    listing = client.list_objects_v2(Bucket=bucket, Prefix=f"traceedge/acme/evidence/")
    keys = [item["Key"] for item in listing.get("Contents", [])]
    assert any(k.endswith(f"{digest}.bin") for k in keys)
