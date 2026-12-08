import io
import json

from traceedge import Claim, OllamaClaimParser


class FakeResponse(io.BytesIO):
    status = 200


def test_ollama_parser_reads_structured_response(monkeypatch):
    def fake_urlopen(request, timeout=None):
        url = request if isinstance(request, str) else request.full_url
        if str(url).endswith("/api/tags"):
            return FakeResponse(b'{"models":[]}')
        answer = {"action": "create_task", "target": "task-1", "outcome": "success"}
        return FakeResponse(json.dumps({"response": json.dumps(answer)}).encode())

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    parser = OllamaClaimParser()
    assert parser.available() is True
    claim = parser.parse("Task created successfully.")
    assert isinstance(claim, Claim)
    assert claim.outcome == "success"


def test_ollama_parser_falls_back_on_error(monkeypatch):
    def broken(request, timeout=None):
        raise OSError("offline")

    monkeypatch.setattr("urllib.request.urlopen", broken)
    parser = OllamaClaimParser()
    assert parser.available() is False
    assert parser.parse("Task created successfully.") is None
