"""Model cohort as of 2026-12-11 for the ML2 benchmark.

Goal: benchmark TraceEdge's claim-detection task across the current landscape --
closed frontier APIs, open-weight models (hosted and local), and free tiers --
without hard-coding any API key. Entries whose key or local weights are absent
are reported as skipped with a reason; nothing is scored unless it actually ran.

Sources (checked 2026-12-11, see docs/MODEL_COHORT_2026.md for confidence notes):
- Advani (2026, arXiv:2606.09863, FAGEN@ICML 2026): tau2 leaderboard cohort
  includes GPT-5.2, Claude Opus 4.5, Claude Sonnet 4.5, Gemini 3 Pro/Flash,
  GLM-5, Qwen3-Max-Thinking, DeepSeek-R1-class models.
- Vendor/tracker listings for late-2026 open-weight releases (DeepSeek V4.1
  Flash, GLM-5.3, Qwen3.8, Kimi K3, Gemma 4, gpt-oss) and free tiers
  (Gemini Flash free tier, Groq free, OpenRouter :free). Model IDs on hosted
  routers change often; ``model_id`` values below are the best-known IDs and
  are flagged ``verify`` where a router listing could not be confirmed.
"""

from __future__ import annotations

import os
from typing import Any

# Each entry: id, display name, category in {closed, open-hosted, free, local},
# provider, license, route info. Hosted entries carry (env_var, base_url,
# model_id); local entries carry the Ollama tag present on this machine.
COHORT_2026_12_11: list[dict[str, Any]] = [
    # --- closed frontier (paid APIs) ---------------------------------------
    {
        "id": "gpt-5.2", "display": "GPT-5.2", "category": "closed",
        "provider": "OpenAI", "license": "proprietary",
        "env_var": "OPENAI_API_KEY", "base_url": "https://api.openai.com/v1",
        "model_id": "gpt-5.2", "verify": "confirm exact snapshot id in API",
    },
    {
        "id": "claude-opus-4.5", "display": "Claude Opus 4.5", "category": "closed",
        "provider": "Anthropic", "license": "proprietary",
        "env_var": "OPENROUTER_API_KEY", "base_url": "https://openrouter.ai/api/v1",
        "model_id": "anthropic/claude-opus-4.5", "verify": "OpenRouter model id",
    },
    {
        "id": "claude-sonnet-4.5", "display": "Claude Sonnet 4.5", "category": "closed",
        "provider": "Anthropic", "license": "proprietary",
        "env_var": "OPENROUTER_API_KEY", "base_url": "https://openrouter.ai/api/v1",
        "model_id": "anthropic/claude-sonnet-4.5", "verify": "OpenRouter model id",
    },
    {
        "id": "gemini-3-pro", "display": "Gemini 3 Pro", "category": "closed",
        "provider": "Google", "license": "proprietary",
        "env_var": "GEMINI_API_KEY",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "model_id": "gemini-3-pro-preview", "verify": "confirm GA/preview id",
    },
    # --- free tiers (no/minimal cost, key still required) -------------------
    {
        "id": "gemini-3.8-flash-free", "display": "Gemini 3.8 Flash (free tier)",
        "category": "free", "provider": "Google AI Studio", "license": "proprietary",
        "env_var": "GEMINI_API_KEY",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "model_id": "gemini-3.8-flash", "verify": "free-tier model list changes",
    },
    {
        "id": "gpt-oss-120b-groq-free", "display": "gpt-oss-120b (Groq free)",
        "category": "free", "provider": "Groq / OpenAI (open weights)",
        "license": "Apache-2.0",
        "env_var": "GROQ_API_KEY", "base_url": "https://api.groq.com/openai/v1",
        "model_id": "openai/gpt-oss-120b", "verify": "Groq model id",
    },
    {
        "id": "qwen3.8-27b-groq-free", "display": "Qwen3.8-27B (Groq free)",
        "category": "free", "provider": "Groq / Alibaba", "license": "Apache-2.0 (27B)",
        "env_var": "GROQ_API_KEY", "base_url": "https://api.groq.com/openai/v1",
        "model_id": "qwen/qwen3.8-27b", "verify": "Groq model id",
    },
    {
        "id": "openrouter-free", "display": "OpenRouter :free pool (e.g. Gemma 4)",
        "category": "free", "provider": "OpenRouter", "license": "varies",
        "env_var": "OPENROUTER_API_KEY", "base_url": "https://openrouter.ai/api/v1",
        "model_id": "google/gemma-4-31b:free", "verify": "pick a live :free id",
    },
    # --- open-weight, hosted -------------------------------------------------
    {
        "id": "deepseek-v4.1-flash", "display": "DeepSeek V4.1 Flash",
        "category": "open-hosted", "provider": "DeepSeek", "license": "MIT",
        "env_var": "DEEPSEEK_API_KEY", "base_url": "https://api.deepseek.com",
        "model_id": "deepseek-v4-flash", "verify": "API model id for V4.1 Flash",
    },
    {
        "id": "glm-5.3-flash", "display": "GLM-5.3-Flash", "category": "open-hosted",
        "provider": "Z.ai", "license": "MIT (Flash)",
        "env_var": "ZHIPU_API_KEY", "base_url": "https://openrouter.ai/api/v1",
        "model_id": "z-ai/glm-5.3-flash", "verify": "route/id via OpenRouter",
    },
    # --- local open models present on this machine (runnable today) ----------
    {"id": "local-qwen3.5-coder", "display": "Qwen3.5-Coder (local)",
     "category": "local", "provider": "Alibaba", "license": "Apache-2.0",
     "ollama_model": "qwen3.5-coder:latest"},
    {"id": "local-ornith-1.5-9b", "display": "Ornith-1.5-9B (local)",
     "category": "local", "provider": "Ornith", "license": "verify in Ollama",
     "ollama_model": "ornith-1.5:9b"},
    {"id": "local-bonsai-2-9b", "display": "Bonsai-2-9B (local)",
     "category": "local", "provider": "Bonsai", "license": "verify in Ollama",
     "ollama_model": "bonsai-2:9b"},
    {"id": "local-lfm3-1.7b", "display": "Liquid LFM3-1.7B (local)",
     "category": "local", "provider": "Liquid AI", "license": "verify in Ollama",
     "ollama_model": "hf.co/LiquidAI/LFM3-1.7B-GGUF:Q4_K_M"},
    {"id": "local-qwen2.5-0.5b", "display": "Qwen2.5-0.5B (local, legacy floor)",
     "category": "local", "provider": "Alibaba", "license": "Apache-2.0",
     "ollama_model": "qwen2.5:0.5b"},
]


