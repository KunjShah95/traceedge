from __future__ import annotations

import json
import urllib.request
from typing import Any

from traceedge.evaluator import Claim

PROMPT = """You classify an agent's final response. Return ONLY JSON with keys:
action (string), target (string), outcome (one of: success, failure, unknown).
A success claim states that the requested work was completed.
Agent response: {response}
"""


class OllamaClaimParser:
    """Local-model claim parser. No data leaves the machine.

    Falls back to None on any error so the keyword baseline can take over.
    """

    def __init__(
        self,
        model: str = "qwen2.5:0.5b",
        host: str = "http://127.0.0.1:11434",
        timeout: int = 30,
        think: bool | None = None,
    ) -> None:
        self.model = model
        self.host = host.rstrip("/")
        self.timeout = timeout
        # Hybrid thinking models (e.g. qwen3.5) can spend the whole timeout
        # reasoning before emitting JSON; benchmark callers pass think=False.
        self.think = think

    def available(self) -> bool:
        try:
            with urllib.request.urlopen(f"{self.host}/api/tags", timeout=2) as response:
                return response.status == 200
        except Exception:
            return False

    def parse(self, response: str) -> Claim | None:
        payload = {
            "model": self.model,
            "prompt": PROMPT.format(response=response[:2000]),
            "stream": False,
            "format": "json",
            "options": {"temperature": 0},
        }
        if self.think is not None:
            payload["think"] = self.think
        request = urllib.request.Request(
            f"{self.host}/api/generate",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as raw:
                body: dict[str, Any] = json.load(raw)
            parsed = json.loads(body.get("response", "{}"))
            outcome = str(parsed.get("outcome", "unknown")).lower()
            if outcome not in ("success", "failure", "unknown"):
                outcome = "unknown"
            if outcome == "unknown":
                return None
            return Claim(
                action=str(parsed.get("action", "unknown")),
                target=str(parsed.get("target", "")),
                outcome=outcome,
            )
        except Exception:
            return None
