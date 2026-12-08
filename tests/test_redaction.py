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
