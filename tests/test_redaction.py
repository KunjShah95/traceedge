import json

from traceedge.redaction import redact_payload


def test_secrets_are_redacted():
    result = redact_payload(
        {
            "api_key": "sk-abcdefghijklmnop",
            "contact": "alice@example.com",
            "safe": "Task created successfully",
        }
    )
    serialized = json.dumps(result)
    assert "sk-" not in serialized
    assert "@" not in serialized
    assert result["safe"] == "Task created successfully"
    assert str(result["api_key"]).startswith("redacted:api_key")


def test_redaction_is_idempotent():
    once = redact_payload({"value": "alice@example.com"})
    twice = redact_payload(once)
    assert once == twice


def test_iban_variants_are_redacted_as_iban():
    # Spaced GB IBAN with a 2-char final group (previously truncated/missed),
    # lowercase compact US IBAN (previously missed, fell through to
    # card/phone), a short (15-char) Norwegian IBAN in both spaced and
    # compact form, and the compact US IBAN used across the guard tests.
    cases = [
        "GB29 NWBK 6016 1331 9268 19",
        "us133000000121212121212",
        "NO93 8601 1117 947",
        "NO9386011117947",
        "US133000000121212121212",
        "US13 3000 0001 2121 2121 212",
    ]
    for value in cases:
        result = redact_payload({"value": value})
        assert str(result["value"]).startswith("redacted:iban:"), value
        assert value not in json.dumps(result)


def test_iban_pattern_matches_full_spaced_form():
    from traceedge.redaction import PATTERNS

    # The spaced alternative must not truncate the final partial group.
    for value in ("GB29 NWBK 6016 1331 9268 19", "NO93 8601 1117 947"):
        match = PATTERNS["iban"].search(value)
        assert match is not None
        assert match.group(0) == value