def _ollama_tags(host: str = "http://127.0.0.1:11434") -> set[str]:
    import json
    import urllib.request

    try:
        with urllib.request.urlopen(f"{host}/api/tags", timeout=3) as response:
            data = json.loads(response.read().decode("utf-8"))
        return {model.get("name", "") for model in data.get("models", [])}
    except Exception:
        return set()


def load_dotenv(path: str = ".env") -> list[str]:
    """Load KEY=VALUE lines from ``path`` into os.environ (setdefault).

    Minimal local loader so a gitignored ``.env`` at the repo root works
    without an extra dependency. Real environment variables win. Returns
    the key names loaded (values are never logged).
    """
    from pathlib import Path

    env_path = Path(path)
    if not env_path.exists():
        return []
    loaded: list[str] = []
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and value and key not in os.environ:
            os.environ[key] = value
            loaded.append(key)
    return loaded


def build_cohort_predictors(
    cohort: list[dict[str, Any]] = COHORT_2026_12_11,
) -> tuple[list[Any], list[dict[str, str]]]:
    """Instantiate predictors for entries runnable in this environment.

    Returns (predictors, skipped) where skipped records id + reason for every
    entry that could not run (missing key / missing local weights). Hosted
    entries go through the OpenAI-compatible predictor; a generic
    TRACEEDGE_LLM_API_KEY + TRACEEDGE_LLM_BASE_URL pair overrides per-entry
    routing when set (single-endpoint runs, e.g. a local vLLM server).
    """
    from benchmark.model_bench import OllamaClaimPredictor, OpenAICompatiblePredictor

    load_dotenv()
    generic_key = os.getenv("TRACEEDGE_LLM_API_KEY", "")
    generic_base = os.getenv("TRACEEDGE_LLM_BASE_URL", "")
    tags = _ollama_tags()
    predictors: list[Any] = []
    skipped: list[dict[str, str]] = []
    for entry in cohort:
        if entry["category"] == "local":
            tag = entry["ollama_model"]
            if tag in tags or not tags:
                # Larger/thinking local models exceed the 30s parser default
                # on CPU (measured: qwen3.5-coder 8/8 timeouts at 30s).
                predictor = OllamaClaimPredictor(model=tag, timeout=180, think=False)
                predictor.name = f"{entry['id']}:{tag.replace(':', '-')}"
                predictors.append(predictor)
            else:
                skipped.append({"id": entry["id"], "reason": f"ollama tag not installed: {tag}"})
            continue
        env_var = entry["env_var"]
        key = generic_key or os.getenv(env_var, "")
        if not key:
            skipped.append({"id": entry["id"], "reason": f"missing key: set {env_var} (or TRACEEDGE_LLM_API_KEY)"})
            continue
        predictors.append(
            OpenAICompatiblePredictor(
                model=entry["model_id"],
                base_url=generic_base or entry["base_url"],
                api_key=key,
                name=f"{entry['id']}:{entry['model_id']}",
            )
        )
    return predictors, skipped


def cohort_manifest(
    skipped: list[dict[str, str]],
    cohort: list[dict[str, Any]] = COHORT_2026_12_11,
) -> dict[str, Any]:
    """JSON-serialisable cohort record for attaching to a benchmark report."""
    ran = {s["id"] for s in skipped}
    return {
        "cohort_as_of": "2026-12-11",
        "entries": [
            {**entry, "status": "skipped" if entry["id"] in ran else "runnable"}
            for entry in cohort
        ],
        "skipped": skipped,
    }
