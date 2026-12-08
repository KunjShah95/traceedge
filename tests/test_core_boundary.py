from pathlib import Path

CORE = Path(__file__).parents[1] / "src" / "traceedge"
FORBIDDEN = ("langgraph", "openai", "anthropic", "google.generativeai")


def test_core_has_no_provider_imports():
    for path in [*CORE.glob("*.py"), *CORE.glob("grounding/*.py")]:
        source = path.read_text(encoding="utf-8")
        for name in FORBIDDEN:
            assert name not in source, f"{path.name} imports provider {name}"
