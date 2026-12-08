from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from uuid import uuid4

from traceedge.compiler import RegressionCase


@dataclass(frozen=True)
class AssuranceCertificate:
    certificate_id: str
    agent_version: str
    contract_versions: list[str]
    metrics: dict[str, float]
    evidence_hashes: list[str]
    verdict: str
    signature: str
    issued_at: str

    def canonical_payload(self) -> str:
        payload = {
            "certificate_id": self.certificate_id,
            "agent_version": self.agent_version,
            "contract_versions": self.contract_versions,
            "metrics": self.metrics,
            "evidence_hashes": self.evidence_hashes,
            "verdict": self.verdict,
            "issued_at": self.issued_at,
        }
        return json.dumps(payload, sort_keys=True, separators=(",", ":"))

    def verify(self, key: str) -> bool:
        expected = hmac.new(
            key.encode("utf-8"), self.canonical_payload().encode("utf-8"), hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(expected, self.signature)


class AssuranceIssuer:
    """Issues signed certificates and enforces the release gate."""

    def issue(
        self,
        *,
        agent_version: str,
        cases: list[RegressionCase],
        regression_results: dict[str, bool],
        metrics: dict[str, float],
        evidence_hashes: list[str],
        key: str,
    ) -> AssuranceCertificate:
        verdict = "fail" if any(not passed for passed in regression_results.values()) else "pass"
        certificate = AssuranceCertificate(
            certificate_id=str(uuid4()),
            agent_version=agent_version,
            contract_versions=sorted({str(c.contract["version"]) for c in cases}),
            metrics=metrics,
            evidence_hashes=evidence_hashes,
            verdict=verdict,
            signature="",
            issued_at=datetime.now(timezone.utc).isoformat(),
        )
        signature = hmac.new(
            key.encode("utf-8"),
            certificate.canonical_payload().encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        return replace(certificate, signature=signature)

    def gate(self, certificate: AssuranceCertificate, key: str) -> None:
        if not certificate.verify(key):
            raise ValueError("certificate signature is invalid")
        if certificate.verdict == "fail":
            raise RuntimeError("assurance gate: release blocked")
