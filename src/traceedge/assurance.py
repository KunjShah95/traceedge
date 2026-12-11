from __future__ import annotations

import base64
import hashlib
import hmac
import json
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from traceedge.compiler import RegressionCase

HMAC_ALGORITHM = "hmac-sha256"
ED25519_ALGORITHM = "ed25519"


def _verdict(regression_results: dict[str, bool]) -> str:
    return "fail" if any(not passed for passed in regression_results.values()) else "pass"


def _contract_versions(cases: list[RegressionCase]) -> list[str]:
    return sorted({str(c.contract.get("version", 1)) for c in cases})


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
    key_id: str = ""
    algorithm: str = HMAC_ALGORITHM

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
        # Legacy HMAC certificates keep their exact original payload.
        if self.key_id:
            payload["key_id"] = self.key_id
        if self.algorithm != HMAC_ALGORITHM:
            payload["algorithm"] = self.algorithm
        return json.dumps(payload, sort_keys=True, separators=(",", ":"))

    def verify(self, key: str) -> bool:
        """Verify a legacy HMAC-SHA256 certificate."""
        if self.algorithm != HMAC_ALGORITHM:
            return False
        expected = hmac.new(
            key.encode("utf-8"), self.canonical_payload().encode("utf-8"), hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(expected, self.signature)

    def verify_ed25519(self, public_key: Any) -> bool:
        """Verify an Ed25519 certificate against an Ed25519PublicKey."""
        if self.algorithm != ED25519_ALGORITHM:
            return False
        from cryptography.exceptions import InvalidSignature

        try:
            public_key.verify(
                base64.b64decode(self.signature), self.canonical_payload().encode("utf-8")
            )
        except (InvalidSignature, ValueError):
            return False
        return True


class AssuranceIssuer:
    """Issues HMAC-signed certificates and enforces the release gate."""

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
        certificate = AssuranceCertificate(
            certificate_id=str(uuid4()),
            agent_version=agent_version,
            contract_versions=_contract_versions(cases),
            metrics=metrics,
            evidence_hashes=evidence_hashes,
            verdict=_verdict(regression_results),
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


def ed25519_keypair() -> tuple[Any, Any]:
    """Return (private_key, public_key) Ed25519 objects."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    private_key = Ed25519PrivateKey.generate()
    return private_key, private_key.public_key()


class Ed25519Issuer:
    """Issues Ed25519 certificates carrying a key id, and gates releases."""

    def __init__(self, private_key: Any, key_id: str) -> None:
        if not key_id:
            raise ValueError("Ed25519 certificates require a key id")
        self.private_key = private_key
        self.key_id = key_id

    def issue(
        self,
        *,
        agent_version: str,
        cases: list[RegressionCase],
        regression_results: dict[str, bool],
        metrics: dict[str, float],
        evidence_hashes: list[str],
    ) -> AssuranceCertificate:
        certificate = AssuranceCertificate(
            certificate_id=str(uuid4()),
            agent_version=agent_version,
            contract_versions=_contract_versions(cases),
            metrics=metrics,
            evidence_hashes=evidence_hashes,
            verdict=_verdict(regression_results),
            signature="",
            issued_at=datetime.now(timezone.utc).isoformat(),
            key_id=self.key_id,
            algorithm=ED25519_ALGORITHM,
        )
        signature = self.private_key.sign(certificate.canonical_payload().encode("utf-8"))
        return replace(certificate, signature=base64.b64encode(signature).decode("ascii"))

    def gate(self, certificate: AssuranceCertificate, public_key: Any) -> None:
        if certificate.key_id != self.key_id:
            raise ValueError(f"unknown certificate key id: {certificate.key_id!r}")
        if not certificate.verify_ed25519(public_key):
            raise ValueError("certificate signature is invalid")
        if certificate.verdict == "fail":
            raise RuntimeError("assurance gate: release blocked")
