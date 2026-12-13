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
    # IDs/pricing verified against the live OpenRouter catalog 2026-12-12
    # (466 models). The router cohort runner is benchmark/openrouter_bench.py.
    {
        "id": "gpt-5.6-sol", "display": "GPT-5.6-Sol (via OpenRouter)", "category": "closed",
        "provider": "OpenAI", "license": "proprietary",
        "env_var": "OPENROUTER_API_KEY", "base_url": "https://openrouter.ai/api/v1",
        "model_id": "openai/gpt-5.6-sol", "verify": "catalog 2026-12-12",
    },
    {
        "id": "claude-opus-5.5", "display": "Claude Opus 5.5", "category": "closed",
        "provider": "Anthropic", "license": "proprietary",
        "env_var": "OPENROUTER_API_KEY", "base_url": "https://openrouter.ai/api/v1",
        "model_id": "anthropic/claude-opus-5.5", "verify": "catalog 2026-12-12",
    },
    {
        "id": "claude-sonnet-5.5", "display": "Claude Sonnet 5.5", "category": "closed",
        "provider": "Anthropic", "license": "proprietary",
        "env_var": "OPENROUTER_API_KEY", "base_url": "https://openrouter.ai/api/v1",
        "model_id": "anthropic/claude-sonnet-5.5", "verify": "catalog 2026-12-12",
    },
    {
        "id": "gemini-4-hydrogen", "display": "Gemini 4 Hydrogen (via OpenRouter)", "category": "closed",
        "provider": "Google", "license": "proprietary",
        "env_var": "OPENROUTER_API_KEY", "base_url": "https://openrouter.ai/api/v1",
        "model_id": "google/gemini-4-hydrogen", "verify": "catalog 2026-12-12",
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
        "model_id": "google/gemma-4-31b-it:free", "verify": "live :free id 2026-12-12",
    },
    # --- open-weight, hosted -------------------------------------------------
    {
        "id": "deepseek-v4.1-flash", "display": "DeepSeek V4.1 Flash",
        "category": "open-hosted", "provider": "DeepSeek", "license": "MIT",
        "env_var": "OPENROUTER_API_KEY", "base_url": "https://openrouter.ai/api/v1",
        "model_id": "deepseek/deepseek-v4.1-flash", "verify": "catalog 2026-12-12",
    },
    {
        "id": "glm-5.4", "display": "GLM-5.4 (via OpenRouter)", "category": "open-hosted",
        "provider": "Z.ai", "license": "custom (GLM series)",
        "env_var": "OPENROUTER_API_KEY", "base_url": "https://openrouter.ai/api/v1",
        "model_id": "z-ai/glm-5.4", "verify": "catalog 2026-12-12",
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


def _fetch_ollama_tags(host: str = "http://127.0.0.1:11434") -> set[str] | None:
    """Installed Ollama tags, or ``None`` when Ollama cannot be reached.

    ``None`` (fetch failed) is distinct from an empty set (Ollama answered
    but has no models): callers must not treat the former as "no filter".
    """
    import json
    import urllib.request

    try:
        with urllib.request.urlopen(f"{host}/api/tags", timeout=3) as response:
            data = json.loads(response.read().decode("utf-8"))
        return {model.get("name", "") for model in data.get("models", [])}
    except Exception:
        return None


def _ollama_tags(host: str = "http://127.0.0.1:11434") -> set[str]:
    """Back-compat wrapper for existing callers (e.g. ``traceedge.cli``).

    Returns an empty set when Ollama is unreachable; new code should use
    :func:`_fetch_ollama_tags` to distinguish that from "no models".
    """
    return _fetch_ollama_tags(host) or set()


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
    tags = _fetch_ollama_tags()
    predictors: list[Any] = []
    skipped: list[dict[str, str]] = []
    for entry in cohort:
        if entry["category"] == "local":
            tag = entry["ollama_model"]
            if tags is None:
                skipped.append(
                    {
                        "id": entry["id"],
                        "reason": f"ollama unreachable; cannot verify local tag: {tag}",
                    }
                )
            elif tag in tags:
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
